"""Enlaza las reglas auditlog del POS a sus xmlid sin duplicar.

Cura bases donde la regla existe sin xmlid (restauradas/manual): un
`-u la_recaida_pos_admin` fallaria por auditlog_rule_model_uniq. Apto tras
el arreglo del modulo como via manual/auditable; el hook y el <function>
de datos ya aplican lo mismo en cada actualizacion.

Uso dentro de odoo shell:
    CONFIRM_DESTRUCTIVE=1 odoo shell -d odoo_pos_staging --no-http < scripts/fix_auditlog_rules.py

Solo ORM. Idempotente: correrlo dos veces no duplica ni renumera.
"""

import os
from typing import Any, cast

env = cast(Any, globals().get("env"))

if os.environ.get("CONFIRM_DESTRUCTIVE") != "1":
    raise SystemExit(
        "Define CONFIRM_DESTRUCTIVE=1 para enlazar las reglas auditlog del POS."
    )

linked, created = env["auditlog.rule"].lr_ensure_pos_audit_rules()
print(f"Reglas auditlog POS: enlazadas={linked} creadas={created}")
env.cr.commit()
