# -*- coding: utf-8 -*-
"""Generate portable ArcGIS Pro .pyt.xml metadata files (no hardcoded paths)."""
import datetime
import html
import os
import xml.etree.ElementTree as ET

from . import config
from . import manifest
from . import tool_factory
from . import utility_tools

USERGUIDE_BASE = "https://storage.googleapis.com/releases.naturalcapitalproject.org/invest-userguide/latest/en/"


def _div_html(paragraphs):
    parts = ['<DIV STYLE="text-align:Left;">']
    for p in paragraphs:
        if p:
            parts.append("<P>{0}</P>".format(html.escape(str(p))))
    parts.append("</DIV>")
    return "".join(parts)


def _format_userguide_url(ug):
    if not ug:
        return ""
    if ug.startswith("http://") or ug.startswith("https://"):
        return ug
    return USERGUIDE_BASE + ug.lstrip("/")


def _write_xml(tree_root, out_path):
    tree = ET.ElementTree(tree_root)
    try:
        ET.indent(tree, space="  ")
    except Exception:
        pass
    tree.write(out_path, encoding="utf-8", xml_declaration=True)


def _add_esri_node(root):
    now = datetime.datetime.now()
    esri = ET.SubElement(root, "Esri")
    ET.SubElement(esri, "CreaDate").text = now.strftime("%Y%m%d")
    ET.SubElement(esri, "CreaTime").text = now.strftime("%H%M%S00")
    ET.SubElement(esri, "ArcGISFormat").text = "1.0"
    ET.SubElement(esri, "SyncOnce").text = "TRUE"
    ET.SubElement(esri, "ModDate").text = now.strftime("%Y%m%d")
    ET.SubElement(esri, "ModTime").text = now.strftime("%H%M%S")


def _build_toolbox_xml(pyt_path):
    root = ET.Element("metadata", {"xml:lang": "zh"})
    _add_esri_node(root)
    tb = ET.SubElement(root, "toolbox", {"name": "InVEST_Pro", "alias": "invest"})
    ET.SubElement(tb, "toolsets")
    dinfo = ET.SubElement(root, "dataIdInfo")
    cit = ET.SubElement(dinfo, "idCitation")
    ET.SubElement(cit, "resTitle").text = "InVEST Ecosystem Services Toolbox (Portable)"
    ET.SubElement(dinfo, "idAbs").text = (
        "基于 natcap/invest 的便携式 ArcGIS Pro 全功能工具箱，适配任意版本 ArcGIS Pro，无需独立安装 InVEST 桌面端。"
    )
    _write_xml(root, pyt_path + ".xml")


def _describe_input_ref(inp, lang):
    paras = []
    zh_about = (inp.get("about_zh") or "").strip()
    en_about = (inp.get("about") or "").strip()
    if lang == "zh":
        if zh_about or en_about:
            paras.append(zh_about or en_about)
    elif lang == "en":
        if en_about or zh_about:
            paras.append(en_about or zh_about)
    else:
        if zh_about and zh_about != en_about:
            paras.append(zh_about)
        if en_about:
            paras.append(en_about)

    units = (inp.get("units") or "").strip()
    if units:
        paras.append("单位 (Units): {0}".format(units))

    req = inp.get("required", True)
    if isinstance(req, str):
        paras.append("条件必填规则 (Conditional Required): {0}".format(req))
    allowed = inp.get("allowed", True)
    if isinstance(allowed, str):
        paras.append("参数启用条件 (Enabled When): {0}".format(allowed))
    if inp.get("expression"):
        paras.append("数值约束 (Constraint): {0}".format(inp["expression"]))

    if inp.get("geometry_types"):
        paras.append("允许几何类型 (Geometry): {0}".format(", ".join(inp["geometry_types"])))

    if inp.get("options"):
        paras.append("可选值 (Options):")
        for opt in inp["options"]:
            dn = manifest.format_bilingual(opt.get("display_name", opt["key"]), "", lang)
            ab = manifest.format_bilingual(opt.get("about", ""), opt.get("about_zh", ""), lang)
            line = "  • {0} ({1})".format(opt["key"], dn) + (": {0}".format(ab) if ab else "")
            paras.append(line)

    if inp.get("columns"):
        cols = ["{0} ({1})".format(c["id"], c["type"]) for c in inp["columns"]]
        paras.append("CSV 表列规范 (Columns): {0}".format(", ".join(cols)))

    if inp.get("fields"):
        flds = ["{0} ({1})".format(f["id"], f["type"]) for f in inp["fields"]]
        paras.append("矢量字段规范 (Fields): {0}".format(", ".join(flds)))

    return _div_html(paras or [inp.get("name", inp["id"])])


def _param_meta_attrs(inp):
    itype = inp["type"]
    req_flag = inp.get("required", True)
    ptype = "Required" if req_flag is True else "Optional"
    direction = "Input"
    dt_map = {
        "workspace": "Folder",
        "raster": "Raster Layer",
        "vector": "Feature Layer",
        "raster_or_vector": "Raster Layer;Feature Layer",
        "csv": "File",
        "file": "File",
        "integer": "Long",
        "number": "Double",
        "ratio": "Double",
        "percent": "Double",
        "boolean": "Boolean",
        "string": "String",
        "option_string": "String",
    }
    return ptype, direction, dt_map.get(itype, "String")


def _build_model_tool_xml(pyt_base, model_spec, lang):
    cls_name = manifest.model_id_to_class_name(model_spec["model_id"])
    disp = manifest.format_bilingual(
        model_spec.get("model_title", model_spec["model_id"]),
        model_spec.get("model_title_zh", ""),
        lang,
    )

    root = ET.Element("metadata", {"xml:lang": "zh"})
    _add_esri_node(root)
    tool_el = ET.SubElement(
        root,
        "tool",
        {"name": cls_name, "displayname": disp, "toolboxalias": "invest"},
    )
    params_el = ET.SubElement(tool_el, "parameters")

    p_load = ET.SubElement(
        params_el,
        "param",
        {
            "name": "load_paramset_file",
            "displayname": "从参数集/日志自动填充参数 (Load .invs.json / Logfile)",
            "type": "Optional",
            "direction": "Input",
            "datatype": "File",
        },
    )
    ET.SubElement(p_load, "dialogReference").text = _div_html(
        ["可选：选择一个 InVEST 参数集 (.invs.json) 或运行日志 (.txt)，工具将自动填充对应参数。"]
    )

    for inp, _cat in tool_factory._iter_ordered_input_specs(model_spec):
        ptype, direction, dtype = _param_meta_attrs(inp)
        p_disp = tool_factory._build_display_name(inp, lang)
        p_el = ET.SubElement(
            params_el,
            "param",
            {
                "name": inp["id"],
                "displayname": p_disp,
                "type": ptype,
                "direction": direction,
                "datatype": dtype,
            },
        )
        ET.SubElement(p_el, "dialogReference").text = _describe_input_ref(inp, lang)

    summary_paras = []
    if model_spec.get("about_zh"):
        summary_paras.append(model_spec["about_zh"])
    if model_spec.get("about") and model_spec["about"] != model_spec.get("about_zh"):
        summary_paras.append(model_spec["about"])
    ug_url = _format_userguide_url(model_spec.get("userguide", ""))
    if ug_url:
        summary_paras.append("官方用户指南 (InVEST User Guide): {0}".format(ug_url))

    ET.SubElement(tool_el, "summary").text = _div_html(summary_paras or [disp])

    usage_paras = [
        "模型 ID: {0} | Python 模块: {1}".format(model_spec["model_id"], model_spec.get("pyname", "")),
        "支持直接输入 ArcGIS Pro 地图图层、File Geodatabase (.gdb) 栅格/要素及标准 GeoTIFF/Shapefile/GeoPackage。",
    ]
    if model_spec.get("outputs"):
        usage_paras.append("主要输出文件 (Outputs):")
        for out in model_spec["outputs"][:12]:
            ab = manifest.format_bilingual(out.get("about", ""), out.get("about_zh", ""), lang)
            usage_paras.append("  • {0}: {1}".format(out.get("path", out["id"]), ab))
    ET.SubElement(tool_el, "usage").text = _div_html(usage_paras)

    dinfo = ET.SubElement(root, "dataIdInfo")
    cit = ET.SubElement(dinfo, "idCitation")
    ET.SubElement(cit, "resTitle").text = disp
    ET.SubElement(dinfo, "idAbs").text = summary_paras[0] if summary_paras else disp

    out_path = "{0}.{1}.pyt.xml".format(pyt_base, cls_name)
    _write_xml(root, out_path)
    return out_path


def _build_utility_tool_xml(pyt_base, tool_cls):
    inst = tool_cls()
    cls_name = tool_cls.__name__
    root = ET.Element("metadata", {"xml:lang": "zh"})
    _add_esri_node(root)
    tool_el = ET.SubElement(
        root,
        "tool",
        {"name": cls_name, "displayname": inst.label, "toolboxalias": "invest"},
    )
    params_el = ET.SubElement(tool_el, "parameters")

    try:
        params = inst.getParameterInfo() or []
    except Exception:
        params = []

    for p in params:
        p_el = ET.SubElement(
            params_el,
            "param",
            {
                "name": p.name,
                "displayname": p.displayName,
                "type": p.parameterType,
                "direction": p.direction,
                "datatype": str(p.datatype),
            },
        )
        ET.SubElement(p_el, "dialogReference").text = _div_html([p.displayName])

    ET.SubElement(tool_el, "summary").text = _div_html([inst.description or inst.label])
    dinfo = ET.SubElement(root, "dataIdInfo")
    cit = ET.SubElement(dinfo, "idCitation")
    ET.SubElement(cit, "resTitle").text = inst.label
    out_path = "{0}.{1}.pyt.xml".format(pyt_base, cls_name)
    _write_xml(root, out_path)
    return out_path


def generate_all_xml(pyt_path=None):
    if pyt_path is None:
        pyt_path = os.path.join(config.TOOLBOX_DIR, "InVEST_Pro.pyt")
    pyt_base = os.path.splitext(pyt_path)[0]
    _build_toolbox_xml(pyt_path)

    lang = config.load_config().get("language", "bilingual")
    mf = manifest.load_manifest()
    count = 1
    for _mid, spec in sorted(mf.get("models", {}).items()):
        _build_model_tool_xml(pyt_base, spec, lang)
        count += 1

    for ucls in utility_tools.UTILITY_TOOL_CLASSES:
        _build_utility_tool_xml(pyt_base, ucls)
        count += 1

    return count
