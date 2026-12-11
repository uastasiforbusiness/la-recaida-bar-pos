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
