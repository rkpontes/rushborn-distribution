#!/usr/bin/env python3
"""Verify one downloaded asset against a Godot SHA512-SUMS.txt file."""
import hashlib
from pathlib import Path
import sys


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("usage: verify_sha512.py SHA512-SUMS.txt ASSET")
    sums = Path(sys.argv[1])
    target = Path(sys.argv[2])
    expected = None
    for line in sums.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].lstrip("*") == target.name:
            expected = parts[0]
            break
    if expected is None:
        raise SystemExit(f"No checksum for {target.name}")
    value = hashlib.sha512()
    with target.open("rb") as source:
        while data := source.read(1024 * 1024):
            value.update(data)
    if value.hexdigest() != expected:
        raise SystemExit(f"Checksum mismatch for {target.name}")


if __name__ == "__main__":
    main()
