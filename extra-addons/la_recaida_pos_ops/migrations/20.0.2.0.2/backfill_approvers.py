import re

from odoo import SUPERUSER_ID, api

REQUESTER_RE = re.compile(r"solicitante=(\d+)")
APPROVER_RE = re.compile(r"aprobador=(\d+)")


def migrate(cr, version):
    """Rellena solicitante/aprobador desde el payload de operaciones viejas.

    Antes de estos campos, `lr.pos.operation` solo guardaba los IDs dentro del
    texto `solicitante=<id>:<nombre>; aprobador=<id>:<nombre>`. El reporte de
    aprobaciones no debe empezar vacío al actualizar el módulo.
    """
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    operations = env["lr.pos.operation"].search(
        [("payload", "ilike", "aprobador=")]
    )
    employees = env["hr.employee"]
    for operation in operations:
        vals = {}
        requester_match = REQUESTER_RE.search(operation.payload or "")
        approver_match = APPROVER_RE.search(operation.payload or "")
        if requester_match:
            requester = employees.browse(int(requester_match.group(1))).exists()
            if requester:
                vals["requester_id"] = requester.id
        if approver_match:
            approver = employees.browse(int(approver_match.group(1))).exists()
            if approver:
                vals["approver_id"] = approver.id
        if vals:
            operation.write(vals)
