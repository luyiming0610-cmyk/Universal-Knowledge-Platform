"""Check compatibility exports against an export generated from uv.lock."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEADER = '# Generated from uv.lock; do not edit. Prefer uv sync --locked.\n--extra-index-url https://download.pytorch.org/whl/cpu\n\n'
expected = HEADER + Path(sys.argv[1]).read_text(encoding="utf-8").strip() + "\n"
for filename in ("requirements.txt", "requirements.docker.txt"):
    actual = (ROOT / filename).read_text(encoding="utf-8")
    if actual != expected:
        raise SystemExit(f"Dependency export drift: {filename}")
print("Dependency exports match the lock")
