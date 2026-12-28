"""Tiny failing local step for the resume demonstration."""
import pathlib
import sys

gate, output = map(pathlib.Path, sys.argv[1:3])
if gate.read_text(encoding="utf-8").strip() != "ready":
    # Produce an intentionally incomplete output; never commit it on failure.
    output.write_text("partial\n", encoding="utf-8")
    raise SystemExit(7)
output.write_text("ready\n", encoding="utf-8")
