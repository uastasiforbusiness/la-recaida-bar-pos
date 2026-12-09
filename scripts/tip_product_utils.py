"""Helpers puros para resolver la plantilla "Tips" (sin dependencia de Odoo).

Los nombres de product.template viven en JSONB traducible (por ejemplo
``{"en_US": "Tips", "es_MX": "Propinas"}``), por lo que la comparacion no puede
depender de un solo idioma: se acepta cualquier valor traducido.
"""
from typing import Any


def jsonb_names_match(names: Any, target: str) -> bool:
    """True si ``target`` coincide (sin acentos-importancia, case-insensitive)
    con alguno de los valores traducidos de ``names``.

    ``names`` puede ser un dict JSONB, un str plano (campo no traducido) o
    None. Normaliza minúsculas y colapsa espacios.
    """
    if isinstance(names, dict):
        values = names.values()
    elif isinstance(names, str):
        values = (names,)
    else:
        return False

    def norm(value: Any) -> str:
        return " ".join(str(value).lower().split())

    return norm(target) in {norm(value) for value in values}


def pick_template(candidates: list[dict[str, Any]]) -> int | None:
    """Elige la plantilla Tips entre ``candidates`` (dicts con id, active,
    default_code, names, company_id), o None si no hay candidata válida.

    Preferencia: activa > default_code 'TIPS' > nombre 'Tips' coincidente.
    Entre iguales gana la de company_id no False (específica de la empresa)
    y, a igualdad, el id menor para ser determinista.
    """
    valid = [
        c
        for c in candidates
        if c.get("id") is not None
        and c.get("active")
        and (
            str(c.get("default_code") or "").strip().upper() == "TIPS"
            or jsonb_names_match(c.get("names"), "tips")
        )
    ]
    if not valid:
        return None

    def sort_key(c: dict[str, Any]) -> tuple[int, int, int]:
        return (
            0 if c.get("company_id") else 1,
            0 if str(c.get("default_code") or "").strip().upper() == "TIPS" else 1,
            int(c["id"]),
        )

    return min(valid, key=sort_key)["id"]
