import hashlib
import io
import zipfile

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAuditPack(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Event = cls.env["lr.audit.event"]
        cls.today = fields.Date.context_today(cls.env.user)
        cls.Event._lr_log("void", reason_note="uno")
        cls.Event._lr_log("no_sale", reason_note="dos")

    def _pack(self):
        return self.env["lr.audit.pack"].create(
            {
                "date_from": self.today,
                "date_to": self.today,
            }
        )

    def test_pack_generate_and_verify(self):
        pack = self._pack()
        pack.action_generate()
        self.assertEqual(pack.state, "generated")
        self.assertGreaterEqual(pack.event_count, 2)
        self.assertEqual(len(pack.sha256), 64)
        self.assertEqual(len(pack.head_hash), 64)
        content = bytes(pack.zip_file)
        self.assertEqual(hashlib.sha256(content).hexdigest(), pack.sha256)
        with zipfile.ZipFile(io.BytesIO(content)) as bundle:
            self.assertIn("eventos.csv", bundle.namelist())
            self.assertIn("manifiesto.json", bundle.namelist())
            self.assertIn("LEEME.txt", bundle.namelist())
        pack.action_verify()
        self.assertEqual(pack.state, "verified")
        self.assertTrue(pack.verified_at)

    def test_pack_verify_detects_a_gap(self):
        pack = self._pack()
        pack.write({"date_from": self.today, "date_to": self.today})
        pack.action_generate()
        # Simula evidencia faltante: se excluye un evento de en medio, que es
        # lo que rompe el encadenado. Un rango que empieza más adelante no es
        # una falta: el primer evento aporta su propio enlace previo.
        self.Event._lr_log("no_sale", reason_note="tres")
        events = self.Event.search(
            [("company_id", "=", self.env.company.id)], order="id"
        )
        gap = events[1]
        domain = [
            ("company_id", "=", self.env.company.id),
            ("id", "!=", gap.id),
            ("occurred_at", ">=", fields.Datetime.to_datetime(self.today)),
        ]
        self.assertFalse(self.Event._lr_verify(domain)["ok"])

    def test_download_requires_a_generated_pack(self):
        pack = self._pack()
        with self.assertRaises(UserError):
            pack.action_download()
