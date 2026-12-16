"""Server-only values used to mark internal POS operations.

The client controls the JSON-RPC context. A boolean flag in that context is
therefore not a trust boundary; only Python code can pass this object.
"""

_LR_SKIP_CAPACITY = object()


def lr_skip_capacity_context(**extra_context):
    """Contexto público para operaciones internas que omiten capacidades."""
    context = dict(extra_context)
    context["lr_skip_capacity_check"] = _LR_SKIP_CAPACITY
    return context


def lr_is_skip_capacity(context):
    """True solo si el contexto trae el centinela interno de servidor."""
    return context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY
