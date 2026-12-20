"""Authenticated encryption of a byte string with a password (AES-256-GCM)."""

import os
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .kdf import DEFAULT_PARAMS, SALT_LEN, KdfParams, derive_key, new_salt

MAGIC = b"CLOK"
VERSION = 1
NONCE_LEN = 12
TAG_LEN = 16

# magic, version, time_cost, memory_kib, parallelism, salt, nonce  (big-endian, no padding)
_HEADER = struct.Struct(f">4sBIII{SALT_LEN}s{NONCE_LEN}s")
HEADER_LEN = _HEADER.size  # 45

# Limits on KDF settings read from a file (the file is untrusted).
MAX_TIME_COST = 20
MAX_MEMORY_KIB = 1 << 20   # 1 GiB
MAX_PARALLELISM = 16


class CloakError(Exception):
    """Base class for all errors from this package."""


class NotACloakFile(CloakError):
    """The data is not a valid Cloak blob."""


class WrongPasswordOrCorrupted(CloakError):
    """Authentication failed: wrong password, or the data was modified."""


def encrypt(plaintext: bytes, password: str, params: KdfParams = DEFAULT_PARAMS) -> bytes:
    salt = new_salt()
    nonce = os.urandom(NONCE_LEN)
    header = _HEADER.pack(
        MAGIC, VERSION, params.time_cost, params.memory_kib, params.parallelism, salt, nonce
    )
    key = derive_key(password, salt, params)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, header)  # header is the AAD
    return header + ciphertext


def decrypt(blob: bytes, password: str) -> bytes:
    if len(blob) < HEADER_LEN + TAG_LEN:
        raise NotACloakFile("Data is too short")

    header = blob[:HEADER_LEN]
    magic, version, time_cost, memory_kib, parallelism, salt, nonce = _HEADER.unpack(header)

    if magic != MAGIC:
        raise NotACloakFile("Not a Cloak file")
    if version != VERSION:
        raise NotACloakFile(f"Unsupported version {version}")
    if not (1 <= time_cost <= MAX_TIME_COST
            and 1 <= parallelism <= MAX_PARALLELISM
            and 8 * parallelism <= memory_kib <= MAX_MEMORY_KIB):
        raise NotACloakFile("Invalid key-derivation settings in header")

    params = KdfParams(time_cost, memory_kib, parallelism)
    key = derive_key(password, salt, params)
    try:
        return AESGCM(key).decrypt(nonce, blob[HEADER_LEN:], header)
    except InvalidTag:
        raise WrongPasswordOrCorrupted("Wrong password, or the file was modified") from None