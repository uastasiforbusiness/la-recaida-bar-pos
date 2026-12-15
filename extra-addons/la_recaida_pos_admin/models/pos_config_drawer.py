from odoo import models


class PosConfig(models.Model):
    _inherit = "pos.config"

    def _lr_close_checklist(self, config, session):
        """Pendientes al cierre de turno: solo avisan, no bloquean (salvo borradores)."""
        if not session:
            return [
                {
                    "key": "session",
                    "label": "Sesion abierta",
                    "severity": "error",
                    "count": 1,
                    "detail": "Sin sesion abierta",
                    "ok": False,
                }
            ]
        items = []

        def add(key, label, severity, count, detail=""):
            items.append(
                {
                    "key": key,
                    "label": label,
                    "severity": severity,
                    "count": count,
                    "detail": detail,
                    "ok": not count,
                }
            )

        drafts = self.env["pos.order"].search_count(
            [("session_id", "=", session.id), ("state", "=", "draft")]
        )
        add(
            "draft_orders",
            "Cuentas en borrador",
            "error",
            drafts,
            "El nucleo bloquea el cierre con borradores" if drafts else "",
        )
        drawer = self._lr_drawer_data(session)
        add(
            "drawer",
            "Gaveta por contar",
            "warning",
            1 if drawer else 0,
            (
                "%s (%s)"
                % (
                    drawer.get("employee_name", ""),
                    "Abierta" if drawer.get("state") == "open" else "Por contar",
                )
                if drawer
                else ""
            ),
        )
        logged_ids = session.sudo().logged_employee_ids.ids
        attendances = self.env["hr.attendance"].sudo().search(
            [
                ("employee_id", "in", logged_ids),
                ("check_out", "=", False),
            ]
        )
        add(
            "clocked_in",
            "Empleados sin registrar salida",
            "warning",
            len(attendances),
            ", ".join(attendances.employee_id.mapped("name")[:5]),
        )
        tipped = self.env["pos.order"].search_count(
            [
                ("session_id", "=", session.id),
                ("state", "=", "paid"),
                ("tip_amount", ">", 0),
            ]
        )
        add("tipped_paid", "Propinas por liquidar", "warning", tipped)
        paid = self.env["pos.order"].search_count(
            [("session_id", "=", session.id), ("state", "=", "paid")]
        )
        add(
            "paid_pending",
            "Pagadas por cerrarse con la sesion",
            "info",
            paid,
            "Se cierran al cerrar la sesion" if paid else "",
        )
        if session.state == "closed":
            required = config.lr_drawer_deposit_required
            add(
                "deposit",
                "Deposito al banco",
                "warning" if required else "info",
                1 if required and not session.lr_deposit_registered else 0,
                ""
                if session.lr_deposit_registered
                else ("Registralo en Reportes" if required else "No requerido"),
            )
        else:
            add(
                "deposit",
                "Deposito al banco",
                "warning",
                0,
                "Se registra al cerrar la sesion",
            )
        return items


