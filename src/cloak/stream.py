"""Streaming authenticated encryption: AES-256-GCM in chunks (STREAM construction).

File format v2:
    header | chunk 0 + tag | chunk 1 + tag | ... | final chunk + tag

Every chunk is authenticated with the header as associated data. Each chunk's nonce
carries its position and a "final" flag, so reordering, duplicating and truncating
chunks are all detected.
"""

import os
import struct
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .errors import CloakError, NotACloakFile, WrongPasswordOrCorrupted
from .kdf import (
    DEFAULT_PARAMS,
    MAX_MEMORY_KIB,
    MAX_PARALLELISM,
    MAX_TIME_COST,
    SALT_LEN,
    KdfParams,
    derive_key,
    new_salt,
)

MAGIC = b"CLOK"
VERSION = 2
TAG_LEN = 16
PREFIX_LEN = 7
DEFAULT_CHUNK_SIZE = 1 << 20     # 1 MiB
MAX_CHUNK_SIZE = 64 << 20        # 64 MiB: the header is untrusted, cap what we allocate

# magic, version, time_cost, memory_kib, parallelism, salt, nonce_prefix, chunk_size
_HEADER = struct.Struct(f">4sBIII{SALT_LEN}s{PREFIX_LEN}sI")
HEADER_LEN = _HEADER.size  # 44


def _nonce(prefix: bytes, index: int, final: bool) -> bytes:
    if index >= 1 << 32:
        raise CloakError("File too large")
    return prefix + index.to_bytes(4, "big") + (b"\x01" if final else b"\x00")


def _read_exact(src: BinaryIO, n: int) -> bytes:
    """Read n bytes, or fewer only at end of file (read() may return short)."""
    buf = bytearray()
    while len(buf) < n:
        part = src.read(n - len(buf))
        if not part:
            break
        buf += part
    return bytes(buf)


class EncryptingWriter:
    """File-like object: bytes written to it are encrypted and written to `dst`.

    Use as a context manager. If the block raises, the output is left incomplete
    on purpose (no final chunk), so it can never pass for a valid file.
    """

    def __init__(
        self,
        dst: BinaryIO,
        password: str,
        params: KdfParams = DEFAULT_PARAMS,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ):
        if not 1 <= chunk_size <= MAX_CHUNK_SIZE:
            raise ValueError("chunk_size out of range")
        salt = new_salt()
        self._prefix = os.urandom(PREFIX_LEN)
        self._header = _HEADER.pack(
            MAGIC, VERSION, params.time_cost, params.memory_kib, params.parallelism,
            salt, self._prefix, chunk_size,
        )
        self._aes = AESGCM(derive_key(password, salt, params))
        self._dst = dst
        self._chunk_size = chunk_size
        self._buf = bytearray()
        self._index = 0
        self._finished = False
        dst.write(self._header)

    def _emit(self, data: bytes, final: bool) -> None:
        nonce = _nonce(self._prefix, self._index, final)
        self._dst.write(self._aes.encrypt(nonce, bytes(data), self._header))
        self._index += 1

    def write(self, data: bytes) -> int:
        if self._finished:
            raise ValueError("Writer is already finished")
        self._buf += data
        # Keep at least one byte buffered: a chunk can only be marked "final"
        # once we know nothing comes after it.
        while len(self._buf) > self._chunk_size:
            self._emit(self._buf[: self._chunk_size], final=False)
            del self._buf[: self._chunk_size]
        return len(data)

    def finish(self) -> None:
        if self._finished:
            return
        self._emit(self._buf, final=True)
        self._buf.clear()
        self._finished = True

    def __enter__(self) -> "EncryptingWriter":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is None:
            self.finish()
        return False


class DecryptingReader:
    """File-like object: read() returns decrypted bytes pulled from `src`.

    Each chunk is authenticated BEFORE any of its bytes are returned.
    Call drain() when done reading, to verify the rest of the file as well.
    """

    def __init__(self, src: BinaryIO, password: str):
        header = _read_exact(src, HEADER_LEN)
        if len(header) < HEADER_LEN:
            raise NotACloakFile("Data is too short")

        magic, version, time_cost, memory_kib, parallelism, salt, prefix, chunk_size = (
            _HEADER.unpack(header)
        )
        if magic != MAGIC:
            raise NotACloakFile("Not a Cloak file")
        if version != VERSION:
            raise NotACloakFile(f"Unsupported version {version}")
        if not (1 <= time_cost <= MAX_TIME_COST
                and 1 <= parallelism <= MAX_PARALLELISM
                and 8 * parallelism <= memory_kib <= MAX_MEMORY_KIB):
            raise NotACloakFile("Invalid key-derivation settings in header")
        if not 1 <= chunk_size <= MAX_CHUNK_SIZE:
            raise NotACloakFile("Invalid chunk size in header")

        self._aes = AESGCM(
            derive_key(password, salt, KdfParams(time_cost, memory_kib, parallelism))
        )
        self._src = src
        self._header = header
        self._prefix = prefix
        self._sealed_size = chunk_size + TAG_LEN
        self._current = _read_exact(src, self._sealed_size)
        self._index = 0
        self._buf = bytearray()
        self._done = False

    def _fill(self) -> None:
        """Authenticate and decrypt one more chunk into the buffer."""
        upcoming = _read_exact(self._src, self._sealed_size)
        final = not upcoming
        if len(self._current) < TAG_LEN:
            raise NotACloakFile("File is truncated")
        try:
            plain = self._aes.decrypt(
                _nonce(self._prefix, self._index, final), self._current, self._header
            )
        except InvalidTag:
            raise WrongPasswordOrCorrupted("Wrong password, or the file was modified") from None
        self._buf += plain
        self._current = upcoming
        self._index += 1
        if final:
            self._done = True

    def read(self, n: int = -1) -> bytes:
        if n is None or n < 0:
            while not self._done:
                self._fill()
            data = bytes(self._buf)
            self._buf.clear()
            return data
        while len(self._buf) < n and not self._done:
            self._fill()
        data = bytes(self._buf[:n])
        del self._buf[:n]
        return data

    def drain(self) -> None:
        """Authenticate everything not read yet. Raises if anything is wrong."""
        while not self._done:
            self._fill()
        self._buf.clear()


def encrypt_stream(
    src: BinaryIO,
    dst: BinaryIO,
    password: str,
    params: KdfParams = DEFAULT_PARAMS,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> None:
    with EncryptingWriter(dst, password, params, chunk_size) as writer:
        while block := src.read(chunk_size):
            writer.write(block)


def decrypt_stream(src: BinaryIO, dst: BinaryIO, password: str) -> None:
    reader = DecryptingReader(src, password)
    while block := reader.read(DEFAULT_CHUNK_SIZE):
        dst.write(block)