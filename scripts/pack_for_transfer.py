# -*- coding: utf-8 -*-
"""Package InVEST-ArcGIS-Pro-Toolbox into a portable Full (offline) or Lite (source-only) ZIP archive."""
import argparse
import os
import zipfile

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARENT_DIR = os.path.dirname(ROOT_DIR)

EXCLUDE_DIR_NAMES = {"__pycache__", ".pytest_cache", ".git", ".vscode"}
EXCLUDE_EXTS = (".pyc", ".pyo")


def should_skip(rel_path, mode):
    parts = rel_path.replace("\\", "/").split("/")
    for p in parts:
        if p in EXCLUDE_DIR_NAMES:
            return True
    if mode == "lite" and parts[0] == "_invest_env":
        return True
    low = rel_path.lower()
    if low.endswith(EXCLUDE_EXTS) or low.endswith(".zip"):
        return True
    return False


def build_zip(mode, output_zip):
    os.makedirs(os.path.dirname(os.path.abspath(output_zip)), exist_ok=True)
    top_folder = os.path.basename(ROOT_DIR)
    file_count = 0
    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
        for dirpath, dirnames, filenames in os.walk(ROOT_DIR):
            rel_dir = os.path.relpath(dirpath, ROOT_DIR)
            if rel_dir == ".":
                rel_dir = ""
            # Prune excluded dirs in-place for speed
            dirnames[:] = [
                d for d in dirnames
                if not should_skip(os.path.join(rel_dir, d) if rel_dir else d, mode)
            ]
            for fn in filenames:
                rel_file = os.path.join(rel_dir, fn) if rel_dir else fn
                if should_skip(rel_file, mode):
                    continue
                abs_file = os.path.join(dirpath, fn)
                arcname = os.path.join(top_folder, rel_file)
                zf.write(abs_file, arcname)
                file_count += 1
    size_mb = os.path.getsize(output_zip) / (1024.0 * 1024.0)
    print("Packed {0} files -> {1} ({2:.2f} MB)".format(file_count, output_zip, size_mb))
    return output_zip


def main():
    parser = argparse.ArgumentParser(description="Package portable InVEST_Pro toolbox")
    parser.add_argument("--mode", choices=["full", "lite"], default="full")
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    default_name = (
        "InVEST_Pro_Portable_Full.zip" if args.mode == "full" else "InVEST_Pro_Lite_Source.zip"
    )
    out_zip = args.output or os.path.join(PARENT_DIR, default_name)
    build_zip(args.mode, out_zip)


if __name__ == "__main__":
    main()
