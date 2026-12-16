/** @odoo-module **/
/*
 * La Recaída — auditoría de transferencia de cuenta entre mesas.
 *
 * El core mueve la cuenta a una mesa vacía cambiando `table_id` (el servidor
 * lo registra en `pos.order.write`) y fusiona en otra mesa con `mergeOrders`.
 * En el segundo caso la cuenta origen se cancela y no queda cambio de mesa
 * que observar; el POS avisa aquí al servidor. Si el aviso falla, la
 * transferencia ya hecha no se bloquea.
 */
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";

function lrCaptureTable(table) {
    if (!table) {
        return null;
    }
    return { id: table.id, table_number: table.table_number };
}

async function lrLogMergedTransfer(pos, sourceOrder, sourceTable, destTable) {
    if (!sourceTable || !destTable || sourceTable.id === destTable.id) {
        return;
    }
    const sourceUuid = sourceOrder?.uuid || false;
    try {
        await pos.data.call("pos.config", "lr_log_table_transfer", [
            pos.config.id,
            sourceTable.id,
            destTable.id,
            sourceUuid,
        ]);
    } catch {
        // La operacion de sala ya termino; la auditoria no la revierte.
    }
}

patch(PosStore.prototype, {
    async transferOrder(orderUuid, destinationTable = null, destinationOrder = null) {
        const sourceOrder = this.models["pos.order"].getBy("uuid", orderUuid);
        const sourceTable = lrCaptureTable(sourceOrder?.table_id);
        const targetTable = destinationTable?.rootTable || destinationTable;
        const destTable = lrCaptureTable(
            targetTable || destinationOrder?.table_id
        );
        let willMerge = Boolean(destinationOrder);
        if (!willMerge && targetTable) {
            willMerge = this.getActiveOrdersOnTable(targetTable).some(
                (order) => order.uuid !== orderUuid
            );
        }
        const result = await super.transferOrder(
            orderUuid,
            destinationTable,
            destinationOrder
        );
        if (willMerge) {
            if (!destTable && destinationOrder?.table_id) {
                await lrLogMergedTransfer(
                    this,
                    sourceOrder,
                    sourceTable,
                    lrCaptureTable(destinationOrder.table_id)
                );
            } else {
                await lrLogMergedTransfer(this, sourceOrder, sourceTable, destTable);
            }
        }
        return result;
    },

    async mergeTableOrders(orderUuid, destinationTable) {
        const sourceOrder = this.models["pos.order"].getBy("uuid", orderUuid);
        const sourceTable = lrCaptureTable(sourceOrder?.table_id);
        const targetTable = destinationTable?.rootTable || destinationTable;
        const destTable = lrCaptureTable(targetTable);
        const willMerge = Boolean(
            targetTable &&
            this.getActiveOrdersOnTable(targetTable).some(
                (order) => order.uuid !== orderUuid
            )
        );
        const result = await super.mergeTableOrders(orderUuid, destinationTable);
        if (willMerge) {
            await lrLogMergedTransfer(this, sourceOrder, sourceTable, destTable);
        }
        return result;
    },
});
