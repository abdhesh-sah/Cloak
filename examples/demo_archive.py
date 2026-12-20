import sys, shutil
from pathlib import Path
sys.path.insert(0, "src")
from cloak.archive import pack_folder, unpack_folder
from cloak.stream import EncryptingWriter, DecryptingReader

src = Path("demo_out") / "demo_folder"; src.mkdir(parents=True, exist_ok=True)
(src / "note.txt").write_text("my secret", encoding="utf-8")
(src / "नेपाली.txt").write_text("नमस्ते", encoding="utf-8")

with open("demo.locked", "wb") as f, EncryptingWriter(f, "demo-password") as w:
    pack_folder(src, w)
print("locked ->", Path("demo.locked").stat().st_size, "bytes")

out = Path("demo_out"); shutil.rmtree(out, ignore_errors=True); out.mkdir()
with open("demo.locked", "rb") as f:
    print("restored folder:", unpack_folder(DecryptingReader(f, "demo-password"), out))
print(sorted(p.name for p in (out / "demo_folder").iterdir()))