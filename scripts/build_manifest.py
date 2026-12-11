# -*- coding: utf-8 -*-
"""Generate models_manifest.json (via _invest_env) and all portable .pyt.xml metadata files."""
import argparse
import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from invest_toolkit import config
from invest_toolkit import manifest
from invest_toolkit import runner
from invest_toolkit import xml_generator


def main():
    parser = argparse.ArgumentParser(description="Build InVEST models manifest and PYT XML metadata")
    parser.add_argument("--xml-only", action="store_true", help="Only regenerate .pyt.xml from existing manifest")
    args = parser.parse_args()

    if not args.xml_only:
        res = runner.run_worker_action(
            "export_manifest",
            {"output_path": config.MANIFEST_PATH},
            check_cancel=False,
        )
        print("Manifest exported: {0} ({1} models)".format(res["output_path"], res["model_count"]))

    manifest.load_manifest(force=True)
    xml_count = xml_generator.generate_all_xml()
    print("Generated {0} .pyt.xml metadata files.".format(xml_count))


if __name__ == "__main__":
    main()
