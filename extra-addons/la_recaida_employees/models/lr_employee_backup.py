import json

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .hr_employee_roles import CAPABILITY_FIELDS, ROLE_FIELDS

CAPABILITY_RPC_FIELDS = (*CAPABILITY_FIELDS, "lr_discount_limit_pct")
MAX_BACKUP_BYTES = 8_000_000


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    @api.model
    def lr_employee_export(self, config_id):
        """Export employees and shifts; PINs must be assigned again after restore."""
        self._lr_check_manager()
        config = self.env["pos.config"]._lr_pos_config(config_id)
        employees = self.sudo().search(
            [("company_id", "in", (config.company_id.id, False))],
            order="name, id",
        )
        roles = self._lr_role_map(config, employees)
        capability_rows = {
            row["id"]: {field: row[field] for field in CAPABILITY_RPC_FIELDS}
            for row in employees.sudo().read(list(CAPABILITY_RPC_FIELDS), load=False)
        }
        employee_rows = []
        for employee in employees:
            employee_rows.append(
                {
                    "name": employee.name,
                    "work_phone": employee.work_phone or "",
                    "work_email": employee.work_email or "",
                    "job": employee.job_id.name or "",
                    "department": employee.department_id.name or "",
                    "barcode": employee.barcode or "",
                    "lr_emergency_contact_name": employee.lr_emergency_contact_name or "",
                    "lr_emergency_contact_phone": employee.lr_emergency_contact_phone or "",
                    "active": employee.active,
                    "role": roles.get(employee.id, "none"),
                    "capabilities": capability_rows.get(employee.id, {}),
                }
            )
        shifts = self.env["lr.turno.asignado"].sudo().search(
            [("company_id", "=", config.company_id.id)],
            order="check_in_planned, id",
        )
        return json.dumps(
            {
                "format": "la_recaida_employees.v1",
                "pos_config_id": config.id,
                "hr.employee": employee_rows,
                "lr.turno.asignado": [
                    {
                        "employee": shift.employee_id.name,
                        "check_in_planned": fields.Datetime.to_string(shift.check_in_planned),
                        "check_out_planned": fields.Datetime.to_string(shift.check_out_planned),
                        "state": shift.state,
                        "employee_confirmed": shift.employee_confirmed,
                        "note": shift.note or "",
                        "active": shift.active,
                    }
                    for shift in shifts
                ],
            },
            ensure_ascii=False,
            indent=2,
        )

    @api.model
    def lr_employee_import(self, config_id, raw):
        self._lr_check_manager()
        config = self.env["pos.config"]._lr_pos_config(config_id)
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > MAX_BACKUP_BYTES:
            raise UserError(self.env._("El archivo es demasiado grande o no es válido."))
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise UserError(self.env._("El archivo no es un JSON válido.")) from exc
        if (
            not isinstance(payload, dict)
            or payload.get("format") != "la_recaida_employees.v1"
            or not isinstance(payload.get("hr.employee"), list)
            or not isinstance(payload.get("lr.turno.asignado"), list)
        ):
            raise UserError(self.env._("Formato de archivo no reconocido."))

        employee_by_name = {}
        created = updated = 0
        for row in payload["hr.employee"]:
            if not isinstance(row, dict) or not isinstance(row.get("name"), str):
                raise UserError(self.env._("El archivo contiene un empleado inválido."))
            name = row["name"].strip()
            employee = self.sudo().search(
                [
                    ("name", "=", name),
                    ("company_id", "in", (config.company_id.id, False)),
                ],
                order="company_id desc, id",
                limit=1,
            )
            values = {
                key: row[key]
                for key in (
                    "name", "work_phone", "work_email", "barcode",
                    "lr_emergency_contact_name", "lr_emergency_contact_phone",
                )
                if key in row
            }
            for source, field, model in (
                ("job", "job_id", "hr.job"),
                ("department", "department_id", "hr.department"),
            ):
                if source in row:
                    related = self.env[model].sudo().search(
                        [
                            ("name", "=", row[source] or ""),
                            ("company_id", "in", (config.company_id.id, False)),
                        ],
                        limit=1,
                    )
                    values[field] = related.id or False
            clean = self._lr_clean_employee_vals(config, values, employee)
            if "active" in row:
                if type(row["active"]) is not bool:
                    raise UserError(self.env._("El archivo contiene un empleado inválido."))
                clean["active"] = row["active"]
            if employee:
                employee.sudo().write(clean)
                updated += 1
            else:
                employee = self.sudo().create(
                    {**clean, "company_id": config.company_id.id}
                )
                created += 1
            role = row.get("role", "none")
            if role not in (*ROLE_FIELDS, "none"):
                raise UserError(self.env._("El archivo contiene un rol inválido."))
            if employee.active:
                self._lr_apply_pos_role(config, employee, role)
            caps = row.get("capabilities", {})
            if not isinstance(caps, dict) or any(
                key not in CAPABILITY_RPC_FIELDS
                or (
                    type(value) is not bool
                    and not (
                        key == "lr_discount_limit_pct"
                        and isinstance(value, (int, float))
                        and not isinstance(value, bool)
                    )
                )
                for key, value in caps.items()
            ):
                raise UserError(self.env._("El archivo contiene capacidades inválidas."))
            employee.sudo().write(caps)
            employee_by_name[name] = employee

        shifts_imported = shifts_skipped = 0
        Turno = self.env["lr.turno.asignado"]
        for row in payload["lr.turno.asignado"]:
            if not isinstance(row, dict) or row.get("state") not in ("draft", "published"):
                shifts_skipped += 1
                continue
            employee = employee_by_name.get(row.get("employee")) or self.sudo().search(
                [
                    ("name", "=", row.get("employee")),
                    ("company_id", "in", (config.company_id.id, False)),
                ],
                limit=1,
            )
            try:
                start = fields.Datetime.to_datetime(row.get("check_in_planned"))
                end = fields.Datetime.to_datetime(row.get("check_out_planned"))
                if not employee or not start or not end:
                    shifts_skipped += 1
                    continue
                if Turno.sudo().search_count(
                    [
                        ("employee_id", "=", employee.id),
                        ("config_id", "=", config.id),
                        ("check_in_planned", "=", start),
                    ]
                ):
                    continue
                with self.env.cr.savepoint():
                    Turno.sudo().create(
                        {
                            "employee_id": employee.id,
                            "config_id": config.id,
                            "company_id": config.company_id.id,
                            "check_in_planned": start,
                            "check_out_planned": end,
                            "state": row["state"],
                            "employee_confirmed": bool(row.get("employee_confirmed")),
                            "note": row.get("note") or "",
                            "active": bool(row.get("active", True)),
                        }
                    )
                shifts_imported += 1
            except ValidationError:
                shifts_skipped += 1
        return {
            "empleados_creados": created,
            "empleados_actualizados": updated,
            "turnos_importados": shifts_imported,
            "turnos_omitidos": shifts_skipped,
        }
