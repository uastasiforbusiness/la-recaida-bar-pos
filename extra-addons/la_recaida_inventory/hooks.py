SEQUENCE_CODES = ("lr.consume.event", "lr.waste", "lr.inventory.count")


def _globalize_sequences(env):
    """Deja las secuencias del piloto sin compañía (compartidas)."""
    sequences = env["ir.sequence"].sudo().search([("code", "in", SEQUENCE_CODES)])
    sequences.filtered("company_id").write({"company_id": False})


def post_init_hook(env):
    _globalize_sequences(env)
