# -*- coding: utf-8 -*-
"""Manifest loader, category mapping, and bilingual formatting."""
import json
import os
import re

from . import config

_MANIFEST_CACHE = {"mtime": None, "data": None}

MODEL_CATEGORY_MAP = {
    # 01. Terrestrial
    "carbon": "01. 陆地生态系统模型 (Terrestrial Models)",
    "forest_carbon_edge_effect": "01. 陆地生态系统模型 (Terrestrial Models)",
    "habitat_quality": "01. 陆地生态系统模型 (Terrestrial Models)",
    "habitat_risk_assessment": "01. 陆地生态系统模型 (Terrestrial Models)",
    "pollination": "01. 陆地生态系统模型 (Terrestrial Models)",
    "crop_production_percentile": "01. 陆地生态系统模型 (Terrestrial Models)",
    "crop_production_regression": "01. 陆地生态系统模型 (Terrestrial Models)",
    "scenic_quality": "01. 陆地生态系统模型 (Terrestrial Models)",
    # 02. Freshwater
    "annual_water_yield": "02. 淡水生态系统模型 (Freshwater Models)",
    "ndr": "02. 淡水生态系统模型 (Freshwater Models)",
    "sdr": "02. 淡水生态系统模型 (Freshwater Models)",
    "seasonal_water_yield": "02. 淡水生态系统模型 (Freshwater Models)",
    "urban_flood_risk_mitigation": "02. 淡水生态系统模型 (Freshwater Models)",
    # 03. Marine & Coastal
    "coastal_blue_carbon": "03. 海洋与海岸带模型 (Marine & Coastal Models)",
    "coastal_blue_carbon_preprocessor": "03. 海洋与海岸带模型 (Marine & Coastal Models)",
    "coastal_vulnerability": "03. 海洋与海岸带模型 (Marine & Coastal Models)",
    "wave_energy": "03. 海洋与海岸带模型 (Marine & Coastal Models)",
    "wind_energy": "03. 海洋与海岸带模型 (Marine & Coastal Models)",
    # 04. Urban & Cultural
    "urban_cooling_model": "04. 城市与游憩模型 (Urban & Cultural Models)",
    "urban_nature_access": "04. 城市与游憩模型 (Urban & Cultural Models)",
    "stormwater": "04. 城市与游憩模型 (Urban & Cultural Models)",
    "urban_stormwater_retention": "04. 城市与游憩模型 (Urban & Cultural Models)",
    "urban_mental_health": "04. 城市与游憩模型 (Urban & Cultural Models)",
    "recreation": "04. 城市与游憩模型 (Urban & Cultural Models)",
    # 05. Supporting Spatial Tools
    "delineateit": "05. 辅助空间工具 (Supporting Spatial Tools)",
    "routedem": "05. 辅助空间工具 (Supporting Spatial Tools)",
    "scenario_generator_proximity": "05. 辅助空间工具 (Supporting Spatial Tools)",
}

DEFAULT_OTHER_CATEGORY = "07. 扩展与插件模型 (Other & Plugin Models)"

_CLASS_NAME_OVERRIDES = {
    "routedem": "RouteDem",
    "delineateit": "DelineateIt",
    "ndr": "NutrientDeliveryRatio",
    "sdr": "SedimentDeliveryRatio",
    "hra": "HabitatRiskAssessment",
}


def load_manifest(force=False):
    path = config.MANIFEST_PATH
    if not os.path.isfile(path):
        return {"invest_version": "unknown", "locales": ["en"], "model_count": 0, "models": {}}

    mtime = os.path.getmtime(path)
    if not force and _MANIFEST_CACHE["data"] is not None and _MANIFEST_CACHE["mtime"] == mtime:
        return _MANIFEST_CACHE["data"]

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    _MANIFEST_CACHE["mtime"] = mtime
    _MANIFEST_CACHE["data"] = data
    return data


def model_id_to_class_name(model_id):
    if model_id in _CLASS_NAME_OVERRIDES:
        return _CLASS_NAME_OVERRIDES[model_id]
    parts = [p for p in re.split(r"[^a-zA-Z0-9]+", model_id) if p]
    name = "".join(p[:1].upper() + p[1:] for p in parts)
    if not name or not name[0].isalpha():
        name = "Invest" + name
    return name


def get_model_category(model_id):
    return MODEL_CATEGORY_MAP.get(model_id, DEFAULT_OTHER_CATEGORY)


def format_bilingual(en_text, zh_text, language=None):
    if language is None:
        language = config.load_config().get("language", "bilingual")
    en_s = (en_text or "").strip()
    zh_s = (zh_text or "").strip()
    if language == "zh":
        return zh_s or en_s
    if language == "en":
        return en_s or zh_s
    if zh_s and en_s and zh_s != en_s:
        return "{0} ({1})".format(zh_s, en_s)
    return zh_s or en_s
