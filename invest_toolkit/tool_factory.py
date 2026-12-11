# -*- coding: utf-8 -*-
"""Dynamic ArcGIS Pro (2.x & 3.x) tool class generator driven by models_manifest.json."""
import json
import os

from . import arcgis_bridge
from . import config
from . import expr_eval
from . import manifest
from . import runner

CAT_PARAMSET = "00. 导入参数集 (可选) / Load Parameter Set"
CAT_OPTIONS = "高级运行与输出选项 (Execution & Output Options)"

_GEOM_MAP = {
    "POINT": "Point",
    "MULTIPOINT": "Multipoint",
    "LINESTRING": "Polyline",
    "MULTILINESTRING": "Polyline",
    "POLYGON": "Polygon",
    "MULTIPOLYGON": "Polygon",
}


def _new_param(
    displayName,
    name,
    datatype,
    parameterType="Optional",
    direction="Input",
    category=None,
    multiValue=False,
):
    import arcpy

    p = arcpy.Parameter(
        displayName=displayName,
        name=name,
        datatype=datatype,
        parameterType=parameterType,
        direction=direction,
        multiValue=multiValue,
    )
    if category:
        p.category = category
    return p


def _map_vector_filter(geometry_types):
    if not geometry_types:
        return None
    mapped = set()
    for g in geometry_types:
        m = _GEOM_MAP.get(str(g).upper())
        if m:
            mapped.add(m)
    if not mapped or mapped >= {"Point", "Polyline", "Polygon"}:
        return None
    ordered = [x for x in ("Point", "Multipoint", "Polyline", "Polygon") if x in mapped]
    return ordered or None


def _build_display_name(inp, lang):
    base = manifest.format_bilingual(inp.get("name", inp["id"]), inp.get("name_zh", ""), lang)
    units = (inp.get("units") or "").strip()
    if units and units not in ("unitless", "number of pixels"):
        return "{0} [{1}]".format(base, units)
    return base


def _iter_ordered_input_specs(model_spec):
    """Yield (input_spec_dict, category_label_or_None) in MODEL_SPEC.input_field_order."""
    lang = config.load_config().get("language", "bilingual")
    by_id = {inp["id"]: inp for inp in model_spec.get("inputs", [])}
    yielded = set()

    for idx, grp in enumerate(model_spec.get("input_field_order", [])):
        grp_en = grp.get("group_label", "")
        grp_zh = grp.get("group_label_zh", "")
        grp_label = manifest.format_bilingual(grp_en, grp_zh, lang) if (grp_en or grp_zh) else None
        if idx == 0 and not grp_label:
            grp_label = None

        for item in grp.get("items", []):
            if item.get("kind") == "subgroup":
                sub_en = item.get("label", "")
                sub_zh = item.get("label_zh", "")
                sub_label = manifest.format_bilingual(sub_en, sub_zh, lang) if (sub_en or sub_zh) else None
                eff_cat = grp_label or sub_label
                for iid in item.get("input_ids", []):
                    if iid in by_id and not by_id[iid].get("hidden", False):
                        yielded.add(iid)
                        yield by_id[iid], eff_cat
            else:
                iid = item.get("id")
                if iid in by_id and not by_id[iid].get("hidden", False):
                    yielded.add(iid)
                    yield by_id[iid], grp_label

    for inp in model_spec.get("inputs", []):
        if inp["id"] not in yielded and not inp.get("hidden", False):
            yield inp, None


def _make_arcpy_parameter(inp, category):
    lang = config.load_config().get("language", "bilingual")
    iid = inp["id"]
    itype = inp["type"]
    disp = _build_display_name(inp, lang)
    req_flag = inp.get("required", True)
    param_type = "Required" if req_flag is True else "Optional"

    if itype == "workspace":
        return _new_param(disp, iid, "DEFolder", "Required", "Input", category)

    if itype == "raster":
        return _new_param(disp, iid, "GPRasterLayer", param_type, "Input", category)

    if itype == "vector":
        p = _new_param(disp, iid, "GPFeatureLayer", param_type, "Input", category)
        geom_filter = _map_vector_filter(inp.get("geometry_types"))
        if geom_filter:
            try:
                p.filter.list = geom_filter
            except Exception:
                pass
        return p

    if itype == "raster_or_vector":
        return _new_param(
            disp, iid, ["GPRasterLayer", "GPFeatureLayer"], param_type, "Input", category
        )

    if itype == "csv":
        p = _new_param(disp, iid, "DEFile", param_type, "Input", category)
        p.filter.list = ["csv"]
        return p

    if itype == "file":
        return _new_param(disp, iid, "DEFile", param_type, "Input", category)

    if itype == "integer":
        p = _new_param(disp, iid, "GPLong", param_type, "Input", category)
        if iid == "n_workers":
            p.value = int(config.load_config().get("default_n_workers", -1))
        return p

    if itype == "ratio":
        p = _new_param(disp, iid, "GPDouble", param_type, "Input", category)
        p.filter.type = "Range"
        p.filter.list = [0.0, 1.0]
        return p

    if itype == "percent":
        p = _new_param(disp, iid, "GPDouble", param_type, "Input", category)
        p.filter.type = "Range"
        p.filter.list = [0.0, 100.0]
        return p

    if itype == "number":
        return _new_param(disp, iid, "GPDouble", param_type, "Input", category)

    if itype == "boolean":
        p = _new_param(disp, iid, "GPBoolean", "Optional", "Input", category)
        p.value = False
        return p

    if itype == "option_string":
        p = _new_param(disp, iid, "GPString", param_type, "Input", category)
        opts = [o["key"] for o in inp.get("options", []) if o.get("key") is not None]
        if opts:
            p.filter.type = "ValueList"
            p.filter.list = opts
        return p

    return _new_param(disp, iid, "GPString", param_type, "Input", category)


def _coerce_param_value(param, inp_type):
    if inp_type == "boolean":
        return bool(param.value)
    if inp_type == "integer":
        return int(param.value) if param.value is not None else None
    if inp_type in ("number", "ratio", "percent"):
        return float(param.value) if param.value is not None else None
    text = param.valueAsText
    if text is None:
        return None
    return text.strip()


def _read_paramset_fast(filepath):
    """Read .invs.json locally for instant UI fill; fall back to worker for logfile/.tar.gz."""
    if not filepath or not os.path.isfile(filepath):
        return None
    low = filepath.lower()
    if low.endswith(".json"):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "args" in data:
                args = dict(data.get("args") or {})
                base_dir = os.path.dirname(os.path.abspath(filepath))
                for k, v in list(args.items()):
                    if isinstance(v, str) and v and not os.path.isabs(v):
                        cand = os.path.normpath(os.path.join(base_dir, v))
                        if os.path.exists(cand) or k == "workspace_dir":
                            args[k] = cand
                return {
                    "model_id": data.get("model_id", ""),
                    "args": args,
                }
        except Exception:
            return None
    try:
        return runner.run_worker_action(
            "read_datastack",
            {"filepath": filepath},
            messages=None,
            check_cancel=False,
            timeout=15,
        )
    except Exception:
        return None


class BaseInVESTModelTool(object):
    """Base class for all dynamically generated InVEST model tools."""

    MODEL_SPEC = None

    def __init__(self):
        spec = self.MODEL_SPEC or {}
        lang = config.load_config().get("language", "bilingual")
        self.model_id = spec.get("model_id", "")
        self.label = manifest.format_bilingual(
            spec.get("model_title", self.model_id),
            spec.get("model_title_zh", ""),
            lang,
        )
        self.description = manifest.format_bilingual(
            spec.get("about", ""),
            spec.get("about_zh", ""),
            lang,
        )
        self.category = manifest.get_model_category(self.model_id)
        self.canRunInBackground = False
        self._ordered_inputs = list(_iter_ordered_input_specs(spec))
        self._input_map = {inp["id"]: inp for inp, _ in self._ordered_inputs}
        self._last_loaded_paramset = None
        self._last_dropdown_sig = None

    def getParameterInfo(self):
        spec = self.MODEL_SPEC or {}
        params = []

        p_load = _new_param(
            "从参数集/日志自动填充参数 (Load .invs.json / Logfile)",
            "load_paramset_file",
            "DEFile",
            "Optional",
            "Input",
            CAT_PARAMSET,
        )
        p_load.filter.list = ["json", "txt"]
        params.append(p_load)

        for inp, cat in self._ordered_inputs:
            params.append(_make_arcpy_parameter(inp, cat))

        if spec.get("reporter"):
            p_rep = _new_param(
                "生成 HTML 结果报告 (Generate HTML Report)",
                "opt_generate_report",
                "GPBoolean",
                "Optional",
                "Input",
                CAT_OPTIONS,
            )
            p_rep.value = True
            params.append(p_rep)

        p_meta = _new_param(
            "生成 GeoMetaMaker 元数据 (Generate Metadata)",
            "opt_generate_metadata",
            "GPBoolean",
            "Optional",
            "Input",
            CAT_OPTIONS,
        )
        p_meta.value = True
        params.append(p_meta)

        p_save_json = _new_param(
            "保存参数集文件 (Save Parameter Set .invs.json)",
            "opt_save_paramset",
            "DEFile",
            "Optional",
            "Output",
            CAT_OPTIONS,
        )
        p_save_json.filter.list = ["json"]
        params.append(p_save_json)

        p_save_py = _new_param(
            "导出独立 Python 脚本 (Export Python Script .py)",
            "opt_export_python",
            "DEFile",
            "Optional",
            "Output",
            CAT_OPTIONS,
        )
        p_save_py.filter.list = ["py"]
        params.append(p_save_py)

        p_add_map = _new_param(
            "运行后自动加载空间结果到当前地图 (Add Outputs to Map)",
            "opt_add_outputs_to_map",
            "GPBoolean",
            "Optional",
            "Input",
            CAT_OPTIONS,
        )
        p_add_map.value = True
        params.append(p_add_map)

        p_val_only = _new_param(
            "仅验证参数不运行模型 (Validate Parameters Only)",
            "opt_validate_only",
            "GPBoolean",
            "Optional",
            "Input",
            CAT_OPTIONS,
        )
        p_val_only.value = False
        params.append(p_val_only)

        return params

    def isLicensed(self):
        return True

    def _param_dict(self, parameters):
        return {p.name: p for p in parameters}

    def _build_expr_values(self, pmap):
        vals = {}
        for inp in (self.MODEL_SPEC or {}).get("inputs", []):
            if inp.get("hidden"):
                vals[inp["id"]] = False
        for iid, inp in self._input_map.items():
            p = pmap.get(iid)
            if p is None:
                vals[iid] = False
                continue
            itype = inp["type"]
            if itype == "boolean":
                vals[iid] = bool(p.value)
            elif itype == "integer":
                vals[iid] = int(p.value) if p.value is not None else False
            elif itype in ("number", "ratio", "percent"):
                vals[iid] = float(p.value) if p.value is not None else False
            else:
                txt = p.valueAsText
                vals[iid] = txt.strip() if txt and txt.strip() else False
        return vals

    def updateParameters(self, parameters):
        pmap = self._param_dict(parameters)

        p_load = pmap.get("load_paramset_file")
        if p_load is not None and p_load.valueAsText:
            load_path = p_load.valueAsText.strip()
            if load_path != self._last_loaded_paramset and os.path.isfile(load_path):
                info = _read_paramset_fast(load_path)
                if info and isinstance(info.get("args"), dict):
                    self._last_loaded_paramset = load_path
                    loaded_args = info["args"]
                    for iid, inp in self._input_map.items():
                        if iid in loaded_args and iid in pmap:
                            val = loaded_args[iid]
                            if val is None or val == "":
                                continue
                            itype = inp["type"]
                            try:
                                if itype == "boolean":
                                    pmap[iid].value = bool(val)
                                elif itype == "integer":
                                    pmap[iid].value = int(val)
                                elif itype in ("number", "ratio", "percent"):
                                    pmap[iid].value = float(val)
                                else:
                                    pmap[iid].value = str(val)
                            except Exception:
                                pass

        expr_values = self._build_expr_values(pmap)
        for iid, inp in self._input_map.items():
            p = pmap.get(iid)
            if p is None:
                continue
            allowed = inp.get("allowed", True)
            p.enabled = expr_eval.eval_condition(allowed, expr_values, default=True)

        dyn_inputs = [
            inp for inp in self._input_map.values()
            if inp.get("type") == "option_string" and inp.get("has_dropdown_function")
        ]
        if dyn_inputs:
            cur_args = {}
            for iid, inp in self._input_map.items():
                p = pmap.get(iid)
                if p is not None and p.enabled:
                    coerced = _coerce_param_value(p, inp["type"])
                    if coerced not in (None, ""):
                        cur_args[iid] = coerced
            sig = json.dumps(cur_args, sort_keys=True, ensure_ascii=False)
            if sig != self._last_dropdown_sig:
                self._last_dropdown_sig = sig
                dyn_opts = runner.fetch_dynamic_dropdowns(self.model_id, cur_args)
                for inp in dyn_inputs:
                    p = pmap.get(inp["id"])
                    if p is not None and inp["id"] in dyn_opts:
                        keys = [o["key"] for o in dyn_opts[inp["id"]] if o.get("key") is not None]
                        if keys:
                            p.filter.type = "ValueList"
                            p.filter.list = keys

    def updateMessages(self, parameters):
        pmap = self._param_dict(parameters)

        p_ws = pmap.get("workspace_dir")
        if p_ws is not None and p_ws.hasError():
            msg = p_ws.message or ""
            if any(k in msg for k in ("000732", "does not exist", "不存在", "000725", "000258", "already exists", "已存在")):
                p_ws.clearMessage()

        p_load = pmap.get("load_paramset_file")
        if p_load is not None and p_load.valueAsText and os.path.isfile(p_load.valueAsText):
            info = _read_paramset_fast(p_load.valueAsText)
            if info and info.get("model_id") and info["model_id"] != self.model_id:
                p_load.setWarningMessage(
                    "参数集属于模型 '{0}'，当前工具为 '{1}'。".format(info["model_id"], self.model_id)
                )

        expr_values = self._build_expr_values(pmap)
        for iid, inp in self._input_map.items():
            p = pmap.get(iid)
            if p is None or not p.enabled:
                continue

            req = inp.get("required", True)
            if isinstance(req, str) and expr_eval.eval_condition(req, expr_values, default=False):
                has_val = (
                    p.value is not None
                    if inp["type"] in ("boolean", "integer", "number", "ratio", "percent")
                    else bool(p.valueAsText and p.valueAsText.strip())
                )
                if not has_val:
                    p.setErrorMessage("在当前参数条件下，'{0}' 为必填项 ({1})。".format(p.displayName, req))

            num_expr = inp.get("expression")
            if num_expr and inp["type"] in ("integer", "number", "ratio", "percent") and p.value is not None:
                if not expr_eval.eval_numeric_expr(num_expr, float(p.value)):
                    p.setErrorMessage("数值不满足约束条件: {0}".format(num_expr))

    def execute(self, parameters, messages):
        import arcpy

        pmap = self._param_dict(parameters)
        p_ws = pmap.get("workspace_dir")
        workspace_dir = os.path.normpath(p_ws.valueAsText.strip()) if (p_ws and p_ws.valueAsText) else ""
        if not workspace_dir:
            raise arcpy.ExecuteError("工作空间目录 (workspace_dir) 不能为空。")
        os.makedirs(workspace_dir, exist_ok=True)

        staging_dir = os.path.join(workspace_dir, "_arcgis_inputs")
        args = {"workspace_dir": workspace_dir}

        for iid, inp in self._input_map.items():
            if iid == "workspace_dir":
                continue
            p = pmap.get(iid)
            if p is None or not p.enabled:
                continue

            itype = inp["type"]
            if itype in ("raster", "vector", "raster_or_vector", "csv", "file"):
                if p.valueAsText and p.valueAsText.strip():
                    args[iid] = arcgis_bridge.stage_input_path(
                        p.value, itype, iid, staging_dir, messages=messages
                    )
            else:
                val = _coerce_param_value(p, itype)
                if val is not None and val != "":
                    args[iid] = val

        all_spec_ids = {inp["id"] for inp in (self.MODEL_SPEC or {}).get("inputs", [])}
        if "n_workers" in all_spec_ids and "n_workers" not in args:
            args["n_workers"] = int(config.load_config().get("default_n_workers", -1))

        validate_only = bool(pmap["opt_validate_only"].value) if "opt_validate_only" in pmap else False
        locale = "zh" if config.load_config().get("language", "bilingual") == "zh" else "en"

        if validate_only:
            messages.addMessage("[InVEST] 正在验证模型 {0} 参数...".format(self.model_id))
            res = runner.run_worker_action(
                "validate",
                {"model_id": self.model_id, "args": args, "locale": locale},
                messages=messages,
            )
            warnings_list = res.get("warnings", [])
            if warnings_list:
                for keys, msg in warnings_list:
                    messages.addErrorMessage("参数 {0}: {1}".format(", ".join(keys), msg))
                raise arcpy.ExecuteError("参数验证失败，共 {0} 项错误。".format(len(warnings_list)))
            messages.addMessage("[InVEST] 参数验证通过！所有输入均合法。")
            return

        payload = {
            "model_id": self.model_id,
            "args": args,
            "locale": locale,
            "generate_report": bool(pmap["opt_generate_report"].value) if "opt_generate_report" in pmap else False,
            "generate_metadata": bool(pmap["opt_generate_metadata"].value) if "opt_generate_metadata" in pmap else True,
            "save_paramset_path": (
                pmap["opt_save_paramset"].valueAsText.strip()
                if "opt_save_paramset" in pmap and pmap["opt_save_paramset"].valueAsText
                else ""
            ),
            "export_python_path": (
                pmap["opt_export_python"].valueAsText.strip()
                if "opt_export_python" in pmap and pmap["opt_export_python"].valueAsText
                else ""
            ),
        }

        messages.addMessage("[InVEST] 开始运行模型: {0} ({1})".format(self.label, self.model_id))
        res = runner.run_worker_action("run_model", payload, messages=messages, check_cancel=True)

        if res.get("validation_failed"):
            warnings_list = res.get("warnings", [])
            for keys, msg in warnings_list:
                messages.addErrorMessage("参数验证错误 [{0}]: {1}".format(", ".join(keys), msg))
            raise arcpy.ExecuteError("InVEST 参数验证未通过（共 {0} 项）。".format(len(warnings_list)))

        if res.get("logfile"):
            messages.addMessage("[InVEST] 运行日志: {0}".format(res["logfile"]))
        if res.get("file_registry_json"):
            messages.addMessage("[InVEST] 输出清单: {0}".format(res["file_registry_json"]))
        if res.get("report_html"):
            messages.addMessage("[InVEST] HTML 结果报告: {0}".format(res["report_html"]))

        add_to_map = bool(pmap["opt_add_outputs_to_map"].value) if "opt_add_outputs_to_map" in pmap else True
        if add_to_map and res.get("file_registry"):
            arcgis_bridge.add_outputs_to_active_map(
                res["file_registry"], self.MODEL_SPEC, messages=messages
            )
        messages.addMessage("[InVEST] 模型 {0} 运行完成！".format(self.model_id))


def create_model_tool_class(model_spec_dict):
    """Create a concrete ArcGIS Pro tool class for one InVEST model."""
    cls_name = manifest.model_id_to_class_name(model_spec_dict["model_id"])
    return type(
        cls_name,
        (BaseInVESTModelTool,),
        {
            "MODEL_SPEC": model_spec_dict,
            "__doc__": model_spec_dict.get("about", ""),
        },
    )
