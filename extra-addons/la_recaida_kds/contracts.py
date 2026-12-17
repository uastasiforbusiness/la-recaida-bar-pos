from odoo.addons.la_recaida_base.contracts.context import (
    lr_internal_context,
    lr_is_internal,
)


def lr_kds_context(**extra_context) -> dict:
    """Marca una escritura interna autorizada por el flujo KDS."""
    return lr_internal_context("kds", **extra_context)


def lr_is_kds_context(context) -> bool:
    """Comprueba un contexto interno del KDS."""
    return lr_is_internal(context, "kds")
