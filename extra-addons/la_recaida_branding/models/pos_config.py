import base64
import binascii

from odoo import Command, api, models
from odoo.exceptions import AccessError, UserError

MAX_IMAGE_BYTES = 2 * 1024 * 1024


class PosConfig(models.Model):
    _inherit = "pos.config"

    # ------------------------------------------------------------------
    # Permissions / helpers
    # ------------------------------------------------------------------
    def _lr_catalog_is_manager(self):
        return self.env.user.lr_is_pos_manager()

    def _lr_catalog_require_manager(self):
        if not self._lr_catalog_is_manager():
            raise AccessError(
                self.env._("Solo un encargado puede modificar la carta.")
            )

    def _lr_catalog_require_user(self):
        if not self.env.user.has_group("point_of_sale.group_pos_user"):
            raise AccessError(
                self.env._("No tienes acceso al punto de venta.")
            )

    @api.model
    def _lr_catalog_config(self, config_id):
        try:
            config_id = int(config_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El punto de venta no es válido."))
        config = self.browse(config_id).exists()
        if not config:
            raise UserError(self.env._("El punto de venta no existe."))
        if config.company_id not in self.env.companies:
            raise AccessError(
                self.env._("No tienes acceso a la compañía de este punto de venta.")
            )
        return config

    def _lr_pos_require_manager(self):
        if not self.env.user.lr_is_pos_manager():
            raise AccessError(
                self.env._("Necesitas permisos de encargado para esta acción.")
            )

    @api.model
    def _lr_pos_config(self, config_id):
        return self._lr_catalog_config(config_id)

    @api.model
    def _lr_catalog_image(self, image):
        if not image:
            return False
        content = image.get("content") if isinstance(image, dict) else image
        if not content:
            return False
        mime = "image/png"
        try:
            raw = base64.b64decode(content[:64])
        except (binascii.Error, ValueError, TypeError):
            raw = b""
        if raw.startswith((b"<?xml", b"<svg")):
            mime = "image/svg+xml"
        elif raw.startswith(b"\x89PNG"):
            mime = "image/png"
        elif raw.startswith(b"\xff\xd8"):
            mime = "image/jpeg"
        elif raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
            mime = "image/webp"
        return f"data:{mime};base64,{content}"

    @api.model
    def _lr_catalog_int_ids(self, value):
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

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------
    @api.model
    def lr_catalog_data(self, config_id):
        self._lr_catalog_require_user()
        config = self._lr_catalog_config(config_id)
        products = (
            self.env["product.template"]
            .with_context(active_test=False)
            .search(
                [
                    ("sale_ok", "=", True),
                    ("type", "!=", "service"),
                    "|",
                    "&",
                    ("active", "=", True),
                    "|",
                    ("available_in_pos", "=", True),
                    ("pos_categ_ids", "!=", False),
                    ("lr_pos_archived", "=", True),
                ],
                order="name, id",
                limit=500,
            )
        )
        can_edit = self._lr_catalog_is_manager()
        fields = [
            "name",
            "list_price",
            "barcode",
            "available_in_pos",
            "active",
            "lr_pos_archived",
            "pos_categ_ids",
            "taxes_id",
            "image_128",
        ]
        if can_edit:
            fields.insert(2, "standard_price")
        rows = products.read(fields)
        product_rows = [
            {
                "id": row["id"],
                "name": row["name"],
                "list_price": row["list_price"] or 0.0,
                "barcode": row["barcode"] or "",
                "available_in_pos": row["available_in_pos"],
                "active": row["active"],
                "lr_pos_archived": row["lr_pos_archived"],
                "pos_categ_ids": row["pos_categ_ids"] or [],
                "taxes_id": row["taxes_id"] or [],
                "image": self._lr_catalog_image(row["image_128"]),
                **(
                    {"standard_price": row["standard_price"] or 0.0}
                    if can_edit
                    else {}
                ),
            }
            for row in rows
        ]
        categories = self.env["pos.category"].search_read(
            [], ["name", "sequence"], order="sequence, id"
        )
        taxes = self.env["account.tax"].search_read(
            [
                ("type_tax_use", "=", "sale"),
                ("company_id", "=", config.company_id.id),
                ("active", "=", True),
            ],
            ["name", "amount"],
            order="amount desc, id",
        )
        default_tax = config.company_id.account_sale_tax_id
        return {
            "products": product_rows,
            "categories": categories,
            "taxes": taxes,
            "default_tax_ids": default_tax.ids,
            "currency": config.currency_id.symbol or "$",
            "can_edit": can_edit,
        }

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------
    @api.model
    def lr_catalog_save(self, config_id, product_id, vals):
        self._lr_catalog_require_manager()
        config = self._lr_catalog_config(config_id)
        if not isinstance(vals, dict):
            raise UserError(self.env._("Los datos del producto no son válidos."))

        # product.template is read-only for POS managers, so the validated
        # write is elevated instead of widening the stock/product ACLs.
        product = self.env["product.template"].sudo()
        if product_id:
            try:
                product_id = int(product_id)
            except (TypeError, ValueError):
                raise UserError(self.env._("El producto no es válido."))
            product = product.browse(product_id).exists()
            if not product:
                raise UserError(self.env._("El producto no existe."))
            if not product.company_id:
                raise AccessError(
                    self.env._(
                        "No se puede editar un producto global desde el consola de un POS."
                    )
                )
            if product.company_id != config.company_id:
                raise AccessError(
                    self.env._("El producto no pertenece a esta compañía.")
                )

        name = (vals.get("name") or "").strip()
        if not name:
            raise UserError(self.env._("El nombre del producto es obligatorio."))

        clean = {"name": name}
        for field_name in ("list_price", "standard_price"):
            if field_name not in vals:
                continue
            try:
                value = float(vals.get(field_name) or 0.0)
            except (TypeError, ValueError):
                raise UserError(self.env._("El precio no es válido."))
            if value < 0:
                raise UserError(self.env._("El precio no puede ser negativo."))
            clean[field_name] = value

        if "barcode" in vals:
            barcode = (vals.get("barcode") or "").strip()
            if barcode:
                duplicate = self.env["product.template"].search_count(
                    [("barcode", "=", barcode), ("id", "!=", product.id)]
                )
                if duplicate:
                    raise UserError(
                        self.env._("Ya existe un producto con ese código de barras.")
                    )
            clean["barcode"] = barcode or False

        if "available_in_pos" in vals:
            clean["available_in_pos"] = bool(vals.get("available_in_pos"))

        if "image_1920" in vals:
            image = vals.get("image_1920")
            if image:
                content = str(image)
                if content.startswith("data:"):
                    content = content.split(",", 1)[-1]
                try:
                    raw = base64.b64decode(content, validate=True)
                except (binascii.Error, ValueError, TypeError):
                    raise UserError(self.env._("La imagen no es válida."))
                if len(raw) > MAX_IMAGE_BYTES:
                    raise UserError(
                        self.env._("La imagen no puede superar 2 MB.")
                    )
                clean["image_1920"] = content
            elif product:
                clean["image_1920"] = False

        if "pos_categ_ids" in vals:
            category_ids = self._lr_catalog_int_ids(vals.get("pos_categ_ids"))
            categories = self.env["pos.category"].browse(category_ids).exists()
            if len(categories) != len(category_ids):
                raise UserError(self.env._("Una categoría POS no existe."))
            clean["pos_categ_ids"] = [Command.set(category_ids)]

        if "taxes_id" in vals:
            tax_ids = self._lr_catalog_int_ids(vals.get("taxes_id"))
            taxes = self.env["account.tax"].browse(tax_ids).exists()
            if len(taxes) != len(tax_ids):
                raise UserError(self.env._("Un impuesto no existe."))
            if taxes.filtered(
                lambda tax: tax.type_tax_use != "sale"
                or tax.company_id != config.company_id
            ):
                raise UserError(
                    self.env._("El impuesto no pertenece a esta compañía.")
                )
            clean["taxes_id"] = [Command.set(tax_ids)]

        if product:
            product.write(clean)
        else:
            if "taxes_id" not in clean:
                default_tax = config.company_id.account_sale_tax_id
                clean["taxes_id"] = [Command.set(default_tax.ids)]
            clean.update(
                {
                    "type": "consu",
                    "is_storable": True,
                    "sale_ok": True,
                    "available_in_pos": clean.get("available_in_pos", True),
                    "company_id": config.company_id.id,
                }
            )
            product = product.create(clean)
        return product.id

    @api.model
    def lr_catalog_archive(self, config_id, product_id, archive=True):
        self._lr_catalog_require_manager()
        config = self._lr_catalog_config(config_id)
        try:
            product_id = int(product_id)
        except (TypeError, ValueError):
            raise UserError(self.env._("El producto no es válido."))
        product = self.env["product.template"].browse(product_id).exists()
        if not product:
            raise UserError(self.env._("El producto no existe."))
        if not product.company_id:
            raise AccessError(
                self.env._(
                    "No se puede archivar un producto global desde la consola de un POS."
                )
            )
        if product.company_id != config.company_id:
            raise AccessError(
                self.env._("El producto no pertenece a esta compañía.")
            )
        if archive:
            open_lines = self.env["pos.order.line"].search_count(
                [
                    ("product_id.product_tmpl_id", "=", product.id),
                    ("order_id.state", "=", "draft"),
                ]
            )
            if open_lines:
                raise UserError(
                    self.env._(
                        "No puedes archivar un producto con una orden abierta."
                    )
                )
            product.sudo().write(
                {
                    "active": False,
                    "available_in_pos": False,
                    "lr_pos_archived": True,
                }
            )
        else:
            product.sudo().write(
                {
                    "active": True,
                    "available_in_pos": True,
                    "lr_pos_archived": False,
                }
            )
        return True
