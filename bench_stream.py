import os, sys, time
sys.path.insert(0, "src")
from cloak.stream import encrypt_stream, decrypt_stream

SIZE_MB = 500
with open("big.bin", "wb") as f:
    for _ in range(SIZE_MB):
        f.write(os.urandom(1 << 20))

t = time.perf_counter()
with open("big.bin", "rb") as s, open("big.locked", "wb") as d:
    encrypt_stream(s, d, "pw")
print(f"encrypt {SIZE_MB} MB: {time.perf_counter() - t:.1f}s")

t = time.perf_counter()
with open("big.locked", "rb") as s, open("big.out", "wb") as d:
    decrypt_stream(s, d, "pw")
print(f"decrypt {SIZE_MB} MB: {time.perf_counter() - t:.1f}s")

print("identical:", open("big.bin", "rb").read() == open("big.out", "rb").read())
os.remove("big.bin"); os.remove("big.locked"); os.remove("big.out")