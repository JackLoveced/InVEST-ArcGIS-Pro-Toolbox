# -*- coding: utf-8 -*-
"""One-click portable diagnostic check for any target Windows PC & ArcGIS Pro version."""
import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from invest_toolkit import config
from invest_toolkit import manifest
from invest_toolkit import runner


def main():
    print("============================================================")
    print(" InVEST_Pro Portable Toolbox - 环境与迁移自检")
    print("============================================================")
    print("工具箱根目录 :", ROOT_DIR)

    pro_info = config.detect_arcgis_pro_info()
    print("ArcGIS Pro 版本:", pro_info.get("version") or "未通过注册表检测到")
    print("ArcGIS Pro 路径:", pro_info.get("install_dir") or "未检测到")
    print("ArcGIS Python  :", pro_info.get("python_exe") or "未检测到")
    print("Conda 路径     :", config.find_conda_exe() or "未检测到")

    cfg = config.load_config()
    py_exe = config.resolve_python_exe()
    print("配置 python_exe:", cfg.get("python_exe"))
    print("解析 python_exe:", py_exe or "未找到")

    if not py_exe or not os.path.isfile(py_exe):
        print("\n[FAIL] 未找到可用 _invest_env。请先双击运行“一键初始化环境.bat”。")
        return 1

    mf = manifest.load_manifest()
    print("清单模型数量   :", mf.get("model_count", 0))

    print("\n--- 1. 验证 _invest_env 与 C++ 编译扩展 ---")
    diag = runner.run_worker_action("diagnostics", {}, check_cancel=False)
    print("  Python       :", diag.get("python_executable"))
    print("  InVEST 版本  :", diag.get("invest_version"))
    print("  GDAL 版本    :", diag.get("gdal_version"))
    print("  EPSG:4326    :", diag.get("epsg4326_status"))
    print("  PROJ 搜索路径:", diag.get("proj_search_paths"))
    failed = {k: v for k, v in diag.get("modules", {}).items() if v != "OK"}
    if failed or diag.get("epsg4326_status") != "OK":
        print("[FAIL] 存在异常模块:", failed)
        return 1
    print("  [PASS] 全部 InVEST 与 C++ 扩展导入正常。")

    print("\n--- 2. 验证 ArcGIS Pro arcpy 工具箱导入 ---")
    try:
        import arcpy
        pyt_path = os.path.join(ROOT_DIR, "InVEST_Pro.pyt")
        arcpy.ImportToolbox(pyt_path)
        tools = arcpy.ListTools("*_invest")
        print("  arcpy.ImportToolbox 成功，已注册工具数:", len(tools))
        if len(tools) < 26:
            print("[FAIL] 注册工具数量异常偏少。")
            return 1
        print("  [PASS] ArcGIS Pro 工具箱加载验证通过。")
    except ImportError:
        print("  [WARN] 当前 Python 非 ArcGIS Pro 环境，跳过 arcpy.ImportToolbox 测试。")
        print("         (使用“一键自检与诊断.bat”会自动调用 ArcGIS Pro Python 执行完整测试)")
    except Exception as exc:
        print("  [FAIL] arcpy.ImportToolbox 失败:", exc)
        return 1

    print("\n[SUCCESS] 所有便携性与运行环境检查均已通过！可直接迁移或添加到 ArcGIS Pro 使用。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
