# -*- coding: utf-8 -*-
"""Portable ArcGIS Pro Python Toolbox providing full InVEST functionality (Pro 2.x & 3.x)."""
import os
import sys

_TOOLBOX_DIR = os.path.dirname(os.path.abspath(__file__))
if _TOOLBOX_DIR not in sys.path:
    sys.path.insert(0, _TOOLBOX_DIR)

from invest_toolkit import manifest as _manifest
from invest_toolkit import tool_factory as _tool_factory
from invest_toolkit import utility_tools as _utility_tools


def _register_all_tools():
    tools = []
    for ucls in _utility_tools.UTILITY_TOOL_CLASSES:
        globals()[ucls.__name__] = ucls
        tools.append(ucls)

    mf = _manifest.load_manifest()
    for _mid, mspec in sorted(mf.get("models", {}).items()):
        cls = _tool_factory.create_model_tool_class(mspec)
        globals()[cls.__name__] = cls
        tools.append(cls)
    return tools


_ALL_TOOL_CLASSES = _register_all_tools()


class Toolbox(object):
    def __init__(self):
        """Define the toolbox (the name of the toolbox is the name of the .pyt file)."""
        self.label = "InVEST Ecosystem Services Toolbox (Portable)"
        self.alias = "invest"
        self.tools = list(_ALL_TOOL_CLASSES)
