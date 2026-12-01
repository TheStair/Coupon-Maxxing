"""Build bookmarklet URLs from coupons.js.

Usage: python3 bookmarklets/build.py
Writes clip-and-export / export-coupons / export-purchases .bookmarklet.txt
files and prints them. Paste each as the URL of a new browser bookmark.
"""
import re
import urllib.parse
from pathlib import Path

HERE = Path(__file__).parent
VARIANTS = {"clip-and-export": "true", "export-coupons": "false"}


def build(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)          # block comments
    lines = [l.strip() for l in src.splitlines()]
    code = " ".join(l for l in lines if l and not l.startswith("//"))
    return "javascript:" + urllib.parse.quote(code, safe="()[]{}=>,.;:!?'\"&|+-*/<>_$ ")


if __name__ == "__main__":
    src = (HERE / "coupons.js").read_text()
    builds = {name: src.replace("__CLIP__", clip) for name, clip in VARIANTS.items()}
    builds["export-purchases"] = (HERE / "purchases.js").read_text()
    for name, code in builds.items():
        out = build(code)
        (HERE / f"{name}.bookmarklet.txt").write_text(out + "\n")
        print(f"# {name} ({len(out)} chars)\n{out}\n")
