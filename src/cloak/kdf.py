"""Password -> encryption key, using Argon2id."""

import os
import unicodedata
from dataclasses import dataclass

from argon2.low_level import Type, hash_secret_raw

SALT_LEN = 16   # bytes
KEY_LEN = 32    # bytes = 256 bits, what AES-256 needs

# Limits on KDF settings read from a file (the file is untrusted).
MAX_TIME_COST = 20
MAX_MEMORY_KIB = 1 << 20   # 1 GiB
MAX_PARALLELISM = 16


@dataclass(frozen=True)
class KdfParams:
    """Argon2id cost settings. They are stored (authenticated) in every file header."""
    time_cost: int = 3          # number of passes
    memory_kib: int = 65536     # 64 MiB of RAM per guess
    parallelism: int = 4        # threads


DEFAULT_PARAMS = KdfParams()


def new_salt() -> bytes:
    """A fresh random salt. Make a new one for every locked folder."""
    return os.urandom(SALT_LEN)


def _prepare_password(password: str) -> bytes:
    if not password:
        raise ValueError("Password must not be empty")
    # NFKC makes visually identical text produce identical bytes
    # (for example "é" typed as one character vs. e + accent).
    return unicodedata.normalize("NFKC", password).encode("utf-8")


def derive_key(password: str, salt: bytes, params: KdfParams = DEFAULT_PARAMS) -> bytes:
    """Return a 32-byte key derived from the password and salt."""
    if len(salt) != SALT_LEN:
        raise ValueError(f"Salt must be {SALT_LEN} bytes")
    return hash_secret_raw(
        secret=_prepare_password(password),
        salt=salt,
        time_cost=params.time_cost,
        memory_cost=params.memory_kib,
        parallelism=params.parallelism,
        hash_len=KEY_LEN,
        type=Type.ID,
    )
