#!/usr/bin/env python3
"""Verifica la documentación de La Recaída contra el código.

Comprueba:
1. Cada referencia `ruta:línea` de docs/*.md y docs/modulos/*.md resuelve a un
   único archivo y la línea existe.
2. Cada módulo propio `la_recaida_*` tiene su ficha en docs/modulos/.
3. (Opcional) Los modelos y campos declarados en `models/*.py` existen en la BD,
   contrastando contra un volcado de `ir_model_fields` en JSON.

Convenciones de resolución:
- Ruta completa si existe; si no, cualquier ruta que termine en `/ruta`.
- `concern/archivo` equivale a `extra-addons/la_recaida_<concern>/archivo`.
- En docs/modulos/<módulo>.md se prefiere el archivo bajo ese módulo.

Uso:
    python3 scripts/check_docs.py [--root RAIZ] [--db-fields VOLCADO.json]

`--db-fields` acepta la respuesta del MCP odoo-db o una lista plana
`[{"model": ..., "names": "campo1,campo2"}]`. Sale con código 1 si hay problemas.
"""
import argparse
import ast
import json
import os
import re
import sys
from pathlib import Path

REF_RE = re.compile(r"[A-Za-z0-9_./…-]+\.(?:py|xml|csv|js|scss|md|sh|yml|conf|service|rules):\d+(?:-\d+)?")
SKIP_DIRS = {"_legacy", "__pycache__", ".git", "reference", "node_modules", ".omp"}
BASES = ("extra-addons", "scripts", "config", "docs", ".")


def iter_files(root):
    for base in BASES:
        path = root / base
        if not path.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(path):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            rel = Path(dirpath).relative_to(root)
            for name in filenames:
                yield rel / name


def doc_files(root):
    docs = list((root / "docs").glob("*.md")) + list((root / "docs" / "modulos").glob("*.md"))
    docs = [d.relative_to(root) for d in docs]
    # pos-invariantes.md es el catálogo operativo heredado, no un doc derivado.
    return [d for d in docs if d.name != "pos-invariantes.md"]


def candidates(path, files, by_rel):
    if path.startswith("…/"):
        return [p for p in files if str(p).endswith(path[2:])]
    literal = Path(path)
    if literal.is_file():
        return [literal]
    found = [p for p in files if str(p).endswith("/" + path)]
    if not found and "/" in path:
        concern, rest = path.split("/", 1)
        mapped = f"extra-addons/la_recaida_{concern}/{rest}"
        if mapped in by_rel:
            found = [by_rel[mapped]]
    return found


def resolve(path, module, files, by_rel):
    found = candidates(path, files, by_rel)
    if module:
        scoped = [p for p in found if p.parts[0] == "extra-addons" and p.parts[1] == module]
        if scoped:
            return scoped
    return found


def check_references(root, files):
    problems, checked, line_cache = [], 0, {}
    by_rel = {str(p): p for p in files}

    def lines_of(p):
        if p not in line_cache:
            line_cache[p] = p.read_text(errors="replace").count("\n") + 1
        return line_cache[p]

    for doc in doc_files(root):
        module = doc.stem if doc.parent.name == "modulos" else None
        for match in REF_RE.finditer(doc.read_text()):
            ref = match.group(0)
            path, _, rng = ref.rpartition(":")
            start, _, end = rng.partition("-")
            found = resolve(path, module, files, by_rel)
            if len(found) != 1:
                problems.append(f"{doc}: {ref} -> {len(found)} candidatos")
                continue
            total = lines_of(found[0])
            if int(end or start) > total:
                problems.append(f"{doc}: {ref} excede {total} líneas")
            checked += 1
    return checked, problems


def check_coverage(root):
    modules = sorted(p.name for p in (root / "extra-addons").glob("la_recaida_*"))
    fiches = {p.stem for p in (root / "docs" / "modulos").glob("la_recaida_*.md")}
    missing = set(modules) - fiches
    return len(fiches), len(modules), [f"sin ficha: {sorted(missing)}"] if missing else []


def declared_models(root):
    declared, own = {}, set()
    for src in (root / "extra-addons").glob("la_recaida_*/models/*.py"):
        for node in ast.walk(ast.parse(src.read_text())):
            if not isinstance(node, ast.ClassDef):
                continue
            names, fields = [], []
            for stmt in node.body:
                if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
                    continue
                target, value = stmt.targets[0], stmt.value
                if not isinstance(target, ast.Name):
                    continue
                if target.id == "_name" and isinstance(value, ast.Constant):
                    names.append(value.value)
                    own.add(value.value)
                elif target.id == "_inherit":
                    if isinstance(value, ast.Constant):
                        names.append(value.value)
                    elif isinstance(value, (ast.List, ast.Tuple)):
                        names += [e.value for e in value.elts if isinstance(e, ast.Constant)]
                elif (
                    isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Attribute)
                    and isinstance(value.func.value, ast.Name)
                    and value.func.value.id == "fields"
                ):
                    fields.append(target.id)
            for name in names:
                declared.setdefault(name, set()).update(fields)
    return declared, own


def check_db_fields(root, dump):
    payload = json.loads(Path(dump).read_text())
    rows = payload
    if isinstance(payload, dict):
        rows = payload["data"]["statements"][0]["rows"]
    db = {row["model"]: set((row.get("names") or "").split(",")) for row in rows}
    declared, own = declared_models(root)
    problems = []
    for model, expected in sorted(declared.items()):
        if model not in db:
            if model in own:
                problems.append(f"modelo propio no instalado en BD: {model}")
            continue
        missing = expected - db[model]
        if missing:
            problems.append(f"{model}: campos no encontrados en BD: {sorted(missing)}")
    return len(declared), problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=Path(__file__).resolve().parent.parent, type=Path)
    parser.add_argument("--db-fields", help="Volcado JSON de ir_model_fields para contrastar modelos")
    args = parser.parse_args()
    root = args.root.resolve()
    os.chdir(root)

    files = sorted(set(iter_files(root)))
    checked, problems = check_references(root, files)
    fiches, modules, coverage_problems = check_coverage(root)
    problems += coverage_problems
    summary = f"referencias: {checked} | fichas: {fiches}/{modules}"
    if args.db_fields:
        models, db_problems = check_db_fields(root, args.db_fields)
        problems += db_problems
        summary += f" | modelos vs BD: {models}"

    print(summary)
    if problems:
        print(f"\nPROBLEMAS ({len(problems)}):")
        for problem in problems:
            print(" -", problem)
        return 1
    print("TODO VERDE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
