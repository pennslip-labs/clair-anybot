#!/usr/bin/env python3
"""Zip an authoring bundle for Anytype's Import dialog, with index.json at the archive root.

Usage:  python3 package_bundle.py <bundle-dir> <output.zip>

Runs validate_bundle.py first and refuses to package a bundle that has errors.
"""
import os
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    if len(sys.argv) != 3 or not os.path.isdir(sys.argv[1]):
        print(__doc__)
        return 2
    src, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    if os.path.exists(out):
        print(f"error: {out} already exists; choose a new file name")
        return 2
    if out.startswith(src + os.sep):
        print("error: the zip must be written outside the bundle directory")
        return 2
    rc = subprocess.call([sys.executable, os.path.join(HERE, "validate_bundle.py"), src])
    if rc != 0:
        print("Not packaged: fix the validation errors above first.")
        return 1
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for dirpath, dirnames, filenames in os.walk(src):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            for fn in sorted(filenames):
                if fn.startswith("."):
                    continue
                full = os.path.join(dirpath, fn)
                z.write(full, os.path.relpath(full, src))
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
    assert "index.json" in names, "index.json must sit at the archive root"
    print(f"Packaged {len(names)} file(s) -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
