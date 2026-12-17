import base64
import csv
import hashlib
import io
import json
import zipfile
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.binary import BinaryBytes

from odoo.addons.la_recaida_base.models.lr_dates import lr_day_bounds

from .lr_audit_event import GENESIS_HASH

LR_PACK_PROTECTED_FIELDS = frozenset(
    {
        "state",
        "event_count",
        "head_hash",
        "zip_file",
        "sha256",
        "generated_by_id",
        "generated_at",
        "verified_at",
    }
)


class LrAuditPack(models.Model):
    _name = "lr.audit.pack"
    _description = "Paquete de evidencia de auditoría"
    _order = "create_date desc, id desc"

    name = fields.Char(
        required=True,
        readonly=True,
        default=lambda self: self.env["ir.sequence"].next_by_code("lr.audit.pack")
        or "/",
    )
    date_from = fields.Date(required=True, default=lambda self: fields.Date.context_today(self))
    date_to = fields.Date(required=True, default=lambda self: fields.Date.context_today(self))
    config_id = fields.Many2one(
        "pos.config", string="Punto de venta", help="Vacío: todos los POS de la compañía."
    )
    state = fields.Selection(
        [
            ("draft", "Borrador"),
            ("generated", "Generado"),
            ("verified", "Verificado"),
            ("failed", "No cuadra"),
        ],
        default="draft",
        required=True,
        readonly=True,
    )
    event_count = fields.Integer(readonly=True)
    head_hash = fields.Char(readonly=True, size=64)
    zip_file = fields.Binary(string="Paquete ZIP", readonly=True, attachment=True)
    sha256 = fields.Char(string="SHA-256 del ZIP", readonly=True, size=64)
    generated_by_id = fields.Many2one("res.users", readonly=True)
    generated_at = fields.Datetime(readonly=True)
    verified_at = fields.Datetime(readonly=True)
    note = fields.Text()
    company_id = fields.Many2one(
        "res.company", default=lambda self: self.env.company, required=True, index=True
    )

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                if LR_PACK_PROTECTED_FIELDS & set(vals):
                    raise AccessError(
                        self.env._(
                            "El estado y la evidencia de un paquete solo los "
                            "genera el servidor."
                        )
                    )
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su and LR_PACK_PROTECTED_FIELDS & set(vals):
            raise AccessError(
                self.env._(
                    "El estado y la evidencia de un paquete solo los "
                    "gestiona el servidor."
                )
            )
        return super().write(vals)

    def _lr_domain(self):
        self.ensure_one()
        date_from, date_to = lr_day_bounds(
            self.env.user.tz, self.date_from, self.date_to + timedelta(days=1)
        )
        domain = [
            ("company_id", "=", self.company_id.id),
            ("occurred_at", ">=", date_from),
            ("occurred_at", "<", date_to),
        ]
        if self.config_id:
            domain.append(("config_id", "=", self.config_id.id))
        return domain

    def _lr_zip_ok(self, verification):
        """Comprueba que el ZIP guardado sigue intacto y cuadra con la cadena."""
        self.ensure_one()
        if not self.zip_file:
            return False
        raw = self.zip_file
        if isinstance(raw, str):
            raw = base64.b64decode(raw)
        if self.sha256 and hashlib.sha256(raw).hexdigest() != self.sha256:
            return False
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as bundle:
                names = bundle.namelist()
                if "eventos.csv" not in names or "manifiesto.json" not in names:
                    return False
                manifest = json.loads(
                    bundle.read("manifiesto.json").decode("utf-8")
                )
        except (zipfile.BadZipFile, KeyError, ValueError, UnicodeError):
            return False
        return bool(
            manifest.get("chain_ok")
            and manifest.get("events") == verification["count"]
            and manifest.get("head_hash") == verification["head_hash"]
        )

    @staticmethod
    def _lr_csv_cell(value):
        if isinstance(value, str) and value and value[0] in "=+-@":
            return "'" + value
        return value

    def action_generate(self):
        for pack in self:
            if pack.date_to < pack.date_from:
                raise UserError(self.env._("La fecha final no puede ser anterior a la inicial."))
            events = self.env["lr.audit.event"].sudo().search(pack._lr_domain(), order="id asc")
            verification = self.env["lr.audit.event"]._lr_verify(pack._lr_domain())
            buffer = io.BytesIO()
            output = io.StringIO()
            writer = csv.writer(output, delimiter=";", lineterminator="\n")
            writer.writerow(
                [
                    "Evento",
                    "Fecha",
                    "Tipo",
                    "Severidad",
                    "Usuario",
                    "Empleado",
                    "Autorizado por",
                    "Cuenta",
                    "Motivo",
                    "Nota",
                    "Importe",
                    "Moneda",
                    "Cumple",
                    "Hash previo",
                    "Hash",
                ]
            )
            for event in events:
                writer.writerow(
                    [
                        pack._lr_csv_cell(event.name),
                        fields.Datetime.to_string(event.occurred_at),
                        pack._lr_csv_cell(event.kind_id.name),
                        dict(event.kind_id._fields["severity"].selection).get(
                            event.severity, ""
                        ),
                        pack._lr_csv_cell(event.user_id.name),
                        pack._lr_csv_cell(event.employee_id.name or ""),
                        pack._lr_csv_cell(event.approver_id.name or ""),
                        pack._lr_csv_cell(event.order_id.name or ""),
                        pack._lr_csv_cell(event.reason_id.name or ""),
                        pack._lr_csv_cell((event.reason_note or "").replace("\n", " ")),
                        f"{event.amount or 0.0:.2f}",
                        event.currency_id.name or "",
                        "sí" if event.is_compliant else "no",
                        event.hash_prev or "",
                        event.hash_self or "",
                    ]
                )
            manifest = {
                "format": "la_recaida.audit.pack.v1",
                "pack": pack.name,
                "company": pack.company_id.name,
                "pos": pack.config_id.name or "Todos",
                "date_from": str(pack.date_from),
                "date_to": str(pack.date_to),
                "events": len(events),
                "chain_ok": verification["ok"],
                "head_hash": verification["head_hash"],
                "genesis": GENESIS_HASH,
                "generated_at": fields.Datetime.to_string(fields.Datetime.now()),
                "generated_by": self.env.user.name,
            }
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
                bundle.writestr("eventos.csv", output.getvalue().encode("utf-8-sig"))
                bundle.writestr(
                    "manifiesto.json",
                    json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
                )
                bundle.writestr(
                    "LEEME.txt",
                    (
                        "Paquete de evidencia de auditoría — La Recaída Bar\n\n"
                        "1. eventos.csv tiene un renglón por evento, en orden de id.\n"
                        "2. Cada renglón guarda el hash previo y el propio: la columna\n"
                        "   'Hash previo' debe coincidir con el 'Hash' del renglón anterior\n"
                        "   (el primer renglón usa 64 ceros).\n"
                        "3. manifiesto.json declara el total de eventos y la cabeza de la cadena.\n"
                        "4. Verifica el paquete en Odoo con el botón 'Verificar cadena'. Si un\n"
                        "   evento se alteró o se borró, la verificación falla y queda registrada.\n"
                    ).encode("utf-8"),
                )
            content = buffer.getvalue()
            pack.sudo().write(
                {
                    "state": "generated",
                    "event_count": len(events),
                    "head_hash": verification["head_hash"],
                    "zip_file": BinaryBytes(content),
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "generated_by_id": self.env.user.id,
                    "generated_at": fields.Datetime.now(),
                    "verified_at": False,
                }
            )
        return True

    def action_verify(self):
        for pack in self:
            if not pack.zip_file:
                raise UserError(self.env._("Genera el paquete antes de verificarlo."))
            verification = self.env["lr.audit.event"]._lr_verify(pack._lr_domain())
            zip_ok = verification["ok"] and pack._lr_zip_ok(verification)
            state = "verified" if zip_ok else "failed"
            pack.sudo().write(
                {
                    "state": state,
                    "event_count": verification["count"],
                    "head_hash": verification["head_hash"],
                    "verified_at": fields.Datetime.now(),
                }
            )
            if not zip_ok:
                if not verification["ok"]:
                    title = self.env._("La cadena no cuadra")
                    message = self.env._(
                        "Falla desde el evento id %(bad)s. No entregues este "
                        "paquete: conserva el original y revisa la base.",
                        bad=verification["first_bad_id"],
                    )
                else:
                    title = self.env._("El archivo del paquete no cuadra")
                    message = self.env._(
                        "El ZIP guardado cambió o no coincide con la cadena. "
                        "Genera un paquete nuevo y no entregues este."
                    )
                return {
                    "type": "ir.actions.client",
                    "tag": "display_notification",
                    "params": {
                        "title": title,
                        "message": message,
                        "type": "danger",
                        "sticky": True,
                    },
                }
        return True

    def action_download(self):
        self.ensure_one()
        if not self.zip_file:
            raise UserError(self.env._("El paquete no se ha generado."))
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{self._name}/{self.id}/zip_file?download=true",
            "target": "self",
        }
