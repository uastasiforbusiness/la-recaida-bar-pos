import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

AUDIT_RULES = (
    ("audit_rule_lr_recipe", "lr.recipe", "Auditoria lr.recipe"),
    ("audit_rule_lr_recipe_version", "lr.recipe.version", "Auditoria lr.recipe.version"),
    ("audit_rule_lr_waste", "lr.waste", "Auditoria lr.waste"),
    ("audit_rule_lr_inventory_count", "lr.inventory.count", "Auditoria lr.inventory.count"),
)


class AuditlogRule(models.Model):
    _inherit = "auditlog.rule"

    @api.model
    def lr_ensure_inventory_audit_rules(self):
        """Crea o enlaza las reglas de auditoría sin duplicar (I6).

        Una base restaurada puede traer la regla sin xmlid; el `<record>`
        normal violaría el único por modelo. Aquí se enlaza la existente.
        """
        linked, created = 0, 0
        Rule = self.env["auditlog.rule"]
        Data = self.env["ir.model.data"]
        for xmlid_name, model_name, label in AUDIT_RULES:
            rule = Rule.search([("model_id.model", "=", model_name)], limit=1)
            if not rule:
                model_record = self.env["ir.model"].search(
                    [("model", "=", model_name)], limit=1
                )
                if not model_record:
                    _logger.warning(
                        "la_recaida_inventory: modelo %s inexistente, regla omitida",
                        model_name,
                    )
                    continue
                rule = Rule.create(
                    {
                        "name": label,
                        "model_id": model_record.id,
                        "state": "confirmed",
                        "log_create": True,
                        "log_write": True,
                        "log_unlink": True,
                    }
                )
                created += 1
            existing = Data.search(
                [("module", "=", "la_recaida_inventory"), ("name", "=", xmlid_name)],
                limit=1,
            )
            values = {
                "module": "la_recaida_inventory",
                "name": xmlid_name,
                "model": "auditlog.rule",
                "res_id": rule.id,
                "noupdate": True,
            }
            if existing:
                if (
                    existing.res_id != rule.id
                    or existing.model != "auditlog.rule"
                    or not existing.noupdate
                ):
                    existing.write(values)
            else:
                Data.create(values)
            linked += 1
        _logger.info(
            "la_recaida_inventory: reglas auditlog enlazadas=%d creadas=%d",
            linked,
            created,
        )
        return (linked, created)
