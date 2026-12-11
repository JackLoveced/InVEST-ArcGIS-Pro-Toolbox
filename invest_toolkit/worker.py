# -*- coding: utf-8 -*-
"""Isolated worker executed inside _invest_env to run natcap.invest operations."""
import argparse
import csv
import importlib
import json
import logging
import os
import subprocess
import sys
import traceback

EVENT_PREFIX = "@@INVEST_EVENT@@"


def emit(event_type, **data):
    payload = {"type": event_type}
    payload.update(data)
    sys.stdout.write(EVENT_PREFIX + json.dumps(payload, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


class EventLogHandler(logging.Handler):
    """Forward natcap.invest/pygeoprocessing/taskgraph logs as structured events."""

    def emit(self, record):
        try:
            msg = self.format(record)
            emit("log", level=record.levelname, logger=record.name, message=msg)
        except Exception:
            pass


def install_log_handler():
    root = logging.getLogger()
    handler = EventLogHandler()
    handler.setFormatter(logging.Formatter("%(name)s [%(levelname)s] %(message)s"))
    for h in list(root.handlers):
        root.removeHandler(h)
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    return handler


def _get_short_path_name(long_path):
    if os.name != "nt" or not long_path:
        return long_path
    try:
        import ctypes
        buf_size = ctypes.windll.kernel32.GetShortPathNameW(long_path, None, 0)
        if buf_size:
            buf = ctypes.create_unicode_buffer(buf_size)
            if ctypes.windll.kernel32.GetShortPathNameW(long_path, buf, buf_size):
                return buf.value
    except Exception:
        pass
    return long_path


def _configure_gdal_proj_paths():
    """Ensure GDAL_DATA and PROJ search paths match the relocated _invest_env (even on non-ASCII paths)."""
    env_dir = os.environ.get("_INVEST_ENV_DIR") or sys.prefix
    short_env_dir = os.environ.get("_INVEST_ENV_SHORT_DIR") or _get_short_path_name(env_dir)

    gdal_dir = os.path.join(env_dir, "Library", "share", "gdal")
    proj_dir = os.path.join(env_dir, "Library", "share", "proj")
    short_gdal_dir = os.path.join(short_env_dir, "Library", "share", "gdal")
    short_proj_dir = os.path.join(short_env_dir, "Library", "share", "proj")

    if os.path.isdir(gdal_dir):
        os.environ.setdefault("GDAL_DATA", gdal_dir)
    if os.path.isdir(proj_dir):
        os.environ.setdefault("PROJ_DATA", proj_dir)
        os.environ.setdefault("PROJ_LIB", proj_dir)

    try:
        from osgeo import gdal, osr

        if os.path.isdir(gdal_dir):
            gdal.SetConfigOption("GDAL_DATA", gdal_dir)
        if os.path.isdir(proj_dir) and hasattr(osr, "SetPROJSearchPaths"):
            osr.SetPROJSearchPaths([proj_dir])

        srs = osr.SpatialReference()
        if srs.ImportFromEPSG(4326) != 0 and os.path.isdir(short_proj_dir):
            # Fallback to Windows 8.3 short path for non-ASCII paths
            os.environ["PROJ_DATA"] = short_proj_dir
            os.environ["PROJ_LIB"] = short_proj_dir
            if hasattr(osr, "SetPROJSearchPaths"):
                osr.SetPROJSearchPaths([short_proj_dir])
            if os.path.isdir(short_gdal_dir):
                os.environ["GDAL_DATA"] = short_gdal_dir
                gdal.SetConfigOption("GDAL_DATA", short_gdal_dir)
    except Exception:
        pass


def _load_payload(payload_arg):
    if not payload_arg:
        return {}
    if os.path.isfile(payload_arg):
        with open(payload_arg, "r", encoding="utf-8") as f:
            return json.load(f)
    return json.loads(payload_arg)


def _load_model_module(model_id, locale_code=None):
    import natcap.invest
    from natcap.invest import models

    if locale_code:
        try:
            natcap.invest.set_locale(locale_code)
        except Exception:
            pass
    importlib.reload(importlib.import_module("natcap.invest.validation_messages"))
    pyname = models.model_id_to_pyname[model_id]
    mod = importlib.reload(importlib.import_module(pyname))
    return mod


def _serialize_input_spec(inp, spec_mod):
    data = {
        "id": inp.id,
        "name": inp.name or inp.id,
        "about": inp.about or "",
        "type": inp.type,
        "required": inp.required,
        "allowed": inp.allowed,
        "hidden": bool(inp.hidden),
    }
    if hasattr(inp, "units") and inp.units is not None:
        try:
            data["units"] = spec_mod.format_unit(inp.units)
        except Exception:
            data["units"] = str(inp.units)
    else:
        data["units"] = ""

    if hasattr(inp, "expression") and inp.expression:
        data["expression"] = inp.expression
    if hasattr(inp, "regexp") and inp.regexp:
        data["regexp"] = inp.regexp
    if hasattr(inp, "geometry_types") and inp.geometry_types:
        data["geometry_types"] = sorted(list(inp.geometry_types))
    if hasattr(inp, "projected") and inp.projected is not None:
        data["projected"] = inp.projected
    if hasattr(inp, "permissions"):
        data["permissions"] = inp.permissions

    if isinstance(inp, spec_mod.OptionStringInput):
        data["include_placeholder"] = bool(inp.include_placeholder)
        data["has_dropdown_function"] = bool(inp.dropdown_function)
        data["options"] = [
            {
                "key": opt.key,
                "display_name": opt.display_name or opt.key,
                "about": opt.about or "",
            }
            for opt in (inp.options or [])
        ]

    if isinstance(inp, spec_mod.CSVInput):
        data["orientation"] = inp.orientation
        data["index_col"] = inp.index_col
        data["na_allowed"] = list(inp.na_allowed or [])
        data["columns"] = [
            _serialize_input_spec(col, spec_mod) for col in (inp.columns or [])
        ]

    if hasattr(inp, "fields") and inp.fields:
        data["fields"] = [_serialize_input_spec(fld, spec_mod) for fld in inp.fields]

    return data


def _serialize_output_spec(out, spec_mod):
    data = {
        "id": out.id,
        "about": out.about or "",
        "created_if": out.created_if,
        "type": type(out).__name__,
    }
    if hasattr(out, "path"):
        data["path"] = out.path
    if hasattr(out, "units") and out.units is not None:
        try:
            data["units"] = spec_mod.format_unit(out.units)
        except Exception:
            data["units"] = str(out.units)
    return data


def _serialize_field_order(model_spec, spec_mod):
    groups = []
    for grp in model_spec.input_field_order:
        if isinstance(grp, spec_mod.InputGroup):
            items = []
            for item in grp.input_ids:
                if isinstance(item, spec_mod.InputSubGroup):
                    items.append(
                        {
                            "kind": "subgroup",
                            "label": item.subgroup_label,
                            "input_ids": list(item.input_ids),
                        }
                    )
                else:
                    items.append({"kind": "input", "id": item})
            groups.append({"group_label": grp.group_label or "", "items": items})
        else:
            groups.append(
                {
                    "group_label": "",
                    "items": [{"kind": "input", "id": x} for x in grp],
                }
            )
    return groups


def action_diagnostics(_payload):
    from osgeo import gdal, osr
    import natcap.invest
    from natcap.invest import models

    check_modules = [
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
        "geometamaker",
    ]
    module_status = {}
    for mod_name in check_modules:
        try:
            importlib.import_module(mod_name)
            module_status[mod_name] = "OK"
        except Exception as exc:
            module_status[mod_name] = "ERROR: {0}".format(exc)

    srs = osr.SpatialReference()
    epsg_rc = srs.ImportFromEPSG(4326)
    return {
        "python_executable": sys.executable,
        "python_version": sys.version,
        "invest_version": getattr(natcap.invest, "__version__", "unknown"),
        "locales": list(getattr(natcap.invest, "LOCALES", [])),
        "gdal_version": gdal.__version__,
        "epsg4326_status": "OK" if epsg_rc == 0 else "RC={0}".format(epsg_rc),
        "proj_search_paths": list(osr.GetPROJSearchPaths()) if hasattr(osr, "GetPROJSearchPaths") else [],
        "model_count": len(models.model_id_to_spec),
        "models": sorted(models.model_id_to_spec.keys()),
        "modules": module_status,
    }


def _collect_locale_specs_subprocess(locale_code):
    """Collect specs in a fresh Python subprocess with locale set BEFORE importing spec/models."""
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = (
        "import importlib, json, sys\n"
        "import natcap.invest\n"
        "natcap.invest.set_locale({loc!r})\n"
        "from natcap.invest import models, spec as spec_mod\n"
        "sys.path.insert(0, {root!r})\n"
        "from invest_toolkit import worker\n"
        "collected = {{}}\n"
        "for model_id, pyname in sorted(models.model_id_to_pyname.items()):\n"
        "    mod = importlib.import_module(pyname)\n"
        "    mspec = mod.MODEL_SPEC\n"
        "    collected[model_id] = {{\n"
        "        'model_id': mspec.model_id,\n"
        "        'model_title': mspec.model_title,\n"
        "        'about': mspec.about or '',\n"
        "        'userguide': mspec.userguide or '',\n"
        "        'pyname': pyname,\n"
        "        'aliases': sorted(list(mspec.aliases or [])),\n"
        "        'reporter': mspec.reporter or '',\n"
        "        'validate_spatial_overlap': mspec.validate_spatial_overlap,\n"
        "        'different_projections_ok': bool(mspec.different_projections_ok),\n"
        "        'input_field_order': worker._serialize_field_order(mspec, spec_mod),\n"
        "        'inputs': [worker._serialize_input_spec(i, spec_mod) for i in mspec.inputs],\n"
        "        'outputs': [worker._serialize_output_spec(o, spec_mod) for o in mspec.outputs],\n"
        "    }}\n"
        "print(json.dumps(collected, ensure_ascii=False))\n"
    ).format(loc=locale_code, root=root_dir)
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [sys.executable, "-c", code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        encoding="utf-8",
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            "Subprocess locale spec collection failed for {0}: {1}".format(locale_code, proc.stderr)
        )
    return json.loads(proc.stdout)


def action_export_manifest(payload):
    import natcap.invest

    out_path = payload.get("output_path")
    if not out_path:
        out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models_manifest.json")

    en_specs = _collect_locale_specs_subprocess("en")
    zh_available = "zh" in getattr(natcap.invest, "LOCALES", [])
    zh_specs = _collect_locale_specs_subprocess("zh") if zh_available else en_specs

    merged_models = {}
    for model_id, en_m in en_specs.items():
        zh_m = zh_specs.get(model_id, en_m)
        zh_inputs = {inp["id"]: inp for inp in zh_m["inputs"]}
        zh_outputs = {out["id"]: out for out in zh_m["outputs"]}
        zh_groups = zh_m["input_field_order"]

        merged_groups = []
        for idx, grp in enumerate(en_m["input_field_order"]):
            zh_grp = zh_groups[idx] if idx < len(zh_groups) else grp
            merged_items = []
            for j, item in enumerate(grp["items"]):
                if item["kind"] == "subgroup":
                    zh_item = zh_grp["items"][j] if j < len(zh_grp["items"]) else item
                    merged_items.append(
                        {
                            "kind": "subgroup",
                            "label": item["label"],
                            "label_zh": zh_item.get("label", item["label"]),
                            "input_ids": item["input_ids"],
                        }
                    )
                else:
                    merged_items.append(item)
            merged_groups.append(
                {
                    "group_label": grp["group_label"],
                    "group_label_zh": zh_grp.get("group_label", grp["group_label"]),
                    "items": merged_items,
                }
            )

        merged_inputs = []
        for inp in en_m["inputs"]:
            zh_inp = zh_inputs.get(inp["id"], inp)
            m_inp = dict(inp)
            m_inp["name_zh"] = zh_inp.get("name", inp["name"])
            m_inp["about_zh"] = zh_inp.get("about", inp["about"])
            if "options" in inp:
                zh_opts = {o["key"]: o for o in zh_inp.get("options", [])}
                m_opts = []
                for opt in inp["options"]:
                    zh_o = zh_opts.get(opt["key"], opt)
                    m_opts.append(
                        {
                            "key": opt["key"],
                            "display_name": opt["display_name"],
                            "display_name_zh": zh_o.get("display_name", opt["display_name"]),
                            "about": opt["about"],
                            "about_zh": zh_o.get("about", opt["about"]),
                        }
                    )
                m_inp["options"] = m_opts
            if "columns" in inp:
                zh_cols = {c["id"]: c for c in zh_inp.get("columns", [])}
                m_cols = []
                for col in inp["columns"]:
                    zh_c = zh_cols.get(col["id"], col)
                    mc = dict(col)
                    mc["name_zh"] = zh_c.get("name", col["name"])
                    mc["about_zh"] = zh_c.get("about", col["about"])
                    m_cols.append(mc)
                m_inp["columns"] = m_cols
            if "fields" in inp:
                zh_flds = {f["id"]: f for f in zh_inp.get("fields", [])}
                m_flds = []
                for fld in inp["fields"]:
                    zh_f = zh_flds.get(fld["id"], fld)
                    mf = dict(fld)
                    mf["name_zh"] = zh_f.get("name", fld["name"])
                    mf["about_zh"] = zh_f.get("about", fld["about"])
                    m_flds.append(mf)
                m_inp["fields"] = m_flds
            merged_inputs.append(m_inp)

        merged_outputs = []
        for out in en_m["outputs"]:
            zh_out = zh_outputs.get(out["id"], out)
            mo = dict(out)
            mo["about_zh"] = zh_out.get("about", out["about"])
            merged_outputs.append(mo)

        merged_models[model_id] = {
            "model_id": model_id,
            "model_title": en_m["model_title"],
            "model_title_zh": zh_m["model_title"],
            "about": en_m["about"],
            "about_zh": zh_m["about"],
            "userguide": en_m["userguide"],
            "pyname": en_m["pyname"],
            "aliases": en_m["aliases"],
            "reporter": en_m["reporter"],
            "validate_spatial_overlap": en_m["validate_spatial_overlap"],
            "different_projections_ok": en_m["different_projections_ok"],
            "input_field_order": merged_groups,
            "inputs": merged_inputs,
            "outputs": merged_outputs,
        }

    manifest = {
        "invest_version": getattr(natcap.invest, "__version__", "unknown"),
        "locales": list(getattr(natcap.invest, "LOCALES", [])),
        "model_count": len(merged_models),
        "models": merged_models,
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return {"output_path": out_path, "model_count": len(merged_models)}


def action_validate(payload):
    model_id = payload["model_id"]
    args = payload.get("args", {})
    locale = payload.get("locale", "en")
    mod = _load_model_module(model_id, locale_code=locale)
    warnings_list = mod.validate(args)
    formatted = [[list(keys), str(msg)] for keys, msg in warnings_list]
    return {"model_id": model_id, "warnings": formatted, "is_valid": len(formatted) == 0}


def action_dynamic_dropdowns(payload):
    from natcap.invest import spec as spec_mod

    model_id = payload["model_id"]
    args = payload.get("args", {})
    mod = _load_model_module(model_id)
    results = {}
    for arg_spec in mod.MODEL_SPEC.inputs:
        if isinstance(arg_spec, spec_mod.OptionStringInput) and arg_spec.dropdown_function:
            try:
                opts = arg_spec.dropdown_function(args)
                results[arg_spec.id] = [
                    {
                        "key": o.key,
                        "display_name": o.display_name or o.key,
                        "about": o.about or "",
                    }
                    for o in (opts or [])
                ]
            except Exception as exc:
                results[arg_spec.id] = []
                emit(
                    "log",
                    level="WARNING",
                    logger="worker",
                    message="Dynamic dropdown {0}: {1}".format(arg_spec.id, exc),
                )
    return results


def _find_recent_files(workspace_dir, ext):
    if not workspace_dir or not os.path.isdir(workspace_dir):
        return []
    matches = []
    for name in os.listdir(workspace_dir):
        if name.lower().endswith(ext):
            full = os.path.join(workspace_dir, name)
            matches.append((os.path.getmtime(full), full))
    matches.sort(reverse=True)
    return [m[1] for m in matches]


def action_run_model(payload):
    from natcap.invest import cli, datastack
    from pygeoprocessing.utils import GDALUseExceptions

    model_id = payload["model_id"]
    args = dict(payload.get("args", {}))
    locale = payload.get("locale", "en")
    skip_validate = bool(payload.get("skip_validate", False))
    generate_report = bool(payload.get("generate_report", True))
    generate_metadata = bool(payload.get("generate_metadata", True))
    save_paramset_path = payload.get("save_paramset_path") or ""
    export_python_path = payload.get("export_python_path") or ""

    mod = _load_model_module(model_id, locale_code=locale)
    spec_ids = {i.id for i in mod.MODEL_SPEC.inputs}
    if "n_workers" in spec_ids and args.get("n_workers") in (None, ""):
        args["n_workers"] = -1

    if save_paramset_path:
        os.makedirs(os.path.dirname(os.path.abspath(save_paramset_path)), exist_ok=True)
        datastack.build_parameter_set(args, model_id, save_paramset_path, relative=False)
        emit("log", level="INFO", logger="worker", message="Saved parameter set: {0}".format(save_paramset_path))

    if export_python_path:
        os.makedirs(os.path.dirname(os.path.abspath(export_python_path)), exist_ok=True)
        cli.export_to_python(export_python_path, model_id, args)
        emit("log", level="INFO", logger="worker", message="Exported Python script: {0}".format(export_python_path))

    if not skip_validate:
        warnings_list = mod.validate(args)
        if warnings_list:
            formatted = [[list(keys), str(msg)] for keys, msg in warnings_list]
            return {
                "model_id": model_id,
                "validation_failed": True,
                "warnings": formatted,
            }

    workspace_dir = args.get("workspace_dir", "")
    if workspace_dir:
        os.makedirs(workspace_dir, exist_ok=True)

    has_reporter = bool(getattr(mod.MODEL_SPEC, "reporter", ""))
    with GDALUseExceptions():
        file_registry = mod.MODEL_SPEC.execute(
            args,
            create_logfile=True,
            generate_metadata=generate_metadata,
            save_file_registry=True,
            check_outputs=False,
            generate_report=(has_reporter and generate_report),
        )

    log_files = _find_recent_files(workspace_dir, ".txt")
    html_reports = _find_recent_files(workspace_dir, ".html")
    registry_files = _find_recent_files(workspace_dir, "file_registry.json")

    return {
        "model_id": model_id,
        "validation_failed": False,
        "file_registry": file_registry or {},
        "logfile": log_files[0] if log_files else "",
        "report_html": html_reports[0] if html_reports else "",
        "file_registry_json": registry_files[0] if registry_files else "",
    }


def action_read_datastack(payload):
    from natcap.invest import datastack

    filepath = payload["filepath"]
    extract_path = payload.get("extract_path")
    stack_type, stack_info = datastack.get_datastack_info(filepath, extract_path)
    return {
        "type": stack_type,
        "model_id": stack_info.model_id,
        "args": stack_info.args,
    }


def action_build_archive(payload):
    from natcap.invest import datastack

    paramset_path = payload.get("paramset_path")
    archive_path = payload["archive_path"]
    if paramset_path:
        info = datastack.extract_parameter_set(paramset_path)
        model_id = info.model_id
        args = info.args
    else:
        model_id = payload["model_id"]
        args = payload["args"]
    os.makedirs(os.path.dirname(os.path.abspath(archive_path)), exist_ok=True)
    datastack.build_datastack_archive(args, model_id, archive_path)
    return {"archive_path": archive_path, "model_id": model_id}


def action_export_python(payload):
    from natcap.invest import cli, datastack

    paramset_path = payload.get("paramset_path")
    output_py = payload["output_py"]
    if paramset_path:
        info = datastack.extract_parameter_set(paramset_path)
        model_id = info.model_id
        args = info.args
    else:
        model_id = payload["model_id"]
        args = payload.get("args", {})
    os.makedirs(os.path.dirname(os.path.abspath(output_py)), exist_ok=True)
    cli.export_to_python(output_py, model_id, args)
    return {"output_py": output_py, "model_id": model_id}


def action_get_geometamaker_profile(_payload):
    import geometamaker

    cfg = geometamaker.Config()
    return cfg.profile.model_dump()


def action_set_geometamaker_profile(payload):
    import geometamaker

    cfg = geometamaker.Config()
    profile_data = cfg.profile.model_dump()
    if "contact" in payload and isinstance(payload["contact"], dict):
        contact = dict(profile_data.get("contact") or {})
        contact.update({k: v for k, v in payload["contact"].items() if v is not None})
        profile_data["contact"] = contact
    if "license" in payload and isinstance(payload["license"], dict):
        lic = dict(profile_data.get("license") or {})
        lic.update({k: v for k, v in payload["license"].items() if v is not None})
        profile_data["license"] = lic
    profile = geometamaker.Profile(**profile_data)
    cfg.save(profile)
    return cfg.profile.model_dump()


def action_generate_csv_templates(payload):
    from natcap.invest import spec as spec_mod

    model_id = payload["model_id"]
    out_dir = payload["output_dir"]
    os.makedirs(out_dir, exist_ok=True)
    mod = _load_model_module(model_id)
    created = []
    for inp in mod.MODEL_SPEC.inputs:
        if isinstance(inp, spec_mod.CSVInput) and inp.columns:
            headers = [col.id for col in inp.columns]
            csv_path = os.path.join(out_dir, "{0}_{1}_template.csv".format(model_id, inp.id))
            with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(headers)
            created.append({"input_id": inp.id, "path": csv_path, "headers": headers})
    return {"model_id": model_id, "templates": created}


ACTIONS = {
    "diagnostics": action_diagnostics,
    "export_manifest": action_export_manifest,
    "validate": action_validate,
    "dynamic_dropdowns": action_dynamic_dropdowns,
    "run_model": action_run_model,
    "read_datastack": action_read_datastack,
    "build_archive": action_build_archive,
    "export_python": action_export_python,
    "get_geometamaker_profile": action_get_geometamaker_profile,
    "set_geometamaker_profile": action_set_geometamaker_profile,
    "generate_csv_templates": action_generate_csv_templates,
}


def main():
    parser = argparse.ArgumentParser(description="InVEST Pro isolated worker")
    parser.add_argument("--action", required=True, choices=sorted(ACTIONS.keys()))
    parser.add_argument("--payload", default="{}")
    args = parser.parse_args()

    install_log_handler()
    _configure_gdal_proj_paths()
    try:
        payload = _load_payload(args.payload)
        result = ACTIONS[args.action](payload)
        emit("result", data=result)
    except Exception as exc:
        emit(
            "error",
            error=str(exc),
            traceback=traceback.format_exc(),
        )
        raise SystemExit(1)


if __name__ == "__main__":
    main()
