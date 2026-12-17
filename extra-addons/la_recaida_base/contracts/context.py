from __future__ import annotations

from collections.abc import Mapping


class _InternalToken:
    __slots__ = ("name",)

    def __init__(self, name: str):
        self.name = name


_TOKENS = {
    "capacity": _InternalToken("capacity"),
    "kds": _InternalToken("kds"),
    "order_structure": _InternalToken("order_structure"),
}


def lr_internal_context(kind: str, **extra_context) -> dict:
    """Construye contexto confiable para operaciones internas del servidor."""
    try:
        token = _TOKENS[kind]
    except KeyError:
        raise ValueError(f"Unknown internal context: {kind}") from None
    context = dict(extra_context)
    context[f"lr_internal_{kind}"] = token
    return context


def lr_is_internal(context: Mapping, kind: str) -> bool:
    """Comprueba un contexto interno mediante identidad, nunca mediante bool."""
    token = _TOKENS.get(kind)
    return token is not None and context.get(f"lr_internal_{kind}") is token
