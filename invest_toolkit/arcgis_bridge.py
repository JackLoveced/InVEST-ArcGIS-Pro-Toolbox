# -*- coding: utf-8 -*-
"""Universal ArcGIS Pro (2.x & 3.x) data bridge: layer resolution, staging, and map loading."""
import csv
import os
import re


def _log(messages, msg, level="info"):
    if messages is None:
        return
    if level == "warning":
        messages.addWarningMessage(msg)
    elif level == "error":
        messages.addErrorMessage(msg)
    else:
        messages.addMessage(msg)


def _needs_staging(catalog_path, desc=None):
    lower = (catalog_path or "").lower()
    if any(tok in lower for tok in (".gdb\\", ".gdb/", ".sde\\", ".sde/", ".mdb\\", ".mdb/")):
        return True
    if lower.startswith("in_memory") or lower.startswith("memory"):
        return True
    if desc is not None:
        try:
            if getattr(desc, "FIDSet", ""):
                return True
        except Exception:
            pass
        try:
            if getattr(desc, "whereClause", ""):
                return True
        except Exception:
            pass
    return False


def _sanitize_name(name):
    cleaned = re.sub(r"[^a-zA-Z0-9_]", "_", name or "layer")
    if not cleaned[0].isalpha():
        cleaned = "l_" + cleaned
    return cleaned[:48]


def _export_table_to_csv(src, out_csv):
    import arcpy

    fields = [
        f.name
        for f in arcpy.ListFields(src)
        if f.type not in ("Geometry", "Blob", "Raster")
    ]
    os.makedirs(os.path.dirname(os.path.abspath(out_csv)), exist_ok=True)
    with open(out_csv, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(fields)
        with arcpy.da.SearchCursor(src, fields) as cur:
            for row in cur:
                writer.writerow(list(row))
    return out_csv


def _export_vector_universal(param_value, staging_dir, safe_id, messages=None):
    """Export vector to GeoPackage (Pro 2.x+ CopyFeatures) with Shapefile fallback."""
    import arcpy

    out_gpkg = os.path.join(staging_dir, "{0}.gpkg".format(safe_id))
    if os.path.exists(out_gpkg):
        try:
            os.remove(out_gpkg)
        except Exception:
            pass
    try:
        arcpy.management.CreateSQLiteDatabase(out_gpkg, "GEOPACKAGE")
        arcpy.management.CopyFeatures(param_value, os.path.join(out_gpkg, safe_id))
        _log(messages, "[ArcGIS Bridge] 导出矢量参数 {0} -> {1}".format(safe_id, out_gpkg))
        return os.path.normpath(out_gpkg)
    except Exception as gpkg_err:
        out_shp = os.path.join(staging_dir, "{0}.shp".format(safe_id))
        if os.path.exists(out_shp):
            try:
                arcpy.management.Delete(out_shp)
            except Exception:
                pass
        _log(
            messages,
            "[ArcGIS Bridge] GeoPackage 导出回退至 Shapefile ({0}): {1}".format(out_shp, gpkg_err),
            "warning",
        )
        arcpy.conversion.FeatureClassToFeatureClass(param_value, staging_dir, "{0}.shp".format(safe_id))
        return os.path.normpath(out_shp)


def stage_input_path(param_value, input_type, param_id, staging_dir, messages=None):
    """Resolve an ArcGIS layer/path and stage GDB/memory/filtered inputs to standard files."""
    if param_value is None:
        return ""
    raw_text = str(param_value).strip()
    if not raw_text:
        return ""

    try:
        import arcpy
    except Exception:
        return os.path.normpath(raw_text)

    desc = None
    catalog_path = raw_text
    data_type = ""
    try:
        desc = arcpy.Describe(param_value)
        catalog_path = getattr(desc, "catalogPath", None) or raw_text
        data_type = (getattr(desc, "dataType", "") or "").lower()
    except Exception:
        if os.path.exists(raw_text):
            return os.path.normpath(raw_text)
        return raw_text

    needs_stage = _needs_staging(catalog_path, desc)
    is_csv_type = input_type == "csv"
    if is_csv_type and not needs_stage and catalog_path.lower().endswith(".csv") and os.path.isfile(catalog_path):
        return os.path.normpath(catalog_path)

    if not needs_stage and os.path.exists(catalog_path):
        return os.path.normpath(catalog_path)

    os.makedirs(staging_dir, exist_ok=True)
    safe_id = _sanitize_name(param_id)

    is_raster = (
        input_type == "raster"
        or "raster" in data_type
        or (input_type == "raster_or_vector" and "raster" in data_type)
    )
    is_vector = (
        input_type == "vector"
        or "feature" in data_type
        or "shape" in data_type
        or (input_type == "raster_or_vector" and not is_raster)
    )

    if is_csv_type or "table" in data_type:
        out_csv = os.path.join(staging_dir, "{0}.csv".format(safe_id))
        _log(messages, "[ArcGIS Bridge] 导出表参数 {0} -> {1}".format(param_id, out_csv))
        return _export_table_to_csv(param_value, out_csv)

    if is_raster:
        out_tif = os.path.join(staging_dir, "{0}.tif".format(safe_id))
        if os.path.exists(out_tif):
            try:
                arcpy.management.Delete(out_tif)
            except Exception:
                os.remove(out_tif)
        _log(messages, "[ArcGIS Bridge] 导出栅格参数 {0} -> {1}".format(param_id, out_tif))
        arcpy.management.CopyRaster(param_value, out_tif, format="TIFF")
        return os.path.normpath(out_tif)

    if is_vector:
        return _export_vector_universal(param_value, staging_dir, safe_id, messages=messages)

    return os.path.normpath(catalog_path)


def _iter_registry_paths(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            for item in _iter_registry_paths(v):
                yield item
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            for item in _iter_registry_paths(v):
                yield item


def add_outputs_to_active_map(file_registry, model_spec_dict=None, messages=None):
    """Add primary spatial outputs (.tif/.gpkg/.shp) from file_registry to current ArcGIS Pro map."""
    if not file_registry:
        return []
    try:
        import arcpy
        aprx = arcpy.mp.ArcGISProject("CURRENT")
        active_map = aprx.activeMap
    except Exception:
        return []

    if active_map is None:
        return []

    added = []
    seen = set()
    for path in _iter_registry_paths(file_registry):
        if not isinstance(path, str) or not path:
            continue
        norm = os.path.normpath(path)
        if norm in seen or not os.path.exists(norm):
            continue
        seen.add(norm)
        low = norm.lower()
        if "intermediate" in low or "taskgraph_cache" in low or "_arcgis_inputs" in low:
            continue
        if not (low.endswith(".tif") or low.endswith(".tiff") or low.endswith(".shp") or low.endswith(".gpkg")):
            continue
        try:
            if low.endswith(".gpkg"):
                gpkg_added = False
                for dirpath, _dirnames, filenames in arcpy.da.Walk(norm, datatype="FeatureClass"):
                    for fc in filenames:
                        fc_path = os.path.join(dirpath, fc)
                        active_map.addDataFromPath(fc_path)
                        added.append(fc_path)
                        gpkg_added = True
                if not gpkg_added:
                    active_map.addDataFromPath(norm)
                    added.append(norm)
            else:
                active_map.addDataFromPath(norm)
                added.append(norm)
        except Exception as exc:
            _log(
                messages,
                "[ArcGIS Bridge] 自动加载图层跳过 ({0}): {1}".format(os.path.basename(norm), exc),
                "warning",
            )

    if added:
        _log(messages, "[ArcGIS Bridge] 已自动将 {0} 个空间结果加载到当前地图。".format(len(added)))
    return added
