from odoo.addons.point_of_sale.tests.test_frontend import (
    TestPointOfSaleHttpCommon,
)
from odoo.tests import tagged


@tagged("post_install", "-at_install", "-standard", "lr_qa_tour")
class TestQaDeleteSentLineTour(TestPointOfSaleHttpCommon):
    """Tour de QA visual, opt-in: `--test-tags +lr_qa_tour`.

    No corre en la suite normal porque requiere navegador (Chrome). También se
    puede abrir a mano desde el POS con `?debug=1&tour=LrQaDeleteSentLineTour`.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.main_pos_config
        cls.config.write({"module_pos_hr": True})
        cashier = cls.env["hr.employee"].sudo().create(
            {"name": "Cajero QA", "pin": "1234"}
        )
        cls.env["hr.employee"].lr_pos_employee_save(
            cls.config.id, cashier.id, {"name": cashier.name, "role": "cashier"}
        )
        manager = cls.env["hr.employee"].sudo().create(
            {"name": "Encargado QA", "pin": "9876"}
        )
        cls.env["hr.employee"].lr_pos_employee_save(
            cls.config.id, manager.id, {"name": manager.name, "role": "manager"}
        )
        category = cls.env["pos.category"].create({"name": "Lr QA Category"})
        cls.env["product.template"].create(
            {
                "name": "Lr QA Beer",
                "type": "consu",
                "sale_ok": True,
                "available_in_pos": True,
                "list_price": 40.0,
                "pos_categ_ids": [(6, 0, [category.id])],
            }
        )

    def test_delete_sent_line_tour(self):
        self.start_pos_tour("LrQaDeleteSentLineTour")


def _qa_flow_product(env, name, category=None, price=10.0):
    """Producto sin impuestos para que el total sea el precio de carta."""
    values = {
        "name": name,
        "type": "consu",
        "sale_ok": True,
        "available_in_pos": True,
        "list_price": price,
        "taxes_id": False,
    }
    if category:
        values["pos_categ_ids"] = [(6, 0, [category.id])]
    return env["product.template"].create(values)


def _qa_counter_fixtures(env, config):
    """Habilita el mostrador con el preset "Para llevar".

    La carta branded se bloquea hasta que la cuenta tiene destino. El tour
    elige "Para llevar" (preset con identificación por nombre) y escribe el
    nombre de la cuenta, igual que el cajero en producción. El módulo Salón
    es el que convierte ese nombre en ``floating_order_name``.
    """
    preset = env["pos.preset"].create(
        {"name": "Para llevar", "identification": "name"}
    )
    config.write(
        {
            "module_pos_restaurant": True,
            "default_screen": "register",
            "use_presets": True,
            "available_preset_ids": [(6, 0, [preset.id])],
        }
    )


@tagged("post_install", "-at_install", "-standard", "lr_qa_tour")
class TestQaComandaDeltaTour(TestPointOfSaleHttpCommon):
    """Comanda enviada y modificada: solo el delta se manda a barra.

    Cubre la pantalla real del POS (mesa, botón "Send") y verifica en el
    backend que la línea quedó enviada y con evento ``modified`` al subir la
    cantidad, en vez de crear una línea nueva.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.main_pos_config
        floor = cls.env["restaurant.floor"].create(
            {
                "name": "Lr QA Floor",
                "pos_config_ids": [(6, 0, [cls.config.id])],
            }
        )
        cls.env["restaurant.table"].create(
            {"floor_id": floor.id, "table_number": 1, "seats": 4}
        )
        cls.config.write(
            {
                "module_pos_restaurant": True,
                "default_screen": "tables",
                "floor_ids": [(6, 0, [floor.id])],
            }
        )
        category = cls.env["pos.category"].create(
            {"name": "Lr QA Barra", "kds_station": "bar"}
        )
        _qa_flow_product(cls.env, "Lr QA Flow Product", category)

    def test_comanda_delta_tour(self):
        self.start_pos_tour("LrQaComandaDeltaTour")


@tagged("post_install", "-at_install", "-standard", "lr_qa_tour")
class TestQaRefundTour(TestPointOfSaleHttpCommon):
    """Reembolso total desde la pantalla de órdenes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.main_pos_config
        cls.config.write(
            {"payment_method_ids": [(6, 0, [cls.bank_payment_method.id])]}
        )
        _qa_counter_fixtures(cls.env, cls.config)
        manager = cls.env["hr.employee"].sudo().create(
            {"name": "Encargado QA", "pin": "9876"}
        )
        cls.env["hr.employee"].lr_pos_employee_save(
            cls.config.id, manager.id, {"name": manager.name, "role": "manager"}
        )
        _qa_flow_product(cls.env, "Lr QA Flow Product")

    def test_refund_tour(self):
        self.start_pos_tour("LrQaRefundTour")


@tagged("post_install", "-at_install", "-standard", "lr_qa_tour")
class TestQaCashCloseTour(TestPointOfSaleHttpCommon):
    """Cierre de caja con faltante visible y confirmado."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.main_pos_config
        cash_journal = cls.env["account.journal"].create(
            {
                "name": "Lr QA Cash",
                "type": "cash",
                "code": "LQC",
                "company_id": cls.env.company.id,
            }
        )
        cash_pm = cls.env["pos.payment.method"].create(
            {
                "name": "Cash",
                "type": "cash",
                "journal_id": cash_journal.id,
                "receivable_account_id": cls.account_receivable.id,
            }
        )
        # `cash_control` es computado: basta con el método de pago en efectivo
        # para que el POS pida el monto de apertura y cierre.
        cls.config.write({"payment_method_ids": [(6, 0, [cash_pm.id])]})
        _qa_counter_fixtures(cls.env, cls.config)
        _qa_flow_product(cls.env, "Lr QA Flow Product")

    def test_cash_close_tour(self):
        self.start_pos_tour("LrQaCashCloseTour")
