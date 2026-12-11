import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

# (xmlid, modelo tecnico, nombre visible)
AUDIT_RULES = (
    ("audit_rule_pos_config", "pos.config", "Auditoria pos.config"),
    ("audit_rule_pos_order", "pos.order", "Auditoria pos.order"),
    ("audit_rule_pos_session", "pos.session", "Auditoria pos.session"),
    ("audit_rule_hr_employee", "hr.employee", "Auditoria hr.employee"),
    ("audit_rule_kds_printer", "kds.printer", "Auditoria kds.printer"),
    ("audit_rule_lr_pos_operation", "lr.pos.operation", "Auditoria lr.pos.operation"),
    ("audit_rule_lr_reservation", "lr.table.reservation", "Auditoria lr.table.reservation"),
    ("audit_rule_lr_pos_cash_drawer", "lr.pos.cash.drawer", "Auditoria lr.pos.cash.drawer"),
)


class AuditlogRule(models.Model):
    _inherit = "auditlog.rule"

    @api.model
    def lr_ensure_pos_audit_rules(self):
        """Garantiza una regla por modelo y su xmlid, sin duplicar.

        Bases restauradas o creadas a mano pueden tener la regla sin xmlid;
        un <record> normal intentaria crear otra y viola el unico por
        modelo (auditlog_rule_model_uniq). Aqui se enlaza la existente o se
        crea la que falte. Nunca bloquea: ante error registra y continua.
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
                        "la_recaida_pos_admin: modelo %s inexistente, regla omitida",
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
                [("module", "=", "la_recaida_pos_admin"), ("name", "=", xmlid_name)],
                limit=1,
            )
            values = {
                "module": "la_recaida_pos_admin",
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
            "la_recaida_pos_admin: reglas auditlog enlazadas=%d creadas=%d",
            linked,
            created,
        )
        return (linked, created)
