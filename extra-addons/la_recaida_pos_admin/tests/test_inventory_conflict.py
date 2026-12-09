from unittest import SkipTest

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestInventoryConflict(TransactionCase):
    """El recuento desactualizado no debe reportarse como guardado exitoso.

    stock.quant.action_apply_inventory() devuelve el wizard
    stock.inventory.conflict cuando el stock cambió desde el conteo
    (quant.is_outdated); lr_inventory_save debe fallar con UserError.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env["pos.config"].search([], limit=1)
        if not cls.config:
            raise SkipTest("No POS configuration in the test database")
        cls.manager = new_test_user(
            cls.env,
            login="qa_inventory_conflict_manager",
            groups="base.group_user,point_of_sale.group_pos_manager",
            company_id=cls.config.company_id.id,
            company_ids=[(6, 0, [cls.config.company_id.id])],
        )
        cls.location = cls.env["stock.location"].search(
            [
                ("usage", "=", "internal"),
                ("company_id", "=", cls.config.company_id.id),
            ],
            limit=1,
        )
        if not cls.location:
            raise SkipTest("No internal stock location for the config company")
        cls.supplier_location = cls.env.ref(
            "stock.stock_location_suppliers", raise_if_not_found=False
        ) or cls.env["stock.location"].search([("usage", "=", "supplier")], limit=1)
        if not cls.supplier_location:
            raise SkipTest("No supplier stock location")

    @classmethod
    def _create_storable_product(cls, name):
        return cls.env["product.template"].create(
            {
                "name": name,
                "is_storable": True,
                "type": "consu",
                "company_id": cls.config.company_id.id,
            }
        ).product_variant_ids[:1]

    @classmethod
    def _set_on_hand(cls, product, quantity):
        """Initial on-hand via the documented inventory-mode API."""
        cls.env["stock.quant"].with_context(inventory_mode=True).create(
            {
                "product_id": product.id,
                "location_id": cls.location.id,
                "inventory_quantity": quantity,
            }
        ).action_apply_inventory()

    def _move_stock(self, product, quantity, sign):
        """Change on-hand after the count is set, via a stock.move."""
        quant = self._quant(product).sudo()
        quant.write({"quantity": quant.quantity + sign * quantity})
        quant.invalidate_recordset()

    def _quant(self, product):
        return self.env["stock.quant"].search(
            [("product_id", "=", product.id), ("location_id", "=", self.location.id)],
            limit=1,
        )

    def test_outdated_count_raises_user_error(self):
        product = self._create_storable_product("QA conflicto inventario")
        self._set_on_hand(product, 10.0)
        self.assertEqual(self._quant(product).quantity, 10.0)

        manager_config = self.config.with_user(self.manager)
        manager_config.lr_inventory_save(
            self.config.id, product.product_tmpl_id.id, {"min_stock": 1.0}
        )
        # Recuento pendiente; luego el stock se mueve y queda desactualizado.
        self._quant(product).with_context(inventory_mode=True).write(
            {"inventory_quantity": 5.0}
        )
        quant = self._quant(product)
        self.assertTrue(quant.inventory_quantity_set)
        self.assertFalse(quant.is_outdated)
        self._move_stock(product, 2.0, sign=1)
        self.assertEqual(self._quant(product).quantity, 12.0)
        self.assertTrue(self._quant(product).is_outdated)

        with self.assertRaises(UserError):
            manager_config.lr_inventory_save(
                self.config.id,
                product.product_tmpl_id.id,
                {
                    "location_id": self.location.id,
                    "quantity": 8.0,
                    "min_stock": 1.0,
                },
            )
        # Sin éxito silencioso: el on-hand no cambió y el recuento sigue pendiente.
        self.assertEqual(self._quant(product).quantity, 12.0)
        self.assertTrue(self._quant(product).inventory_quantity_set)

    def test_fresh_count_applies_successfully(self):
        product = self._create_storable_product("QA recuento vigente")
        self._set_on_hand(product, 10.0)
        quant = self._quant(product)
        self.assertFalse(quant.inventory_quantity_set)

        manager_config = self.config.with_user(self.manager)
        manager_config.lr_inventory_save(
            self.config.id,
            product.product_tmpl_id.id,
            {
                "location_id": self.location.id,
                "quantity": 7.0,
                "min_stock": 0.0,
            },
        )
        self.assertEqual(self._quant(product).quantity, 7.0)
        self.assertFalse(self._quant(product).inventory_quantity_set)
