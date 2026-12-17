"""The page's script for tests that check what it says: every file in js/ as one text (index.html loads js/main.js,
which imports the others)."""
import glob, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def script() -> str:
    parts = []
    for name in sorted(glob.glob(os.path.join(ROOT, "js", "*.js"))):
        with open(name, encoding="utf-8") as f:
            parts.append(f.read())
    return "\n".join(parts)
