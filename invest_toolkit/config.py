# -*- coding: utf-8 -*-
"""Portable configuration, ArcGIS Pro registry detection, and Python runtime resolution."""
import json
import os
import shutil
import sys

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLBOX_DIR = os.path.dirname(PACKAGE_DIR)
CONFIG_PATH = os.path.join(TOOLBOX_DIR, "invest_config.json")
MANIFEST_PATH = os.path.join(PACKAGE_DIR, "models_manifest.json")

DEFAULT_CONFIG = {
    "python_exe": "auto",
    "language": "bilingual",
    "default_n_workers": -1,
    "conda_channel": "conda-forge",
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    return cfg


def save_config(cfg):
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg or {})
    local_py = os.path.normpath(os.path.join(TOOLBOX_DIR, "_invest_env", "python.exe"))
    py_val = merged.get("python_exe")
    if py_val and py_val != "auto":
        if os.path.normcase(os.path.normpath(py_val)) == os.path.normcase(local_py):
            merged["python_exe"] = "auto"
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    return merged


def detect_arcgis_pro_info():
    """Detect ArcGIS Pro install path, version, and Python env via Registry or arcpy."""
    info = {
        "install_dir": "",
        "version": "",
        "python_conda_root": "",
        "python_conda_env": "",
        "python_exe": "",
    }
    if os.name == "nt":
        try:
            import winreg
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for subkey in (r"SOFTWARE\ESRI\ArcGISPro", r"SOFTWARE\WOW6432Node\ESRI\ArcGISPro"):
                    try:
                        with winreg.OpenKey(hive, subkey) as key:
                            for reg_name, dict_key in (
                                ("InstallDir", "install_dir"),
                                ("Version", "version"),
                                ("PythonCondaRoot", "python_conda_root"),
                                ("PythonCondaEnv", "python_conda_env"),
                            ):
                                if not info[dict_key]:
                                    try:
                                        val, _ = winreg.QueryValueEx(key, reg_name)
                                        if val:
                                            info[dict_key] = str(val).strip()
                                    except OSError:
                                        pass
                    except OSError:
                        pass
        except Exception:
            pass

    if not info["install_dir"] or not info["version"]:
        try:
            import arcpy
            ai = arcpy.GetInstallInfo()
            info["install_dir"] = info["install_dir"] or str(ai.get("InstallDir", ""))
            info["version"] = info["version"] or str(ai.get("Version", ""))
        except Exception:
            pass

    # Derive ArcGIS Pro Python executable
    candidates = []
    if info["python_conda_root"] and info["python_conda_env"]:
        candidates.append(
            os.path.join(info["python_conda_root"], "envs", info["python_conda_env"], "python.exe")
        )
        candidates.append(os.path.join(info["python_conda_env"], "python.exe"))
    if info["install_dir"]:
        candidates.append(
            os.path.join(info["install_dir"], "bin", "Python", "envs", "arcgispro-py3", "python.exe")
        )
    for cand in candidates:
        if cand and os.path.isfile(cand):
            info["python_exe"] = os.path.normpath(cand)
            break

    return info


def find_conda_exe():
    """Find conda.exe from ArcGIS Pro registry, PATH, or common Anaconda/Miniconda locations."""
    pro_info = detect_arcgis_pro_info()
    candidates = []
    if pro_info.get("python_conda_root"):
        candidates.append(os.path.join(pro_info["python_conda_root"], "Scripts", "conda.exe"))
    if pro_info.get("install_dir"):
        candidates.append(os.path.join(pro_info["install_dir"], "bin", "Python", "Scripts", "conda.exe"))

    which_conda = shutil.which("conda")
    if which_conda:
        candidates.append(which_conda)

    user_home = os.path.expanduser("~")
    for base in (
        r"C:\ProgramData\anaconda3",
        r"C:\ProgramData\miniconda3",
        r"C:\ProgramData\miniforge3",
        os.path.join(user_home, "anaconda3"),
        os.path.join(user_home, "miniconda3"),
        os.path.join(user_home, "miniforge3"),
        os.path.join(user_home, "mambaforge"),
    ):
        candidates.append(os.path.join(base, "Scripts", "conda.exe"))

    for path in candidates:
        if path and os.path.isfile(path):
            return os.path.normpath(path)
    return None


def _conda_env_candidates():
    roots = [
        os.path.join(TOOLBOX_DIR, "_invest_env"),
        os.path.join(os.path.expanduser("~"), ".conda", "envs", "invest_pyt"),
        os.path.join(os.path.expanduser("~"), ".conda", "envs", "invest"),
        r"C:\ProgramData\anaconda3\envs\invest_pyt",
        r"C:\ProgramData\anaconda3\envs\invest",
        os.path.join(os.path.expanduser("~"), "miniconda3", "envs", "invest_pyt"),
        os.path.join(os.path.expanduser("~"), "miniconda3", "envs", "invest"),
    ]
    return [os.path.join(r, "python.exe") for r in roots]


def _resolve_candidate_path(raw_path):
    if not raw_path or raw_path == "auto":
        return None
    p = os.path.expanduser(str(raw_path).strip())
    if not os.path.isabs(p):
        p = os.path.join(TOOLBOX_DIR, p)
    return os.path.normpath(p)


def resolve_python_exe(override_path=None):
    """Resolve the Python executable hosting natcap.invest (portable across PCs)."""
    candidates = []
    ov = _resolve_candidate_path(override_path)
    if ov:
        candidates.append(ov)

    cfg = load_config()
    cfg_py = _resolve_candidate_path(cfg.get("python_exe"))
    if cfg_py:
        candidates.append(cfg_py)

    # Always prioritize local portable _invest_env if config is "auto" or stale
    candidates.extend(_conda_env_candidates())

    exe = sys.executable or ""
    if exe.lower().endswith("arcgispro.exe"):
        pro_info = detect_arcgis_pro_info()
        if pro_info.get("python_exe"):
            candidates.append(pro_info["python_exe"])
        candidates.append(
            os.path.join(os.path.dirname(exe), "Python", "envs", "arcgispro-py3", "python.exe")
        )
    elif exe:
        candidates.append(exe)

    for path in candidates:
        if path and os.path.isfile(path):
            return os.path.normpath(path)
    return None


def get_env_dir_from_python(python_exe):
    if not python_exe:
        return None
    parent = os.path.dirname(os.path.abspath(python_exe))
    if os.path.basename(parent).lower() == "scripts":
        return os.path.dirname(parent)
    return parent
