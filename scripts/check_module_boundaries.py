#!/usr/bin/env python3
"""Reject imports from implementation-private addon modules."""

from __future__ import annotations

import ast
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDONS = ROOT / "extra-addons"

PRIVATE_IMPORTS = {
    "odoo.addons.la_recaida_employees.models._security":
        "odoo.addons.la_recaida_employees.contracts",
    "odoo.addons.la_recaida_employees.models.pos_authorization":
        "odoo.addons.la_recaida_employees.contracts",
    "odoo.addons.la_recaida_kds.models.pos_order_line":
        "odoo.addons.la_recaida_kds.contracts",
    "odoo.addons.la_recaida_pos_config.models.res_config_settings":
        "odoo.addons.la_recaida_pos_config.contracts",
}

# Temporary Phase 1 baseline.  These consumers remain unchanged by design;
# Phase 2 will migrate them to the public contracts.
BASELINE_IMPORTS = {
    "la_recaida_cash/tests/test_cash_drawer.py",
    "la_recaida_inventory/tests/test_kds_integration.py",
    "la_recaida_kds/tests/test_kds.py",
    "la_recaida_kds/tests/test_routing_events.py",
    "la_recaida_pos_admin/models/pos_config_admin.py",
    "la_recaida_pos_admin/models/pos_config_settings.py",
    "la_recaida_pos_ops/tests/test_delete_line_r12.py",
    "la_recaida_pos_ops/tests/test_split_check.py",
    "la_recaida_pos_standard/tests/test_payment_change.py",
}


def addon_name(path: Path) -> str | None:
    try:
        relative = path.relative_to(ADDONS)
    except ValueError:
        return None
    return relative.parts[0] if relative.parts else None


def import_targets(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            yield node.lineno, module
        elif isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--baseline",
        action="store_true",
        help="ignore only the explicitly listed Phase 1 legacy consumers",
    )
    args = parser.parse_args()
    errors = []
    for path in sorted(ADDONS.glob("la_recaida_*/**/*.py")):
        owner = addon_name(path)
        if owner is None:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError as exc:
            errors.append(f"SYNTAX ERROR: {path}:{exc.lineno}: {exc.msg}")
            continue
        for lineno, module in import_targets(tree):
            replacement = PRIVATE_IMPORTS.get(module)
            if replacement is None:
                continue
            target_addon = module.removeprefix("odoo.addons.").split(".", 1)[0]
            if owner == target_addon:
                continue
            relative = path.relative_to(ADDONS).as_posix()
            if args.baseline and relative in BASELINE_IMPORTS:
                continue
            errors.append(
                f"BOUNDARY ERROR: {path}:{lineno}: private import {module}; "
                f"use {replacement}"
            )
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("Module boundary check passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
