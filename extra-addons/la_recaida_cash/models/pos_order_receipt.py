from odoo import fields, models


class PosOrderReceipt(models.AbstractModel):
    _inherit = "pos.order.receipt"

    def _get_common_extra_data(self):
        data = super()._get_common_extra_data()
        tz = self._order_receipt_tz()
        order_dt = fields.Datetime.context_timestamp(
            self.with_context(tz=tz), self.date_order
        )
        data["formated_date_order"] = order_dt.strftime("%d/%m/%Y %H:%M")
        table = self.table_id if "table_id" in self._fields else False
        if table:
            data["table_name"] = table.table_number
            data["floor_name"] = table.floor_id.name if table.floor_id else False
        return data
