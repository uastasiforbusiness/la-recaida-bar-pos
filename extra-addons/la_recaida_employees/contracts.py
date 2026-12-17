from odoo.addons.la_recaida_base.contracts.context import (
    lr_internal_context,
    lr_is_internal,
)


MSG_NO_SHIFT = (
    "No puedes tomar órdenes porque no tienes un turno iniciado. "
    "Registra tu entrada y vuelve a intentarlo."
)


def lr_capacity_context(**extra_context) -> dict:
    """Marca una operación interna que omite guards de capacidad."""
    return lr_internal_context("capacity", **extra_context)


def lr_is_capacity_context(context) -> bool:
    """Comprueba un contexto interno de capacidad."""
    return lr_is_internal(context, "capacity")
