# -*- coding: utf-8 -*-
"""Comprehensive portability, cross-version, and relocation E2E verification for InVEST-ArcGIS-Pro-Toolbox."""
import ast
import csv
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile

import arcpy
import numpy as np

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PYT_PATH = os.path.join(ROOT_DIR, "InVEST_Pro.pyt")
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from invest_toolkit import config
from invest_toolkit import expr_eval
from invest_toolkit import manifest


def _load_pyt_module():
    loader = importlib.machinery.SourceFileLoader("InVEST_Pro_new_pyt", PYT_PATH)
    spec = importlib.util.spec_from_loader("InVEST_Pro_new_pyt", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _create_raster_tif(out_tif, arr, epsg=32610, origin_x=500000.0, origin_y=4500000.0, cell_size=30.0):
    sr = arcpy.SpatialReference(epsg)
    lower_left = arcpy.Point(origin_x, origin_y - arr.shape[0] * cell_size)
    ras = arcpy.NumPyArrayToRaster(arr, lower_left, cell_size, cell_size, value_to_nodata=-9999)
    arcpy.management.DefineProjection(ras, sr)
    ras.save(out_tif)
    return out_tif


def test_static_cross_version_and_portability():
    print("\n[TEST 1] Static Cross-Version & Zero-Hardcoded-Path Audit...")
    checked_files = []
    for dirpath, dirnames, filenames in os.walk(ROOT_DIR):
        dirnames[:] = [d for d in dirnames if d not in ("_invest_env", "__pycache__", ".git")]
        for fn in filenames:
            if fn.endswith((".py", ".pyt")):
                checked_files.append(os.path.join(dirpath, fn))

    assert len(checked_files) >= 12, f"Expected >= 12 source files, found {len(checked_files)}"

    for fpath in checked_files:
        rel = os.path.relpath(fpath, ROOT_DIR)
        with open(fpath, "r", encoding="utf-8") as f:
            src = f.read()
        tree = ast.parse(src, filename=rel)
        is_test = rel.startswith("tests" + os.sep)
        for node in ast.walk(tree):
            if isinstance(node, getattr(ast, "NamedExpr", ())):
                raise AssertionError(f"Walrus operator ':=' found in {rel}")
            if isinstance(node, getattr(ast, "Match", ())):
                raise AssertionError(f"Python 3.10 match/case found in {rel}")
            if isinstance(node, ast.Call):
                # Check subprocess.*(..., text=True)
                if isinstance(node.func, ast.Attribute) and node.func.attr in ("run", "Popen", "check_output"):
                    for kw in node.keywords:
                        if kw.arg == "text":
                            raise AssertionError(f"subprocess(..., text=...) not Py3.6-safe in {rel}")
                # Check arcpy.Parameter(..., category=...)
                if isinstance(node.func, ast.Attribute) and node.func.attr == "Parameter":
                    for kw in node.keywords:
                        if kw.arg == "category":
                            raise AssertionError(f"arcpy.Parameter(..., category=...) not Pro 2.x-safe in {rel}")
                # Check ExportFeatures (Pro 3.0+ only)
                if isinstance(node.func, ast.Attribute) and node.func.attr == "ExportFeatures":
                    raise AssertionError(f"Pro 3.0-only ExportFeatures found in {rel}")
                # Verify no hardcoded machine paths inside code (tests excluded)
        if not is_test:
            parent_dir = os.path.dirname(ROOT_DIR)
            user_home = os.path.expanduser("~")
            forbidden_paths = [
                parent_dir,
                parent_dir.replace("\\", "/"),
                user_home,
                user_home.replace("\\", "/"),
                "C:\\Program Files\\ArcGIS",
                "c:\\arcgis_pro",
            ]
            for forbidden in forbidden_paths:
                if forbidden and forbidden.lower() in src.lower():
                    raise AssertionError(f"Hardcoded path '{forbidden}' found in {rel}")

    # Check config, manifest, and all 35 XML files for zero machine-specific paths
    cfg_raw = open(os.path.join(ROOT_DIR, "invest_config.json"), "r", encoding="utf-8").read()
    assert json.loads(cfg_raw).get("python_exe") == "auto", "invest_config.json python_exe must be 'auto'"
    parent_dir = os.path.dirname(ROOT_DIR)
    user_home = os.path.expanduser("~")
    forbidden_paths = [
        parent_dir,
        parent_dir.replace("\\", "/"),
        user_home,
        user_home.replace("\\", "/"),
        "C:\\Program Files\\ArcGIS",
        "c:\\arcgis_pro",
    ]
    for check_file in [
        os.path.join(ROOT_DIR, "invest_config.json"),
        os.path.join(ROOT_DIR, "invest_toolkit", "models_manifest.json"),
    ] + [os.path.join(ROOT_DIR, fn) for fn in os.listdir(ROOT_DIR) if fn.endswith(".pyt.xml")]:
        txt = open(check_file, "r", encoding="utf-8").read()
        for forbidden in forbidden_paths:
            assert forbidden.lower() not in txt.lower(), f"Hardcoded path '{forbidden}' in {check_file}"

    # Verify legacy AST node support in expr_eval
    if hasattr(ast, "Num") and hasattr(ast, "Str") and hasattr(ast, "NameConstant"):
        assert expr_eval._eval_node(ast.Num(n=42), {}) == 42
        assert expr_eval._eval_node(ast.Str(s="D8"), {}) == "D8"
        assert expr_eval._eval_node(ast.NameConstant(value=True), {}) is True

    print(f"  PASS: Audited {len(checked_files)} Python/PYT files + config + manifest + XMLs.")


def test_toolbox_import_and_ui_integrity():
    print("\n[TEST 2] Toolbox Import, UI Integrity & XML Check...")
    t0 = time.monotonic()
    arcpy.ImportToolbox(PYT_PATH)
    print(f"  arcpy.ImportToolbox elapsed: {time.monotonic() - t0:.3f}s")

    pyt_mod = _load_pyt_module()
    tb = pyt_mod.Toolbox()
    mf = manifest.load_manifest()
    listed = arcpy.ListTools("*_invest")
    assert len(listed) == len(tb.tools) == mf["model_count"] + 8
    assert not any(n.startswith("_") for n in listed), f"Unexpected private tool names: {listed}"

    for tool_cls in tb.tools:
        inst = tool_cls()
        params = inst.getParameterInfo()
        assert params and len(params) >= 1
        if hasattr(inst, "updateParameters"):
            inst.updateParameters(params)
        if hasattr(inst, "updateMessages"):
            inst.updateMessages(params)
        xml_path = os.path.join(ROOT_DIR, f"InVEST_Pro.{tool_cls.__name__}.pyt.xml")
        assert os.path.isfile(xml_path), f"Missing XML: {xml_path}"
        ET.parse(xml_path)

    ET.parse(os.path.join(ROOT_DIR, "InVEST_Pro.pyt.xml"))
    print(f"  PASS: {len(tb.tools)} tools + 35 XML files verified.")
    return pyt_mod


def test_inplace_models_and_gdb_vector_bridge(pyt_mod):
    print("\n[TEST 3] In-Place Diagnostics, Carbon, GDB Raster & Vector Bridge, RouteDEM & Utilities...")
    res = arcpy.invest.EnvSetupTool(action="Diagnose Only (仅诊断当前环境)")
    msgs = res.getMessages()
    assert "诊断通过" in msgs
    assert config.load_config().get("python_exe") == "auto", "EnvSetupTool should keep python_exe='auto'"

    tmp = tempfile.mkdtemp(prefix="invest_port_e2e_")
    try:
        data_dir = os.path.join(tmp, "data")
        os.makedirs(data_dir, exist_ok=True)

        lulc_arr = np.ones((10, 10), dtype=np.int32)
        lulc_arr[0:5, 5:10] = 2
        lulc_arr[5:10, :] = 3
        lulc_tif = _create_raster_tif(os.path.join(data_dir, "lulc.tif"), lulc_arr)

        pools_csv = os.path.join(data_dir, "carbon_pools.csv")
        with open(pools_csv, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["lucode", "C_above", "C_below", "C_soil", "C_dead"])
            w.writerow([1, 10.0, 5.0, 20.0, 2.0])
            w.writerow([2, 20.0, 10.0, 30.0, 4.0])
            w.writerow([3, 1.0, 2.0, 15.0, 0.5])

        # Carbon GeoTIFF + .invs.json + .py
        ws_c = os.path.join(tmp, "ws_carbon")
        saved_json = os.path.join(tmp, "carbon.invs.json")
        exported_py = os.path.join(tmp, "carbon.py")
        arcpy.invest.Carbon(
            workspace_dir=ws_c,
            lulc_bas_path=lulc_tif,
            carbon_pools_path=pools_csv,
            calc_sequestration=False,
            do_valuation=False,
            opt_save_paramset=saved_json,
            opt_export_python=exported_py,
            opt_add_outputs_to_map=False,
        )
        out_arr = arcpy.RasterToNumPyArray(arcpy.Raster(os.path.join(ws_c, "c_storage_bas.tif")))
        assert np.isclose(out_arr[0, 0], 37.0) and np.isclose(out_arr[0, 9], 64.0) and np.isclose(out_arr[9, 0], 18.5)

        # File Geodatabase (.gdb) Raster + Vector Bridge
        gdb_path = os.path.join(tmp, "bridge_test.gdb")
        arcpy.management.CreateFileGDB(tmp, "bridge_test.gdb")
        gdb_lulc = os.path.join(gdb_path, "lulc_gdb")
        arcpy.management.CopyRaster(lulc_tif, gdb_lulc)

        # Create a synthetic polygon in test.gdb to verify universal CreateSQLiteDatabase + CopyFeatures
        sr = arcpy.SpatialReference(32610)
        gdb_poly = os.path.join(gdb_path, "aoi_gdb")
        arcpy.management.CreateFeatureclass(gdb_path, "aoi_gdb", "POLYGON", spatial_reference=sr)
        with arcpy.da.InsertCursor(gdb_poly, ["SHAPE@"]) as cur:
            ring = arcpy.Array([
                arcpy.Point(500000.0, 4499700.0),
                arcpy.Point(500300.0, 4499700.0),
                arcpy.Point(500300.0, 4500000.0),
                arcpy.Point(500000.0, 4500000.0),
                arcpy.Point(500000.0, 4499700.0),
            ])
            cur.insertRow([arcpy.Polygon(ring, sr)])

        from invest_toolkit import arcgis_bridge
        staged_vec = arcgis_bridge.stage_input_path(
            gdb_poly, "vector", "aoi_path", os.path.join(tmp, "vec_stage")
        )
        assert os.path.isfile(staged_vec) and staged_vec.lower().endswith((".gpkg", ".shp")), f"Vector staging failed: {staged_vec}"
        print(f"  PASS: GDB Vector staged universally -> {os.path.basename(staged_vec)}")

        ws_gdb = os.path.join(tmp, "ws_gdb")
        arcpy.invest.Carbon(
            workspace_dir=ws_gdb,
            lulc_bas_path=gdb_lulc,
            carbon_pools_path=pools_csv,
            calc_sequestration=False,
            do_valuation=False,
            opt_add_outputs_to_map=False,
        )
        assert os.path.isfile(os.path.join(ws_gdb, "_arcgis_inputs", "lulc_bas_path.tif"))
        assert os.path.isfile(os.path.join(ws_gdb, "c_storage_bas.tif"))

        # RouteDEM C++ routing
        y_idx, x_idx = np.mgrid[0:20, 0:20]
        dem_arr = (1000.0 - x_idx * 5.0 - y_idx * 3.0).astype(np.float32)
        dem_tif = _create_raster_tif(os.path.join(data_dir, "dem.tif"), dem_arr)
        ws_dem = os.path.join(tmp, "ws_dem")
        arcpy.invest.RouteDem(
            workspace_dir=ws_dem,
            dem_path=dem_tif,
            dem_band_index=1,
            algorithm="D8",
            calculate_flow_direction=True,
            calculate_flow_accumulation=True,
            calculate_slope=True,
            calculate_stream_threshold=False,
            calculate_downslope_distance=False,
            opt_add_outputs_to_map=False,
        )
        for fname in ("filled.tif", "flow_direction.tif", "flow_accumulation.tif", "slope.tif"):
            assert os.path.isfile(os.path.join(ws_dem, fname))

        # Utility tools
        tpl_dir = os.path.join(tmp, "tpls")
        arcpy.invest.InspectModelSpecTool(model_id="carbon", template_output_dir=tpl_dir)
        arcpy.invest.InspectModelSpecTool(model_id="sdr", template_output_dir=tpl_dir)
        assert os.path.isfile(os.path.join(tpl_dir, "carbon_carbon_pools_path_template.csv"))
        assert os.path.isfile(os.path.join(tpl_dir, "sdr_biophysical_table_path_template.csv"))

        arcpy.invest.ValidateDatastackTool(datastack_path=saved_json, fail_on_error=True)

        ws_ds = os.path.join(tmp, "ws_ds")
        arcpy.invest.RunDatastackTool(
            datastack_path=saved_json,
            workspace_override=ws_ds,
            generate_report=False,
            generate_metadata=True,
            add_outputs_to_map=False,
        )
        assert os.path.isfile(os.path.join(ws_ds, "c_storage_bas.tif"))

        arch = os.path.join(tmp, "carbon.invest.tar.gz")
        arcpy.invest.BuildDatastackArchiveTool(paramset_path=saved_json, archive_path=arch)
        assert os.path.isfile(arch)

        exp_py2 = os.path.join(tmp, "exp2.py")
        arcpy.invest.ExportPythonScriptTool(paramset_path=saved_json, output_py=exp_py2)
        assert os.path.isfile(exp_py2)

        bdir = os.path.join(tmp, "batch")
        os.makedirs(bdir, exist_ok=True)
        for idx in (1, 2):
            d = json.load(open(saved_json, "r", encoding="utf-8"))
            d["args"]["workspace_dir"] = os.path.join(tmp, f"ws_b{idx}")
            json.dump(d, open(os.path.join(bdir, f"r{idx}.invs.json"), "w", encoding="utf-8"))
        arcpy.invest.BatchRunTool(paramset_folder=bdir, stop_on_error=True, generate_report=False)
        assert os.path.isfile(os.path.join(tmp, "ws_b1", "c_storage_bas.tif"))
        assert os.path.isfile(os.path.join(tmp, "ws_b2", "c_storage_bas.tif"))

        # UI load_paramset_file auto-fill
        ct = pyt_mod.Carbon()
        cp = ct.getParameterInfo()
        cm = {p.name: p for p in cp}
        cm["load_paramset_file"].value = saved_json
        ct.updateParameters(cp)
        assert cm["lulc_bas_path"].valueAsText and cm["carbon_pools_path"].valueAsText
        assert cm["lulc_alt_path"].enabled is False
        cm["calc_sequestration"].value = True
        ct.updateParameters(cp)
        ct.updateMessages(cp)
        assert cm["lulc_alt_path"].enabled is True and cm["lulc_alt_path"].hasError()

        print("  PASS: All in-place models, GDB raster/vector bridges, and utility tools verified.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_relocation_chinese_and_spaces_path():
    print("\n[TEST 4] True Relocation Migration Test (Chinese + Spaces Path)...")
    base_tmp = tempfile.mkdtemp(prefix="reloc_base_")
    moved_dir = os.path.join(base_tmp, "迁移测试 目录", "InVEST_Moved")
    junction_env = os.path.join(moved_dir, "_invest_env")
    try:
        os.makedirs(moved_dir, exist_ok=True)
        shutil.copy2(PYT_PATH, os.path.join(moved_dir, "InVEST_Pro.pyt"))
        shutil.copy2(os.path.join(ROOT_DIR, "invest_config.json"), os.path.join(moved_dir, "invest_config.json"))
        shutil.copytree(
            os.path.join(ROOT_DIR, "invest_toolkit"),
            os.path.join(moved_dir, "invest_toolkit"),
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        # Create directory junction so Windows sees the relocated Chinese+space path cleanly
        src_env = os.path.join(ROOT_DIR, "_invest_env")
        mk = subprocess.run(
            ["cmd", "/c", "mklink", "/J", junction_env, src_env],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            universal_newlines=True,
        )
        assert mk.returncode == 0, f"mklink /J failed: {mk.stdout}"

        child_code = f"""
import csv, os, sys
import arcpy, numpy as np

moved_dir = {moved_dir!r}
pyt = os.path.join(moved_dir, 'InVEST_Pro.pyt')
arcpy.ImportToolbox(pyt)

res = arcpy.invest.EnvSetupTool(action='Diagnose Only (仅诊断当前环境)')
msgs = res.getMessages()
assert '诊断通过' in msgs, msgs
assert moved_dir in msgs, f'Did not resolve relocated _invest_env! msgs={{msgs}}'
assert 'EPSG:4326: OK' in msgs, msgs

# Run Carbon & RouteDEM from relocated Chinese+space path
sr = arcpy.SpatialReference(32610)
lulc_arr = np.ones((8, 8), dtype=np.int32)
lulc_tif = os.path.join(moved_dir, 'lulc.tif')
ras = arcpy.NumPyArrayToRaster(lulc_arr, arcpy.Point(500000, 4499760), 30, 30, -9999)
arcpy.management.DefineProjection(ras, sr)
ras.save(lulc_tif)

pools = os.path.join(moved_dir, 'pools.csv')
with open(pools, 'w', encoding='utf-8', newline='') as f:
    w = csv.writer(f)
    w.writerow(['lucode', 'C_above', 'C_below', 'C_soil', 'C_dead'])
    w.writerow([1, 10, 5, 15, 2])

ws_c = os.path.join(moved_dir, '工作空间 Carbon')
arcpy.invest.Carbon(
    workspace_dir=ws_c,
    lulc_bas_path=lulc_tif,
    carbon_pools_path=pools,
    calc_sequestration=False,
    do_valuation=False,
    opt_add_outputs_to_map=False,
)
arr = arcpy.RasterToNumPyArray(arcpy.Raster(os.path.join(ws_c, 'c_storage_bas.tif')))
assert np.isclose(arr[0, 0], 32.0), f'Unexpected Carbon output: {{arr[0, 0]}}'

y_i, x_i = np.mgrid[0:16, 0:16]
dem_arr = (500.0 - x_i * 4.0 - y_i * 2.0).astype(np.float32)
dem_tif = os.path.join(moved_dir, 'dem.tif')
dras = arcpy.NumPyArrayToRaster(dem_arr, arcpy.Point(500000, 4499520), 30, 30, -9999)
arcpy.management.DefineProjection(dras, sr)
dras.save(dem_tif)

ws_d = os.path.join(moved_dir, '工作空间 RouteDEM')
arcpy.invest.RouteDem(
    workspace_dir=ws_d,
    dem_path=dem_tif,
    algorithm='D8',
    calculate_flow_direction=True,
    calculate_flow_accumulation=True,
    calculate_slope=True,
    opt_add_outputs_to_map=False,
)
assert os.path.isfile(os.path.join(ws_d, 'filled.tif'))
assert os.path.isfile(os.path.join(ws_d, 'slope.tif'))
print('RELOCATION_CHILD_OK')
"""
        proc = subprocess.run(
            [sys.executable, "-c", child_code],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            universal_newlines=True,
            encoding="utf-8",
            errors="replace",
        )
        print(proc.stdout)
        assert proc.returncode == 0 and "RELOCATION_CHILD_OK" in proc.stdout, "Relocation test failed!"
        print("  PASS: Relocated Chinese+spaces path execution verified.")
    finally:
        # CRITICAL: Remove directory junction BEFORE rmtree so source _invest_env is untouched!
        if os.path.exists(junction_env):
            os.rmdir(junction_env)
        shutil.rmtree(base_tmp, ignore_errors=True)


def test_migration_scripts():
    print("\n[TEST 5] Diagnose & Pack-for-Transfer Scripts...")
    diag_proc = subprocess.run(
        [sys.executable, os.path.join(ROOT_DIR, "scripts", "diagnose_portable.py")],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        universal_newlines=True,
        encoding="utf-8",
        errors="replace",
    )
    print(diag_proc.stdout)
    assert diag_proc.returncode == 0, "diagnose_portable.py failed"

    tmp = tempfile.mkdtemp(prefix="pack_test_")
    try:
        lite_zip = os.path.join(tmp, "lite_test.zip")
        pack_proc = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT_DIR, "scripts", "pack_for_transfer.py"),
                "--mode",
                "lite",
                "--output",
                lite_zip,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            universal_newlines=True,
            encoding="utf-8",
        )
        print(pack_proc.stdout)
        assert pack_proc.returncode == 0 and os.path.isfile(lite_zip)
        size_mb = os.path.getsize(lite_zip) / (1024.0 * 1024.0)
        assert size_mb < 2.0, f"Lite zip unexpectedly large: {size_mb:.2f} MB"
        with zipfile.ZipFile(lite_zip) as zf:
            names = [n.replace("\\", "/") for n in zf.namelist()]
            assert any(n.endswith("/InVEST_Pro.pyt") for n in names)
            assert any(n.endswith("/invest_config.json") for n in names)
            assert any(n.endswith("/invest_toolkit/models_manifest.json") for n in names)
            assert any(n.endswith("/一键初始化环境.bat") for n in names)
            assert not any("/_invest_env/" in n for n in names)
        print(f"  PASS: Lite transfer ZIP verified ({size_mb:.2f} MB).")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    test_static_cross_version_and_portability()
    pyt_mod = test_toolbox_import_and_ui_integrity()
    test_inplace_models_and_gdb_vector_bridge(pyt_mod)
    test_relocation_chinese_and_spaces_path()
    test_migration_scripts()
    print("\nALL PORTABILITY & E2E TESTS PASSED SUCCESSFULLY!")


if __name__ == "__main__":
    main()
