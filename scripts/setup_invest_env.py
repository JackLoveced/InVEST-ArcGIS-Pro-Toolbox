# -*- coding: utf-8 -*-
"""Portable conda-forge runtime installer/verifier for InVEST_Pro.pyt (Python 3.6+)."""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from invest_toolkit import config

DEFAULT_ENV_DIR = os.path.join(ROOT_DIR, "_invest_env")

REQUIRED_IMPORTS = [
    "natcap.invest",
    "natcap.invest.models",
    "pygeoprocessing",
    "pygeoprocessing.geoprocessing_core",
    "pygeoprocessing.routing.routing",
    "pygeoprocessing.routing.watershed",
    "natcap.invest.delineateit.delineateit_core",
    "natcap.invest.ndr.ndr_core",
    "natcap.invest.sdr.sdr_core",
    "natcap.invest.seasonal_water_yield.seasonal_water_yield_core",
    "natcap.invest.scenic_quality.viewshed",
    "natcap.invest.recreation.out_of_core_quadtree",
    "osgeo.gdal",
    "osgeo.osr",
]


def _repair_cached_invest_pkgs():
    """Fix conda 26.x partial extraction bug on natcap.invest*.conda if present."""
    pkg_roots = [
        os.path.join(os.path.expanduser("~"), ".conda", "pkgs"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "conda", "conda", "pkgs"),
        r"C:\ProgramData\anaconda3\pkgs",
    ]
    for root in pkg_roots:
        if not root or not os.path.isdir(root):
            continue
        for archive in glob.glob(os.path.join(root, "natcap.invest-*.conda")):
            pkg_dir = archive[:-6]
            ds_py = os.path.join(pkg_dir, "Lib", "site-packages", "natcap", "invest", "datastack.py")
            if os.path.isdir(pkg_dir) and not os.path.isfile(ds_py):
                try:
                    from conda_package_handling.api import extract
                    shutil.rmtree(pkg_dir, ignore_errors=True)
                    extract(archive, dest_dir=pkg_dir)
                except Exception:
                    shutil.rmtree(pkg_dir, ignore_errors=True)


def build_clean_env(env_dir):
    env = os.environ.copy()
    for key in (
        "GDAL_DATA",
        "GDAL_DRIVER_PATH",
        "PROJ_LIB",
        "PROJ_DATA",
        "PYTHONHOME",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "CONDA_PREFIX",
        "CONDA_DEFAULT_ENV",
        "CONDA_SHLVL",
    ):
        env.pop(key, None)

    prepend_dirs = [
        env_dir,
        os.path.join(env_dir, "Library", "bin"),
        os.path.join(env_dir, "Scripts"),
        os.path.join(env_dir, "Library", "usr", "bin"),
        os.path.join(env_dir, "Library", "mingw-w64", "bin"),
    ]
    existing_path = env.get("PATH", "")
    env["PATH"] = os.pathsep.join(
        [d for d in prepend_dirs if os.path.isdir(d)] + ([existing_path] if existing_path else [])
    )
    env["CONDA_PREFIX"] = env_dir
    gdal_data = os.path.join(env_dir, "Library", "share", "gdal")
    proj_data = os.path.join(env_dir, "Library", "share", "proj")
    if os.path.isdir(gdal_data):
        env["GDAL_DATA"] = gdal_data
    if os.path.isdir(proj_data):
        env["PROJ_DATA"] = proj_data
        env["PROJ_LIB"] = proj_data
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def create_env(env_dir, channel="conda-forge", python_version="3.12", openblas=False):
    conda_exe = config.find_conda_exe()
    if not conda_exe:
        raise RuntimeError(
            "未检测到 conda.exe。请确认已安装 ArcGIS Pro（内置 conda）或 Miniconda/Anaconda。"
        )

    channels = [channel]
    if channel == "conda-forge":
        channels.extend([
            channel,
            "https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/conda-forge",
        ])

    specs = ["python={0}".format(python_version), "natcap.invest"]
    if openblas:
        specs.append("libblas=*=*openblas")

    last_err = None
    for ch in channels:
        _repair_cached_invest_pkgs()
        cmd = [
            conda_exe,
            "create",
            "-y",
            "-p",
            env_dir,
            "-c",
            ch,
            "--override-channels",
        ] + specs
        print("Running:", " ".join(cmd), flush=True)
        proc = subprocess.run(cmd)
        if proc.returncode == 0:
            return
        last_err = "conda create failed with exit code {0} on channel {1}".format(proc.returncode, ch)
        if os.path.isdir(env_dir):
            shutil.rmtree(env_dir, ignore_errors=True)
    raise RuntimeError(last_err or "conda create failed")


def verify_env(env_dir):
    python_exe = os.path.join(env_dir, "python.exe")
    if not os.path.isfile(python_exe):
        raise FileNotFoundError("Missing python.exe at {0}".format(python_exe))

    code = (
        "import importlib, json\n"
        "from osgeo import gdal, osr\n"
        "import natcap.invest, natcap.invest.models\n"
        "mods = {mods!r}\n"
        "failed = []\n"
        "for m in mods:\n"
        "    try:\n"
        "        importlib.import_module(m)\n"
        "    except Exception as e:\n"
        "        failed.append((m, repr(e)))\n"
        "srs = osr.SpatialReference()\n"
        "epsg_rc = srs.ImportFromEPSG(4326)\n"
        "out = {{\n"
        "    'invest_version': natcap.invest.__version__,\n"
        "    'gdal_version': gdal.__version__,\n"
        "    'epsg4326_rc': epsg_rc,\n"
        "    'model_count': len(natcap.invest.models.model_id_to_spec),\n"
        "    'failed_imports': failed,\n"
        "}}\n"
        "print(json.dumps(out, ensure_ascii=False, indent=2))\n"
        "raise SystemExit(1 if failed or epsg_rc != 0 else 0)\n"
    ).format(mods=REQUIRED_IMPORTS)

    proc = subprocess.run(
        [python_exe, "-c", code],
        env=build_clean_env(env_dir),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        encoding="utf-8",
    )
    print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)
    if proc.returncode != 0:
        raise RuntimeError("Environment verification failed with code {0}".format(proc.returncode))
    return json.loads(proc.stdout)


def main():
    parser = argparse.ArgumentParser(description="Setup portable natcap.invest runtime")
    parser.add_argument("--env-dir", default=DEFAULT_ENV_DIR)
    parser.add_argument("--channel", default="conda-forge")
    parser.add_argument("--python-version", default="3.12")
    parser.add_argument("--openblas", action="store_true", help="Prefer OpenBLAS over MKL for smaller size")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()

    if not args.verify_only and not os.path.isfile(os.path.join(args.env_dir, "python.exe")):
        create_env(
            args.env_dir,
            channel=args.channel,
            python_version=args.python_version,
            openblas=args.openblas,
        )
    verify_env(args.env_dir)

    cfg = config.load_config()
    if os.path.normcase(os.path.abspath(args.env_dir)) == os.path.normcase(os.path.abspath(DEFAULT_ENV_DIR)):
        cfg["python_exe"] = "auto"
    else:
        cfg["python_exe"] = os.path.abspath(args.env_dir) + os.sep + "python.exe"
    config.save_config(cfg)
    print("OK: _invest_env ready at {0}".format(args.env_dir))


if __name__ == "__main__":
    main()
