# -*- coding: utf-8 -*-
"""Eight Workbench/CLI-parity portable utility tools for InVEST_Pro.pyt."""
import os
import subprocess
import sys
import tempfile

from . import arcgis_bridge
from . import config
from . import manifest
from . import runner

CAT_SETUP = "00. 环境与配置 (Setup & Settings)"
CAT_BATCH = "06. 参数集、脚本导出与批处理 (Datastack, Export & Batch)"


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


def _model_choices():
    mf = manifest.load_manifest()
    return sorted(mf.get("models", {}).keys())


def _clear_folder_existence_error(param):
    if param is not None and param.hasError():
        msg = param.message or ""
        if any(k in msg for k in ("000732", "does not exist", "不存在", "000725", "000258", "already exists", "已存在")):
            param.clearMessage()


class EnvSetupTool(object):
    """Inspect/repair _invest_env, switch language, and configure GeoMetaMaker profile."""

    def __init__(self):
        self.label = "环境安装、诊断与设置 (Environment & Settings)"
        self.description = (
            "诊断或修复独立 natcap.invest 运行环境 (_invest_env)，自动检测当前 ArcGIS Pro 版本、"
            "验证 GDAL/PROJ 及 C++ 扩展，设置界面语言与 GeoMetaMaker 元数据配置。"
        )
        self.category = CAT_SETUP
        self.canRunInBackground = False

    def getParameterInfo(self):
        cfg = config.load_config()
        p_action = _new_param(
            "操作模式 (Action)",
            "action",
            "GPString",
            "Required",
            "Input",
        )
        p_action.filter.type = "ValueList"
        p_action.filter.list = [
            "Diagnose Only (仅诊断当前环境)",
            "Install or Repair _invest_env (安装或修复隔离环境)",
            "Save Settings Only (仅保存语言与路径设置)",
        ]
        p_action.value = "Diagnose Only (仅诊断当前环境)"

        p_py = _new_param(
            "InVEST Python 解释器路径 (填 auto 自动定位便携环境)",
            "python_exe",
            "GPString",
            "Optional",
            "Input",
        )
        p_py.value = cfg.get("python_exe", "auto") or "auto"

        p_lang = _new_param(
            "工具箱界面语言 (Display Language)",
            "language",
            "GPString",
            "Optional",
            "Input",
        )
        p_lang.filter.type = "ValueList"
        p_lang.filter.list = ["bilingual", "zh", "en"]
        p_lang.value = cfg.get("language", "bilingual")

        p_workers = _new_param(
            "默认并行工作进程数 (Default n_workers)",
            "default_n_workers",
            "GPLong",
            "Optional",
            "Input",
        )
        p_workers.value = int(cfg.get("default_n_workers", -1))

        p_contact_name = _new_param(
            "元数据联系人姓名 (GeoMetaMaker Contact Name)",
            "contact_name",
            "GPString",
            "Optional",
            "Input",
            "GeoMetaMaker 元数据配置 (可选)",
        )
        p_contact_email = _new_param(
            "元数据联系人邮箱 (GeoMetaMaker Contact Email)",
            "contact_email",
            "GPString",
            "Optional",
            "Input",
            "GeoMetaMaker 元数据配置 (可选)",
        )
        p_license = _new_param(
            "元数据默认许可名称 (GeoMetaMaker License Title)",
            "license_title",
            "GPString",
            "Optional",
            "Input",
            "GeoMetaMaker 元数据配置 (可选)",
        )
        return [p_action, p_py, p_lang, p_workers, p_contact_name, p_contact_email, p_license]

    def isLicensed(self):
        return True

    def execute(self, parameters, messages):
        import arcpy

        pmap = {p.name: p for p in parameters}
        action = pmap["action"].valueAsText or "Diagnose Only"

        pro_info = config.detect_arcgis_pro_info()
        messages.addMessage(
            "[ArcGIS Pro] 版本: {0} | 安装目录: {1}".format(
                pro_info.get("version") or "unknown",
                pro_info.get("install_dir") or "unknown",
            )
        )

        cfg = config.load_config()
        if pmap["python_exe"].valueAsText:
            raw_py = pmap["python_exe"].valueAsText.strip()
            cfg["python_exe"] = "auto" if raw_py.lower() == "auto" else os.path.normpath(raw_py)
        if pmap["language"].valueAsText:
            cfg["language"] = pmap["language"].valueAsText.strip()
        if pmap["default_n_workers"].value is not None:
            cfg["default_n_workers"] = int(pmap["default_n_workers"].value)
        saved_cfg = config.save_config(cfg)
        messages.addMessage("[配置] 已保存配置到 {0}".format(config.CONFIG_PATH))

        if action.startswith("Install or Repair"):
            setup_script = os.path.join(config.TOOLBOX_DIR, "scripts", "setup_invest_env.py")
            installer_py = pro_info.get("python_exe") or sys.executable
            if installer_py.lower().endswith("arcgispro.exe"):
                installer_py = os.path.join(
                    os.path.dirname(installer_py), "Python", "envs", "arcgispro-py3", "python.exe"
                )
            messages.addMessage("[安装] 正在创建/验证 conda-forge _invest_env，可能需要数分钟...")
            proc = subprocess.run(
                [installer_py, setup_script],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                universal_newlines=True,
                encoding="utf-8",
                errors="replace",
            )
            if proc.stdout:
                messages.addMessage(proc.stdout)
            if proc.returncode != 0:
                raise arcpy.ExecuteError("创建/修复 _invest_env 失败。")

        if not action.startswith("Save Settings"):
            diag = runner.run_worker_action(
                "diagnostics",
                {},
                messages=messages,
                check_cancel=True,
                python_exe_override=saved_cfg.get("python_exe"),
            )
            messages.addMessage("Python: {0}".format(diag["python_executable"]))
            messages.addMessage("InVEST 版本: {0}".format(diag["invest_version"]))
            messages.addMessage(
                "GDAL 版本: {0} | EPSG:4326: {1}".format(diag["gdal_version"], diag["epsg4326_status"])
            )
            messages.addMessage("已发现模型数量: {0}".format(diag["model_count"]))
            failed = {k: v for k, v in diag.get("modules", {}).items() if v != "OK"}
            if failed:
                for k, v in failed.items():
                    messages.addErrorMessage("模块加载失败 {0}: {1}".format(k, v))
                raise arcpy.ExecuteError("部分 InVEST / C++ 扩展模块导入失败。")
            messages.addMessage("[诊断通过] 所有 InVEST 模型与 C++ 编译扩展均可正常导入！")

            c_name = pmap["contact_name"].valueAsText
            c_email = pmap["contact_email"].valueAsText
            lic_title = pmap["license_title"].valueAsText
            if any([c_name, c_email, lic_title]):
                prof_payload = {}
                if c_name or c_email:
                    prof_payload["contact"] = {}
                    if c_name:
                        prof_payload["contact"]["individual_name"] = c_name
                    if c_email:
                        prof_payload["contact"]["email"] = c_email
                if lic_title:
                    prof_payload["license"] = {"title": lic_title}
                runner.run_worker_action("set_geometamaker_profile", prof_payload, messages=messages)
                messages.addMessage("[GeoMetaMaker] 元数据配置文件已更新。")


class SyncModelsTool(object):
    """Rescan natcap.invest.models and regenerate manifest + .pyt.xml metadata."""

    def __init__(self):
        self.label = "同步模型清单与插件 (Sync Models & Plugins)"
        self.description = (
            "重新扫描 _invest_env 中的 natcap.invest.models（含第三方 invest-* 插件），"
            "更新 models_manifest.json 并重新生成全部 .pyt.xml 帮助文档。"
        )
        self.category = CAT_SETUP
        self.canRunInBackground = False

    def getParameterInfo(self):
        p_xml = _new_param(
            "同时重新生成 .pyt.xml 工具帮助元数据 (Regenerate PYT XML)",
            "regenerate_xml",
            "GPBoolean",
            "Optional",
            "Input",
        )
        p_xml.value = True
        return [p_xml]

    def isLicensed(self):
        return True

    def execute(self, parameters, messages):
        from . import xml_generator

        res = runner.run_worker_action(
            "export_manifest",
            {"output_path": config.MANIFEST_PATH},
            messages=messages,
            check_cancel=True,
        )
        manifest.load_manifest(force=True)
        messages.addMessage(
            "[同步] 已更新模型清单 ({0} 个模型): {1}".format(
                res.get("model_count", 0), res.get("output_path")
            )
        )
        if parameters[0].value:
            count = xml_generator.generate_all_xml()
            messages.addMessage("[同步] 已生成 {0} 个 .pyt.xml 帮助元数据文件。".format(count))
        messages.addMessage("提示：若新增了模型插件，请在 ArcGIS Pro 目录窗格右键工具箱选择“刷新 (Refresh)”。")


class RunDatastackTool(object):
    """Execute any InVEST model directly from a .invs.json / .invest.tar.gz / logfile."""

    def __init__(self):
        self.label = "从参数集/归档直接运行 (Run from Datastack)"
        self.description = "读取 .invs.json 参数集、.invest.tar.gz 归档或运行日志并直接执行对应 InVEST 模型。"
        self.category = CAT_BATCH
        self.canRunInBackground = False

    def getParameterInfo(self):
        p_ds = _new_param(
            "参数集 / 归档 / 日志文件 (.invs.json / .tar.gz / .txt)",
            "datastack_path",
            "DEFile",
            "Required",
            "Input",
        )
        p_ds.filter.list = ["json", "gz", "txt"]

        p_ws = _new_param(
            "覆盖工作空间目录 (Override Workspace, 可选)",
            "workspace_override",
            "DEFolder",
            "Optional",
            "Input",
        )
        p_rep = _new_param(
            "生成 HTML 结果报告 (Generate HTML Report)",
            "generate_report",
            "GPBoolean",
            "Optional",
            "Input",
        )
        p_rep.value = True

        p_meta = _new_param(
            "生成 GeoMetaMaker 元数据 (Generate Metadata)",
            "generate_metadata",
            "GPBoolean",
            "Optional",
            "Input",
        )
        p_meta.value = True

        p_map = _new_param(
            "运行后自动加载空间结果到当前地图 (Add Outputs to Map)",
            "add_outputs_to_map",
            "GPBoolean",
            "Optional",
            "Input",
        )
        p_map.value = True

        return [p_ds, p_ws, p_rep, p_meta, p_map]

    def isLicensed(self):
        return True

    def updateMessages(self, parameters):
        _clear_folder_existence_error(parameters[1])

    def execute(self, parameters, messages):
        import arcpy

        ds_path = os.path.normpath(parameters[0].valueAsText.strip())
        ws_override = parameters[1].valueAsText.strip() if parameters[1].valueAsText else ""
        extract_dir = None
        if ds_path.lower().endswith(".tar.gz") or ds_path.lower().endswith(".tgz"):
            extract_dir = tempfile.mkdtemp(prefix="invest_extract_")

        info = runner.run_worker_action(
            "read_datastack",
            {"filepath": ds_path, "extract_path": extract_dir},
            messages=messages,
        )
        model_id = info["model_id"]
        args = dict(info["args"] or {})
        if ws_override:
            args["workspace_dir"] = os.path.normpath(ws_override)
        if not args.get("workspace_dir"):
            raise arcpy.ExecuteError("参数集内未指定 workspace_dir，请在工具中填写覆盖工作空间目录。")

        messages.addMessage(
            "[Datastack] 解析成功 -> 模型: {0}, 类型: {1}".format(model_id, info.get("type"))
        )
        res = runner.run_worker_action(
            "run_model",
            {
                "model_id": model_id,
                "args": args,
                "generate_report": bool(parameters[2].value),
                "generate_metadata": bool(parameters[3].value),
            },
            messages=messages,
            check_cancel=True,
        )
        if res.get("validation_failed"):
            for keys, msg in res.get("warnings", []):
                messages.addErrorMessage("验证失败 [{0}]: {1}".format(", ".join(keys), msg))
            raise arcpy.ExecuteError("Datastack 参数验证未通过。")

        if res.get("logfile"):
            messages.addMessage("运行日志: {0}".format(res["logfile"]))
        if res.get("report_html"):
            messages.addMessage("HTML 报告: {0}".format(res["report_html"]))
        if parameters[4].value and res.get("file_registry"):
            arcgis_bridge.add_outputs_to_active_map(res["file_registry"], messages=messages)


class ValidateDatastackTool(object):
    """Validate a .invs.json / .tar.gz / logfile using official InVEST validation."""

    def __init__(self):
        self.label = "验证参数集 (Validate Datastack)"
        self.description = "调用 InVEST 官方 validate() 检查 .invs.json / 归档 / 日志中的全部参数与空间重叠。"
        self.category = CAT_BATCH
        self.canRunInBackground = False

    def getParameterInfo(self):
        p_ds = _new_param(
            "参数集 / 归档 / 日志文件 (.invs.json / .tar.gz / .txt)",
            "datastack_path",
            "DEFile",
            "Required",
            "Input",
        )
        p_ds.filter.list = ["json", "gz", "txt"]

        p_fail = _new_param(
            "存在错误时返回工具失败状态 (Fail Tool on Validation Errors)",
            "fail_on_error",
            "GPBoolean",
            "Optional",
            "Input",
        )
        p_fail.value = True
        return [p_ds, p_fail]

    def isLicensed(self):
        return True

    def execute(self, parameters, messages):
        import arcpy

        ds_path = os.path.normpath(parameters[0].valueAsText.strip())
        extract_dir = (
            tempfile.mkdtemp(prefix="invest_val_")
            if ds_path.lower().endswith((".tar.gz", ".tgz"))
            else None
        )
        info = runner.run_worker_action(
            "read_datastack",
            {"filepath": ds_path, "extract_path": extract_dir},
            messages=messages,
        )
        res = runner.run_worker_action(
            "validate",
            {"model_id": info["model_id"], "args": info["args"]},
            messages=messages,
        )
        warnings_list = res.get("warnings", [])
        if warnings_list:
            for keys, msg in warnings_list:
                messages.addWarningMessage("[{0}] {1}".format(", ".join(keys), msg))
            if parameters[1].value:
                raise arcpy.ExecuteError("验证发现 {0} 项参数问题。".format(len(warnings_list)))
        else:
            messages.addMessage("[验证通过] 模型 '{0}' 参数集完全有效！".format(info["model_id"]))


class BuildDatastackArchiveTool(object):
    """Package .invs.json and all referenced data into a portable .invest.tar.gz archive."""

    def __init__(self):
        self.label = "打包参数与数据归档 (Build Datastack Archive)"
        self.description = "将 .invs.json 及其引用的全部栅格/矢量/表格打包为可移植的 .tar.gz 归档。"
        self.category = CAT_BATCH
        self.canRunInBackground = False

    def getParameterInfo(self):
        p_in = _new_param(
            "输入参数集文件 (.invs.json)",
            "paramset_path",
            "DEFile",
            "Required",
            "Input",
        )
        p_in.filter.list = ["json"]

        p_out = _new_param(
            "输出归档文件路径 (.tar.gz)",
            "archive_path",
            "DEFile",
            "Required",
            "Output",
        )
        p_out.filter.list = ["gz"]
        return [p_in, p_out]

    def isLicensed(self):
        return True

    def execute(self, parameters, messages):
        paramset_path = os.path.normpath(parameters[0].valueAsText.strip())
        archive_path = os.path.normpath(parameters[1].valueAsText.strip())
        if not archive_path.lower().endswith(".tar.gz"):
            if archive_path.lower().endswith(".gz"):
                archive_path = archive_path[:-3] + ".tar.gz"
            else:
                archive_path += ".invest.tar.gz"

        res = runner.run_worker_action(
            "build_archive",
            {"paramset_path": paramset_path, "archive_path": archive_path},
            messages=messages,
        )
        messages.addMessage("[打包完成] 归档已生成: {0}".format(res["archive_path"]))


class ExportPythonScriptTool(object):
    """Export a .invs.json parameter set to a standalone reproducible Python script."""

    def __init__(self):
        self.label = "导出独立 Python 脚本 (Export Python Script)"
        self.description = "根据 .invs.json 参数集生成可脱离界面独立运行的 InVEST Python 脚本。"
        self.category = CAT_BATCH
        self.canRunInBackground = False

    def getParameterInfo(self):
        p_in = _new_param(
            "输入参数集文件 (.invs.json)",
            "paramset_path",
            "DEFile",
            "Required",
            "Input",
        )
        p_in.filter.list = ["json"]

        p_out = _new_param(
            "输出 Python 脚本路径 (.py)",
            "output_py",
            "DEFile",
            "Required",
            "Output",
        )
        p_out.filter.list = ["py"]
        return [p_in, p_out]

    def isLicensed(self):
        return True

    def execute(self, parameters, messages):
        paramset_path = os.path.normpath(parameters[0].valueAsText.strip())
        output_py = os.path.normpath(parameters[1].valueAsText.strip())
        if not output_py.lower().endswith(".py"):
            output_py += ".py"
        res = runner.run_worker_action(
            "export_python",
            {"paramset_path": paramset_path, "output_py": output_py},
            messages=messages,
        )
        messages.addMessage("[导出完成] Python 脚本: {0}".format(res["output_py"]))


class BatchRunTool(object):
    """Run multiple .invs.json parameter sets sequentially."""

    def __init__(self):
        self.label = "批量运行参数集 (Batch Run Datastacks)"
        self.description = "按顺序批量执行多个 .invs.json 文件或文件夹内的全部参数集。"
        self.category = CAT_BATCH
        self.canRunInBackground = False

    def getParameterInfo(self):
        p_files = _new_param(
            "参数集文件列表 (.invs.json, 可选)",
            "paramset_files",
            "DEFile",
            "Optional",
            "Input",
            multiValue=True,
        )
        p_files.filter.list = ["json"]

        p_dir = _new_param(
            "包含参数集的文件夹 (Folder of .invs.json, 可选)",
            "paramset_folder",
            "DEFolder",
            "Optional",
            "Input",
        )

        p_stop = _new_param(
            "遇错即停 (Stop on First Error)",
            "stop_on_error",
            "GPBoolean",
            "Optional",
            "Input",
        )
        p_stop.value = False

        p_rep = _new_param(
            "生成 HTML 结果报告 (Generate HTML Reports)",
            "generate_report",
            "GPBoolean",
            "Optional",
            "Input",
        )
        p_rep.value = True
        return [p_files, p_dir, p_stop, p_rep]

    def isLicensed(self):
        return True

    def execute(self, parameters, messages):
        import arcpy

        targets = []
        if parameters[0].values:
            for v in parameters[0].values:
                p = os.path.normpath(str(v).strip())
                if os.path.isfile(p) and p not in targets:
                    targets.append(p)
        if parameters[1].valueAsText:
            folder = os.path.normpath(parameters[1].valueAsText.strip())
            if os.path.isdir(folder):
                for name in sorted(os.listdir(folder)):
                    if name.lower().endswith(".json"):
                        full = os.path.join(folder, name)
                        if full not in targets:
                            targets.append(full)

        if not targets:
            raise arcpy.ExecuteError("未提供任何 .invs.json 参数集文件。")

        stop_on_error = bool(parameters[2].value)
        gen_report = bool(parameters[3].value)
        ok_count = 0
        fail_list = []

        for idx, path in enumerate(targets, 1):
            messages.addMessage("=== [{0}/{1}] 执行: {2} ===".format(idx, len(targets), path))
            try:
                info = runner.run_worker_action("read_datastack", {"filepath": path}, messages=messages)
                res = runner.run_worker_action(
                    "run_model",
                    {
                        "model_id": info["model_id"],
                        "args": info["args"],
                        "generate_report": gen_report,
                        "generate_metadata": True,
                    },
                    messages=messages,
                    check_cancel=True,
                )
                if res.get("validation_failed"):
                    raise RuntimeError("Validation failed: {0}".format(res.get("warnings")))
                ok_count += 1
                messages.addMessage("[成功] {0} ({1})".format(os.path.basename(path), info["model_id"]))
            except Exception as exc:
                fail_list.append((path, str(exc)))
                messages.addErrorMessage("[失败] {0}: {1}".format(os.path.basename(path), exc))
                if stop_on_error:
                    raise arcpy.ExecuteError("批量运行中止于 {0}: {1}".format(path, exc))

        messages.addMessage("批量运行完成：成功 {0}/{1}，失败 {2}。".format(ok_count, len(targets), len(fail_list)))
        if fail_list:
            raise arcpy.ExecuteError("共 {0} 个参数集运行失败。".format(len(fail_list)))


class InspectModelSpecTool(object):
    """Print model parameter/output specs and optionally generate blank UTF-8 CSV templates."""

    def __init__(self):
        self.label = "查看模型参数规范与生成CSV模板 (Inspect Model & CSV Templates)"
        self.description = (
            "输出指定 InVEST 模型的完整输入参数、必选/条件规则、输出文件清单，"
            "并可一键生成所有 CSVInput 所需的带表头空白 CSV 模板。"
        )
        self.category = CAT_BATCH
        self.canRunInBackground = False

    def getParameterInfo(self):
        p_model = _new_param(
            "选择 InVEST 模型 (Model ID)",
            "model_id",
            "GPString",
            "Required",
            "Input",
        )
        choices = _model_choices()
        if choices:
            p_model.filter.type = "ValueList"
            p_model.filter.list = choices
            p_model.value = "carbon" if "carbon" in choices else choices[0]

        p_dir = _new_param(
            "CSV 模板输出目录 (Output Folder for CSV Templates, 可选)",
            "template_output_dir",
            "DEFolder",
            "Optional",
            "Input",
        )
        return [p_model, p_dir]

    def isLicensed(self):
        return True

    def updateMessages(self, parameters):
        _clear_folder_existence_error(parameters[1])

    def execute(self, parameters, messages):
        model_id = parameters[0].valueAsText.strip()
        mf = manifest.load_manifest()
        spec = mf.get("models", {}).get(model_id)
        if spec:
            messages.addMessage(
                "模型: {0} ({1})".format(
                    spec.get("model_title_zh") or spec.get("model_title"), model_id
                )
            )
            messages.addMessage("文档: {0}".format(spec.get("userguide", "")))
            messages.addMessage("--- 输入参数 (Inputs) ---")
            for inp in spec.get("inputs", []):
                if inp.get("hidden"):
                    continue
                req = inp.get("required")
                req_s = "必填" if req is True else ("可选" if req is False else "条件必填: {0}".format(req))
                messages.addMessage(
                    "  • {0} [{1}] ({2}) - {3}".format(
                        inp["id"], inp["type"], req_s, inp.get("name_zh") or inp.get("name")
                    )
                )
                if inp.get("columns"):
                    cols = ", ".join(c["id"] for c in inp["columns"])
                    messages.addMessage("      CSV 必须列: {0}".format(cols))
            messages.addMessage("--- 输出文件 (Outputs) ---")
            for out in spec.get("outputs", []):
                messages.addMessage(
                    "  • {0} : {1}".format(
                        out.get("path", out["id"]), out.get("about_zh") or out.get("about")
                    )
                )

        if parameters[1].valueAsText:
            out_dir = os.path.normpath(parameters[1].valueAsText.strip())
            res = runner.run_worker_action(
                "generate_csv_templates",
                {"model_id": model_id, "output_dir": out_dir},
                messages=messages,
            )
            templates = res.get("templates", [])
            if templates:
                for tpl in templates:
                    messages.addMessage(
                        "[CSV模板] {0} -> {1} (表头: {2})".format(
                            tpl["input_id"], tpl["path"], ", ".join(tpl["headers"])
                        )
                    )
            else:
                messages.addMessage("模型 '{0}' 没有定义固定列结构的 CSV 输入。".format(model_id))


UTILITY_TOOL_CLASSES = [
    EnvSetupTool,
    SyncModelsTool,
    RunDatastackTool,
    ValidateDatastackTool,
    BuildDatastackArchiveTool,
    ExportPythonScriptTool,
    BatchRunTool,
    InspectModelSpecTool,
]
