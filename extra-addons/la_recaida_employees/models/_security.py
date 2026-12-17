"""Compatibility wrappers for the public employee contracts."""

from odoo.addons.la_recaida_employees.contracts import (
    lr_capacity_context,
    lr_is_capacity_context,
)


# The old internal models still read this key during Phase 1.  The value is
# extracted from the public contract, so compatibility does not create a
# second sentinel.
_LR_SKIP_CAPACITY = lr_capacity_context()["lr_internal_capacity"]


def lr_skip_capacity_context(**extra_context) -> dict:
    context = lr_capacity_context(**extra_context)
    context["lr_skip_capacity_check"] = _LR_SKIP_CAPACITY
    return context


def lr_is_skip_capacity(context) -> bool:
    return lr_is_capacity_context(context) or (
        context.get("lr_skip_capacity_check") is _LR_SKIP_CAPACITY
    )
