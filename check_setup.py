from argon2.low_level import hash_secret_raw, Type
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import os

key = hash_secret_raw(
    secret=b"test-password",
    salt=os.urandom(16),
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    type=Type.ID,
)
print("Key length:", len(key))

aes = AESGCM(key)
nonce = os.urandom(12)
ct = aes.encrypt(nonce, b"hello", None)
print("Decrypted:", aes.decrypt(nonce, ct, None))