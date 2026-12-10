"""Download the injection screener model (ProtectAI's deberta-v3-base-prompt-injection-v2, Apache-2.0, ONNX).

  python scripts/get_screener.py                  download from Hugging Face (about 750 MB)
  python scripts/get_screener.py --from DIR       copy from a folder that already has the onnx/ files

Every file is pinned to one Hugging Face revision and checked against its SHA-256 before it is used, so a
changed or corrupted model is refused. The files go in models/screener/, which git ignores: no model weights
are committed. Runs on the CPU: no GPU is needed to screen.
"""
import argparse
import hashlib
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "models" / "screener"
REPO = "protectai/deberta-v3-base-prompt-injection-v2"
REVISION = "90c9989b1a342275dd0d1a95aad283c04e075671"
FILES = {
    "onnx/model.onnx": "f0ea7f239f765aedbde7c9e163a7cb38a79c5b8853d3f76db5152172047b228c",
    "onnx/tokenizer.json": "752fe5f0d5678ad563e1bd2ecc1ddf7a3ba7e2024d0ac1dba1a72975e26dff2f",
    "onnx/config.json": "3093743035223c46b1497a72e939e56fa0a50afbd7bafbf7eb8aad060b8d23f8",
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(name, src_dir=None):
    out = DEST / Path(name).name
    if out.exists() and sha256(out) == FILES[name]:
        print(f"ok (already here): {out.name}")
        return
    tmp = out.with_suffix(out.suffix + ".part")
    if src_dir:
        shutil.copyfile(Path(src_dir) / name, tmp)
    else:
        url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{name}"
        print(f"downloading {url}")
        req = urllib.request.Request(url, headers={"User-Agent": "inbox-assistant-demo"})
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
    got = sha256(tmp)
    if got != FILES[name]:
        tmp.unlink()
        sys.exit(f"REFUSED {name}: SHA-256 {got} is not the pinned {FILES[name]}")
    tmp.replace(out)
    print(f"ok (hash checked): {out.name}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", help="folder with the model's onnx/ files (still hash-checked)")
    a = ap.parse_args()
    DEST.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        fetch(name, a.src)
    (DEST / "SOURCE.txt").write_text(f"https://huggingface.co/{REPO} at revision {REVISION}\nLicence: Apache-2.0\n",
                                     encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
