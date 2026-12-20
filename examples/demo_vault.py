import shutil
import sys
from pathlib import Path

sys.path.insert(0, "src")
from cloak.errors import CloakError
from cloak.vault import lock_folder, unlock_file

sandbox = Path("demo_out") / "sandbox"
shutil.rmtree(sandbox, ignore_errors=True)
sandbox.mkdir(parents=True)

folder = sandbox / "Secret Photos"
folder.mkdir()
(folder / "note.txt").write_text("my secret", encoding="utf-8")
(folder / "नेपाली.txt").write_text("नमस्ते", encoding="utf-8")

def show(label):
    print(f"{label:<14}", sorted(p.name for p in sandbox.iterdir()))

show("Before:")
locked = lock_folder(folder, "correct horse battery")
show("After lock:")

try:
    unlock_file(locked, "wrong password")
except CloakError as e:
    print("Wrong password ->", type(e).__name__, "-", e)
show("Still locked:")

restored = unlock_file(locked, "correct horse battery")
show("After unlock:")
print("Contents:", sorted(p.name for p in restored.iterdir()))