import base64
import json
from typing import Any

from odoo import Command, api, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.binary import BinaryBytes

from odoo.addons.la_recaida_pos_config.models.res_config_settings import (
    lr_check_params_by_key,
)


class PosConfig(models.Model):
    _inherit = "pos.config"

    # ------------------------------------------------------------------
    # Configuración completa
    # ------------------------------------------------------------------
    @api.model
    def _lr_config_selection(self, field_name):
        field = self.env["pos.config"]._fields[field_name]
        selection = field.selection
        if callable(selection):
            selection = selection(self.env["pos.config"])
        labels = {
            "session_closing_mode": {"daily": "Diario", "closing": "Al cierre"},
            "iface_tax_included": {
                "total": "Precio con impuestos",
            },
            "lr_theme": {"dark": "Oscuro", "light": "Claro"},
            "lr_floor_view": {
                "kanban": "Tarjetas (Kanban)",
                "grid": "Cuadrícula",
            },
        }
        options = [
            {
                "value": value,
                "label": labels.get(field_name, {}).get(value, label),
            }
            for value, label in (selection or [])
        ]
        if field_name == "iface_tax_included":
            options = [item for item in options if item["value"] == "total"]
        return options

    @api.model
    def lr_config_data(self, config_id):
        self._lr_admin_require_viewer()
        config = self._lr_admin_config(config_id)
        employees = (
            self.env["hr.employee"]
            .sudo()
            .search_read(
                [
                    ("company_id", "in", (config.company_id.id, False)),
                    ("active", "=", True),
                ],
                ["name"],
                order="name, id",
                limit=300,
            )
        )
        return {
            "values": {
                "name": config.name,
                "customer_display_url": f"/lr/customer-display/{config.id}/{config.access_token}",
                "session_closing_mode": config.session_closing_mode,
                "session_closing_daily_hour": config.session_closing_daily_hour,
                "lr_cash_float_amount": config.lr_cash_float_amount,
                "lr_drawer_require_note": config.lr_drawer_require_note,
                "lr_drawer_deposit_required": config.lr_drawer_deposit_required,
                "lr_drawer_block_clocked_in": config.lr_drawer_block_clocked_in,
                "lr_require_open_drawer": config.lr_require_open_drawer,
                "iface_tax_included": config.iface_tax_included,
                "restrict_price_control": config.restrict_price_control,
                "limit_categories": config.limit_categories,
                "iface_print_auto": config.iface_print_auto,
                "iface_printbill": config.iface_printbill,
                "use_download_invoice": config.use_download_invoice,
                "show_product_images": config.show_product_images,
                "iface_big_scrollbars": config.iface_big_scrollbars,
                "receipt_header": config.receipt_header or "",
                "receipt_footer": config.receipt_footer or "",
                "use_header_or_footer": config.use_header_or_footer,
                "use_custom_receipt_info": config.use_custom_receipt_info,
                "custom_phone": config.custom_phone or "",
                "custom_email": config.custom_email or "",
                "custom_website": config.custom_website or "",
                "custom_receipt_address": config.custom_receipt_address or "",
                "custom_logo": base64.b64encode(config.custom_logo).decode()
                if config.custom_logo
                else False,
                "basic_receipt": config.basic_receipt,
                "company_phone": config.company_id.phone or "",
                "company_email": config.company_id.email or "",
                "company_website": config.company_id.website or "",
                "company_address": config.company_id.partner_id.contact_address or "",
                "module_pos_hr": config.module_pos_hr,
                "use_pricelist": config.use_pricelist,
                "pricelist_id": config.pricelist_id.id or False,
                "iface_tipproduct": config.iface_tipproduct,
                "tip_product_id": config.tip_product_id.id or False,
                "set_tip_after_payment": config.set_tip_after_payment,
                "lr_theme": config.lr_theme,
                "lr_floor_view": config.lr_floor_view,
                "journal_id": config.journal_id.id or False,
                "closing_journal_id": config.closing_journal_id.id or False,
                "payment_method_ids": config.payment_method_ids.ids,
                "floor_ids": config.floor_ids.ids,
                "manager_employee_ids": config.manager_employee_ids.ids,
                "cashier_employee_ids": config.cashier_employee_ids.ids,
                "supervised_employee_ids": config.supervised_employee_ids.ids,
                "restrictive_employee_ids": config.restrictive_employee_ids.ids,
            },
            "selections": {
                "session_closing_mode": self._lr_config_selection("session_closing_mode"),
                "iface_tax_included": self._lr_config_selection("iface_tax_included"),
                "lr_theme": self._lr_config_selection("lr_theme"),
                "lr_floor_view": self._lr_config_selection("lr_floor_view"),
            },
            "options": {
                "payment_methods": self.env["pos.payment.method"].search_read(
                    [
                        ("active", "=", True),
                        ("company_id", "in", (config.company_id.id, False)),
                    ],
                    ["name"],
                    order="name, id",
                ),
                "journals": self.env["account.journal"].search_read(
                    [("company_id", "=", config.company_id.id), ("type", "in", ("sale", "cash", "bank"))],
                    ["name", "code"],
                    order="code, id",
                ),
                "pricelists": self.env["product.pricelist"].search_read(
                    [("company_id", "in", (config.company_id.id, False))],
                    ["name"],
                    order="name, id",
                ),
                "tip_products": self.env["product.product"].search_read(
                    [
                        ("active", "=", True),
                        ("sale_ok", "=", True),
                        ("company_id", "in", (config.company_id.id, False)),
                    ],
                    ["name"],
                    order="name, id",
                    limit=300,
                ),
                "floors": self.env["restaurant.floor"].search_read(
                    [("active", "=", True)], ["name"], order="sequence, id"
                ),
                "employees": employees,
            },
            "checklist": self._lr_admin_checklist(config),
            "can_edit": self._lr_admin_is_manager(),
            # El core (`_check_header_footer`) solo deja header/footer a
            # administradores, no a encargados POS: la UI lo refleja.
            "can_edit_header_footer": self.env.is_admin(),
        }

    @api.model
    def _lr_config_ids(self, value):
        if value in (None, False):
            return []
        if not isinstance(value, (list, tuple)):
            raise UserError(self.env._("La selección no es válida."))
        ids = []
        for item in value:
            try:
                ids.append(int(item))
            except (TypeError, ValueError):
                raise UserError(self.env._("La selección no es válida."))
        return sorted(set(ids))

    @api.model
    def lr_config_save(self, config_id, vals):
        self._lr_admin_require_manager()
        if not isinstance(vals, dict):
            raise UserError(self.env._("La configuración no es válida."))
        config = self._lr_admin_config(config_id)
        clean: dict[str, Any] = {}

        selections = {
            "session_closing_mode": ("daily", "closing"),
            "iface_tax_included": ("total",),
            "lr_theme": ("dark", "light"),
            "lr_floor_view": ("kanban", "grid"),
        }
        for field_name, allowed in selections.items():
            if field_name not in vals:
                continue
            value = vals.get(field_name)
            if value not in allowed:
                raise UserError(
                    self.env._("Valor inválido para %s.", field_name)
                )
            clean[field_name] = value

        if "session_closing_daily_hour" in vals:
            try:
                hour = float(vals.get("session_closing_daily_hour") or 0.0)
            except (TypeError, ValueError):
                raise UserError(self.env._("La hora de cierre no es válida."))
            if not 0 <= hour <= 24:
                raise UserError(self.env._("La hora de cierre debe estar entre 0 y 24."))
            clean["session_closing_daily_hour"] = hour

        for field_name in (
            "restrict_price_control",
            "limit_categories",
            "iface_print_auto",
            "iface_printbill",
            "use_download_invoice",
            "show_product_images",
            "iface_big_scrollbars",
            "module_pos_hr",
            "use_pricelist",
            "iface_tipproduct",
            "set_tip_after_payment",
            "lr_drawer_require_note",
            "lr_drawer_deposit_required",
            "lr_drawer_block_clocked_in",
            "lr_require_open_drawer",
            "use_header_or_footer",
            "use_custom_receipt_info",
            "basic_receipt",
        ):
            if field_name in vals:
                clean[field_name] = bool(vals.get(field_name))

        if "lr_cash_float_amount" in vals:
            try:
                float_amount = float(vals.get("lr_cash_float_amount") or 0.0)
            except (TypeError, ValueError):
                raise UserError(self.env._("El fondo de gaveta no es válido."))
            if float_amount < 0:
                raise UserError(self.env._("El fondo de gaveta no puede ser negativo."))
            clean["lr_cash_float_amount"] = config.currency_id.round(float_amount)

        for field_name in (
            "receipt_header",
            "receipt_footer",
            "custom_phone",
            "custom_email",
            "custom_website",
            "custom_receipt_address",
        ):
            if field_name in vals:
                limit = 4000 if field_name.startswith("receipt_") else 128
                clean[field_name] = str(vals.get(field_name) or "")[:limit]

        # Logo del ticket: llega como data URL del navegador y se guarda
        # en el campo Imagen del core (`custom_logo`), sin archivos aparte.
        if "custom_logo" in vals:
            raw_logo = str(vals.get("custom_logo") or "")
            if raw_logo.startswith("data:"):
                raw_logo = raw_logo.partition(",")[2]
            raw_logo = raw_logo.strip()
            if not raw_logo:
                clean["custom_logo"] = False
                clean["custom_logo_name"] = False
            else:
                try:
                    decoded = base64.b64decode(raw_logo, validate=True)
                except ValueError as exc:
                    raise UserError(
                        self.env._("El logo no es una imagen válida.")
                    ) from exc
                if not decoded:
                    raise UserError(
                        self.env._("El logo no es una imagen válida.")
                    )
                if len(decoded) > 2 * 1024 * 1024:
                    raise UserError(
                        self.env._("El logo no puede pesar más de 2 MB.")
                    )
                clean["custom_logo"] = raw_logo
                clean["custom_logo_name"] = str(
                    vals.get("custom_logo_name") or "logo-ticket.png"
                )[:64]

        for field_name, model_name in (
            ("journal_id", "account.journal"),
            ("closing_journal_id", "account.journal"),
            ("pricelist_id", "product.pricelist"),
            ("tip_product_id", "product.product"),
        ):
            if field_name not in vals:
                continue
            value = vals.get(field_name)
            if value in (False, None, "", 0, "0"):
                clean[field_name] = False
                continue
            try:
                record = self.env[model_name].browse(int(value)).exists()
            except (TypeError, ValueError):
                record = self.env[model_name]
            if not record:
                raise UserError(self.env._("La opción seleccionada no existe."))
            if model_name == "account.journal":
                if record.company_id != config.company_id:
                    raise AccessError(
                        self.env._("El diario pertenece a otra compañía.")
                    )
            elif record.company_id and record.company_id != config.company_id:
                raise AccessError(
                    self.env._("La opción seleccionada pertenece a otra compañía.")
                )
            clean[field_name] = record.id

        for field_name, model_name in (
            ("payment_method_ids", "pos.payment.method"),
            ("floor_ids", "restaurant.floor"),
        ):
            if field_name not in vals:
                continue
            ids = self._lr_config_ids(vals.get(field_name))
            records = self.env[model_name].browse(ids).exists()
            if len(records) != len(ids):
                raise UserError(self.env._("Una opción seleccionada no existe."))
            if "company_id" in records._fields:
                bad = records.filtered(
                    lambda rec: rec.company_id
                    and rec.company_id != config.company_id
                )
                if bad:
                    raise AccessError(
                        self.env._("Una opción seleccionada pertenece a otra compañía.")
                    )
            clean[field_name] = ids

        # Las listas de rol las escribe solo employees (autoridad unica,
        # preserva capacidades). Aqui se delega en vez de escribir pos.config.
        role_map = {
            "manager_employee_ids": "manager",
            "cashier_employee_ids": "cashier",
            "supervised_employee_ids": "supervised",
            "restrictive_employee_ids": "restrictive",
        }
        employee_model = self.env["hr.employee"]
        for field_name, role in role_map.items():
            if field_name not in vals:
                continue
            new_ids = set(self._lr_config_ids(vals.get(field_name)))
            old_ids = set(config[field_name].ids)
            for employee_id in new_ids - old_ids:
                employee = employee_model.browse(employee_id).exists()
                if employee:
                    employee_model.lr_pos_employee_save(
                        config.id, employee.id, {"name": employee.name, "role": role}
                    )
            for employee_id in old_ids - new_ids:
                employee = employee_model.browse(employee_id).exists()
                if employee:
                    employee_model._lr_remove_pos_roles(config, employee)

        m2m_fields = {
            "payment_method_ids",
            "floor_ids",
        }
        write_vals: dict[str, Any] = {}
        for field_name, value in clean.items():
            if field_name in m2m_fields:
                new_ids = sorted(value)
                if new_ids != sorted(config[field_name].ids):
                    write_vals[field_name] = Command.set(new_ids)
            else:
                current = config[field_name]
                if hasattr(current, "id"):
                    current = current.id
                # Los campos Image leen un valor binario perezoso: se compara
                # en base64 para no reescribir el logo en cada guardado.
                elif hasattr(current, "to_base64"):
                    current = current.to_base64() if current else False
                # False y "" son el mismo vacio en textos/banderas: sin
                # esto, un roundtrip sin cambios escribiria el header.
                if current != value and (current or value):
                    write_vals[field_name] = value
        # Un encargado POS que no es administrador del sistema no puede
        # tocar header/footer (guard del core): rechazar claro y sin
        # aplicar el resto del guardado, en vez del AccessError tardio.
        if {"use_header_or_footer", "receipt_header", "receipt_footer"} & (
            write_vals.keys()
        ) and not self.env.is_admin():
            raise UserError(
                self.env._(
                    "Solo un administrador puede editar el encabezado y el pie del ticket."
                )
            )
        if write_vals:
            config.write(write_vals)

        checklist = vals.get("checklist")
        if isinstance(checklist, dict):
            params = self.env["ir.config_parameter"].sudo()
            for key, param in lr_check_params_by_key().items():
                if key in checklist:
                    params.set_bool(f"{param}.{config.id}", bool(checklist[key]))
        return True

    @api.model
    def lr_config_export(self, config_id):
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        settings = self.env["res.config.settings"].new({"pos_config_id": config.id})
        payload = settings.lr_build_config_payload()
        return json.dumps(payload, ensure_ascii=False, indent=2)

    @api.model
    def lr_config_import(self, config_id, payload):
        self._lr_admin_require_manager()
        config = self._lr_admin_config(config_id)
        if not isinstance(payload, str):
            raise UserError(self.env._("El archivo no es válido."))
        raw = payload.encode("utf-8")
        if len(raw) > 8_000_000:
            raise UserError(self.env._("El archivo es demasiado grande."))
        try:
            data = json.loads(payload)
        except (UnicodeDecodeError, ValueError) as exc:
            raise UserError(self.env._("El archivo no es un JSON válido: %s", exc)) from exc
        if not isinstance(data, dict) or data.get("format") != "la_recaida_pos_config.v1":
            raise UserError(self.env._("Formato de archivo no reconocido."))
        config_data = data.get("pos.config") or {}
        if config_data.get("id") != config.id:
            raise UserError(self.env._("El archivo pertenece a otro punto de venta."))
        wizard = self.env["lr.config.import"].create(
            {"data": BinaryBytes(raw, filename="la_recaida_pos_config.json")}
        )
        wizard.action_import()
        return True
