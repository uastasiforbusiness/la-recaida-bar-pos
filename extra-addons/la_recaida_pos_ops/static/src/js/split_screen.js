/** @odoo-module **/
/*
 * La Recaída - Split Check server-first.
 * Mueve cantidades en el servidor, recarga datos POS y evita que la UI local
 * invente líneas o importes después de dividir.
 */
import { Component, onMounted, proxy, t, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { errorMessage } from "@la_recaida_branding/js/utils";
import { lrNotifyError } from "@la_recaida_branding/js/notify";

export class LrSplitScreen extends Component {
    static template = "la_recaida_pos_ops.LrSplitScreen";
    static storeOnOrder = false;

    props = useProps({ orderUuid: t.string() });

    setup() {
        this.pos = usePos();
        this.orm = this.pos.data?.orm;
        this.state = proxy({
            data: null,
            loading: true,
            error: "",
            saving: false,
            label: "",
            qty: {},
            // Un uuid por intento: si la tablet reintenta tras una caída,
            // el servidor devuelve la cuenta ya creada en vez de duplicarla.
            operationUuid: crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`,
        });
        onMounted(() => this.load());
    }

    async load() {
        if (!this.orm) {
            this.state.loading = false;
            this.state.error = "El servicio de datos del POS no está disponible.";
            return;
        }
        this.state.loading = true;
        this.state.error = "";
        try {
            this.state.data = await this.orm.call("pos.config", "lr_split_snapshot", [
                this.pos.config.id,
                this.props.orderUuid,
            ]);
            this.state.label = this.state.data?.next_label || "";
            this.state.qty = {};
            for (const line of this.state.data?.lines || []) {
                this.state.qty[line.id] = 0;
            }
        } catch (error) {
            this.state.data = null;
            this.state.error = errorMessage(error, "No se pudo cargar el split.");
        } finally {
            this.state.loading = false;
        }
    }

    setQty(line, ev) {
        const value = parseFloat(ev.target.value || 0);
        this.state.qty[line.id] = Math.max(0, Math.min(value || 0, line.qty));
    }

    selectedItems() {
        const lines = this.state.data?.lines || [];
        return lines
            .map((line) => ({ line_id: line.id, qty: this.state.qty[line.id] || 0 }))
            .filter((item) => item.qty > 0);
    }

    canApply() {
        return Boolean(this.selectedItems().length && (this.state.label || "").trim() && !this.state.saving);
    }

    async applySplit() {
        if (!this.canApply()) {
            return;
        }
        // Dos cuentas en la misma mesa se avisan antes de crear la segunda
        // (fase 4): el mesero puede estar abriendo una pestaña duplicada.
        if ((this.state.data?.checks || []).length) {
            this.pos.dialog.add(ConfirmationDialog, {
                title: "La mesa ya tiene una cuenta abierta",
                body:
                    "Vas a crear una segunda cuenta para la misma mesa. " +
                    "Si solo querías agregar productos, vuelve y usa la cuenta existente.",
                confirmLabel: "Crear otra cuenta",
                cancelLabel: "Cancelar",
                cancel: () => {},
                backdrop: true,
                confirm: () => this._applySplit(),
            });
            return;
        }
        return this._applySplit();
    }

    async _applySplit() {
        this.state.saving = true;
        try {
            await this.orm.call("pos.config", "lr_split_apply", [
                this.pos.config.id,
                this.state.data.root_id,
                this.state.label.trim(),
                this.selectedItems(),
                this.state.operationUuid,
            ]);
            this.pos.notification.add("Cuenta hija creada.", { type: "success" });
            await this.pos.data.resetIndexedDB();
            window.location.reload();
        } catch (error) {
            this.state.error = errorMessage(error, "No se pudo guardar la división.");
            lrNotifyError(this.pos, error, {
                title: _t("No se pudo dividir la cuenta"),
                hint: _t("La cuenta no cambió; actualiza y vuelve a intentar."),
            });
        } finally {
            this.state.saving = false;
        }
    }

    openCheck(check) {
        const order = this.pos.models["pos.order"].find((o) => o.uuid === check.uuid);
        if (!order) {
            this.pos.notification.add("Recarga los datos del POS para abrir esta cuenta.", {
                type: "warning",
            });
            return;
        }
        this.pos.setOrder(order);
        this.pos.navigate("PaymentScreen", { orderUuid: order.uuid });
    }

    back() {
        this.pos.navigate("ProductScreen", { orderUuid: this.props.orderUuid });
    }

    formatMoney(value) {
        return this.pos.formatCurrency ? this.pos.formatCurrency(value || 0) : `$${(value || 0).toFixed(2)}`;
    }
}

registry.category("pos_pages").add("LrSplitScreen", {
    name: "LrSplitScreen",
    component: LrSplitScreen,
    route: `/pos/ui/${odoo.pos_config_id}/split/{string:orderUuid}`,
    params: { orderUuid: true },
});
