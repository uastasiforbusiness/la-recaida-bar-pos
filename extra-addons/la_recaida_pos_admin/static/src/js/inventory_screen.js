/** @odoo-module **/
/*
 * La Recaída Bar — Inventario dentro del POS.
 *
 * Lectura para usuarios POS; ajustes, mínimo, 86, mermas, conteos y
 * reintento de eventos solo encargado. Pasa por `pos.config.lr_*`; el
 * navegador nunca escribe stock.
 */

import { Component, onMounted, onWillUnmount, proxy } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { registry } from "@web/core/registry";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";

export class LrInventoryScreen extends Component {
    static template = "la_recaida_pos_admin.LrInventoryScreen";
    static storeOnOrder = false;

    setup() {
        this.pos = usePos();
        this.orm = this.pos.data?.orm;
        this._toastTimer = null;
        this.state = proxy({
            data: null,
            loading: true,
            error: "",
            query: "",
            filter: "all",
            modalOpen: false,
            saving: false,
            toast: "",
            draft: this.blankDraft(),
            wasteOpen: false,
            wasteSaving: false,
            wasteDraft: this.blankWasteDraft(),
            countOpen: false,
            countLoading: false,
            countSaving: false,
            countLocationId: 0,
            count: null,
            retrying: false,
        });
        onMounted(() => this.load());
        onWillUnmount(() => clearTimeout(this._toastTimer));
    }

    blankDraft() {
        return {
            templateId: null,
            productId: null,
            name: "",
            locationId: 0,
            quantity: 0,
            minStock: 0,
            is86: false,
            currentQuantity: 0,
        };
    }

    blankWasteDraft() {
        return {
            productId: 0,
            locationId: 0,
            qty: 0,
            reason: "",
            reasonText: "",
            note: "",
        };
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
            this.state.data = await this.orm.call("pos.config", "lr_inventory_data", [
                this.pos.config.id,
            ]);
            if (!this.state.countLocationId) {
                this.state.countLocationId = this.state.data?.locations?.[0]?.id || 0;
            }
        } catch (error) {
            this.state.data = null;
            this.state.error = this.errorMessage(error);
        } finally {
            this.state.loading = false;
        }
    }

    errorMessage(error) {
        return (
            error?.data?.message ||
            error?.data?.arguments?.[0] ||
            error?.message ||
            "No se pudo cargar el inventario."
        );
    }

    showToast(message) {
        this.state.toast = message;
        clearTimeout(this._toastTimer);
        this._toastTimer = setTimeout(() => {
            this.state.toast = "";
        }, 3000);
    }

    visibleProducts() {
        const rows = this.state.data?.products || [];
        const query = (this.state.query || "").trim().toLowerCase();
        return rows.filter((product) => {
            const low =
                product.min_stock > 0 && product.quantity <= product.min_stock;
            if (this.state.filter === "ingredients" && !product.is_ingredient) {
                return false;
            }
            if (this.state.filter === "products" && product.is_ingredient) {
                return false;
            }
            if (this.state.filter === "low" && !low) {
                return false;
            }
            if (this.state.filter === "out" && (product.available_in_pos || product.is_ingredient)) {
                return false;
            }
            if (!query) {
                return true;
            }
            return [product.name, product.uom, product.reason]
                .join(" ")
                .toLowerCase()
                .includes(query);
        });
    }

    stockState(product) {
        if (product.is_ingredient) {
            return "Ingrediente";
        }
        if (!product.available_in_pos) {
            return "86";
        }
        if (product.min_stock > 0 && product.quantity <= product.min_stock) {
            return "Bajo mínimo";
        }
        return "Disponible";
    }

    stockTone(product) {
        if (product.is_ingredient) {
            return "";
        }
        if (!product.available_in_pos) {
            return "lr-inv-pill-out";
        }
        if (product.min_stock > 0 && product.quantity <= product.min_stock) {
            return "lr-inv-pill-low";
        }
        return "";
    }

    formatQty(value) {
        const number = Number(value || 0);
        return Number.isInteger(number) ? String(number) : number.toFixed(2);
    }

    quantityFor(product, locationId) {
        const quants = this.state.data?.quants || [];
        return quants
            .filter(
                (quant) =>
                    quant.product_id?.[0] === product.product_id &&
                    quant.location_id?.[0] === locationId
            )
            .reduce((total, quant) => total + Number(quant.quantity || 0), 0);
    }

    onQueryInput(ev) {
        this.state.query = ev.target.value || "";
    }

    setFilter(filter) {
        this.state.filter = filter;
    }

    openEdit(product) {
        const locationId = this.state.data?.locations?.[0]?.id || 0;
        const quantity = this.quantityFor(product, locationId);
        this.state.draft = {
            templateId: product.id,
            productId: product.product_id,
            name: product.name,
            locationId,
            quantity,
            currentQuantity: quantity,
            minStock: product.min_stock,
            is86: !product.available_in_pos,
        };
        this.state.modalOpen = true;
    }

    closeModal() {
        if (this.state.saving) {
            return;
        }
        this.state.modalOpen = false;
    }

    onLocationChange(ev) {
        const locationId = parseInt(ev.target.value, 10) || 0;
        const product = this.state.data.products.find(
            (row) => row.id === this.state.draft.templateId
        );
        this.state.draft.locationId = locationId;
        this.state.draft.quantity = product
            ? this.quantityFor(product, locationId)
            : 0;
        this.state.draft.currentQuantity = this.state.draft.quantity;
    }

    onQuantityInput(ev) {
        const value = parseFloat(ev.target.value);
        this.state.draft.quantity = Number.isFinite(value) && value >= 0 ? value : 0;
    }

    onMinStockInput(ev) {
        const value = parseFloat(ev.target.value);
        this.state.draft.minStock = Number.isFinite(value) && value >= 0 ? value : 0;
    }

    async save() {
        if (this.state.saving) {
            return;
        }
        const draft = this.state.draft;
        this.state.saving = true;
        try {
            await this.orm.call("pos.config", "lr_inventory_save", [
                this.pos.config.id,
                draft.templateId,
                {
                    location_id: draft.locationId,
                    quantity: draft.quantity,
                    min_stock: draft.minStock,
                    is_86: draft.is86,
                },
            ]);
            this.state.modalOpen = false;
            await this.load();
            this.showToast("Inventario actualizado.");
            if (draft.is86) {
                await this.offerCascade86(draft.templateId, draft.name);
            } else {
                await this.offerRelease86(draft.templateId, draft.name);
            }
        } catch (error) {
            this.showToast(this.errorMessage(error));
        } finally {
            this.state.saving = false;
        }
    }

    async toggle86(product) {
        try {
            await this.orm.call("pos.config", "lr_inventory_save", [
                this.pos.config.id,
                product.id,
                {
                    min_stock: product.min_stock,
                    is_86: product.available_in_pos,
                },
            ]);
            await this.load();
            this.showToast(
                product.available_in_pos ? "Producto marcado como 86." : "Producto reactivado."
            );
            if (product.available_in_pos) {
                await this.offerCascade86(product.id, product.name);
            } else {
                await this.offerRelease86(product.id, product.name);
            }
        } catch (error) {
            this.showToast(this.errorMessage(error));
        }
    }

    /**
     * Si el producto marcado 86 es ingrediente de recetas publicadas, ofrece
     * marcar también los platillos que dependen de él. Cancelar deja solo el
     * ingrediente marcado: la cascada nunca es automática.
     */
    async offerCascade86(templateId, name) {
        let impact;
        try {
            impact = await this.orm.call("pos.config", "lr_inventory_86_impact", [
                this.pos.config.id,
                templateId,
            ]);
        } catch (error) {
            this.showToast(this.errorMessage(error));
            return;
        }
        if (!impact || !impact.pending) {
            return;
        }
        const names = impact.products
            .filter((row) => row.available_in_pos)
            .map((row) => row.name)
            .join(", ");
        this.pos.dialog.add(ConfirmationDialog, {
            title: "Marcar platillos relacionados",
            body: `${name} se usa en: ${names}. ¿Marcarlos también como 86?`,
            confirmLabel: "Marcar 86",
            cancelLabel: "Cancelar",
            cancel: () => {},
            backdrop: true,
            confirm: async () => {
                try {
                    const result = await this.orm.call(
                        "pos.config",
                        "lr_inventory_86_cascade",
                        [this.pos.config.id, templateId]
                    );
                    await this.load();
                    this.showToast(`${result.updated} platillo(s) marcados como 86.`);
                } catch (error) {
                    this.showToast(this.errorMessage(error));
                }
            },
        });
    }

    /**
     * Giro inverso del 86: al reactivar un insumo, ofrece reactivar los
     * platillos que quedaron en 86 y que sólo dependen de él. El backend
     * excluye los que aún tienen otro insumo agotado, así que la lista nunca
     * propone revender algo que la cocina no puede servir.
     */
    async offerRelease86(templateId, name) {
        let impact;
        try {
            impact = await this.orm.call(
                "pos.config",
                "lr_inventory_86_release_impact",
                [this.pos.config.id, templateId]
            );
        } catch (error) {
            this.showToast(this.errorMessage(error));
            return;
        }
        if (!impact || !impact.count) {
            return;
        }
        const names = impact.products.map((row) => row.name).join(", ");
        this.pos.dialog.add(ConfirmationDialog, {
            title: "Reactivar platillos relacionados",
            body: `${name} vuelve a estar disponible y estos platillos siguen 86: ${names}. ¿Reactivarlos también?`,
            confirmLabel: "Reactivar",
            cancelLabel: "Cancelar",
            cancel: () => {},
            backdrop: true,
            confirm: async () => {
                try {
                    const result = await this.orm.call(
                        "pos.config",
                        "lr_inventory_86_release",
                        [this.pos.config.id, templateId]
                    );
                    await this.load();
                    this.showToast(`${result.updated} platillo(s) reactivados.`);
                } catch (error) {
                    this.showToast(this.errorMessage(error));
                }
            },
        });
    }

    async toggleAuto86() {
        try {
            await this.orm.call("pos.config", "lr_inventory_set_auto", [
                this.pos.config.id,
                !this.state.data.auto_86,
            ]);
            await this.load();
            this.showToast("86 automático actualizado.");
        } catch (error) {
            this.showToast(this.errorMessage(error));
        }
    }

    // ------------------------------------------------------------------
    // Mermas
    // ------------------------------------------------------------------
    wasteProducts() {
        return (this.state.data?.products || []).filter((row) => row.product_id);
    }

    employeeId() {
        const cashier = this.pos.accessRight?.loggedCashier;
        return cashier?.model?.name === "hr.employee" ? cashier.id : false;
    }

    openWaste() {
        const products = this.wasteProducts();
        const reasons = this.state.data?.waste_reasons || [];
        this.state.wasteDraft = {
            productId: products[0]?.product_id || 0,
            locationId: this.state.data?.locations?.[0]?.id || 0,
            qty: 0,
            reason: reasons[0]?.value || "",
            reasonText: "",
            note: "",
        };
        this.state.wasteOpen = true;
    }

    closeWaste() {
        if (this.state.wasteSaving) {
            return;
        }
        this.state.wasteOpen = false;
    }

    onWasteProductChange(ev) {
        this.state.wasteDraft.productId = parseInt(ev.target.value, 10) || 0;
    }

    onWasteLocationChange(ev) {
        this.state.wasteDraft.locationId = parseInt(ev.target.value, 10) || 0;
    }

    onWasteQtyInput(ev) {
        const value = parseFloat(ev.target.value);
        this.state.wasteDraft.qty = Number.isFinite(value) && value > 0 ? value : 0;
    }

    onWasteReasonChange(ev) {
        this.state.wasteDraft.reason = ev.target.value || "";
    }

    async saveWaste() {
        if (this.state.wasteSaving) {
            return;
        }
        const draft = this.state.wasteDraft;
        if (!draft.productId || !draft.locationId || draft.qty <= 0) {
            this.showToast("Elige producto y ubicación, y captura una cantidad mayor a cero.");
            return;
        }
        if (!draft.reason) {
            this.showToast("Elige el motivo de la merma.");
            return;
        }
        if (draft.reason === "other" && !draft.reasonText.trim()) {
            this.showToast("Describe el motivo de la merma.");
            return;
        }
        this.state.wasteSaving = true;
        try {
            const result = await this.orm.call("pos.config", "lr_waste_log", [
                this.pos.config.id,
                {
                    product_id: draft.productId,
                    location_id: draft.locationId,
                    qty: draft.qty,
                    reason: draft.reason,
                    reason_text: draft.reasonText,
                    note: draft.note,
                    employee_id: this.employeeId(),
                },
            ]);
            this.state.wasteOpen = false;
            await this.load();
            this.showToast(`Merma ${result.name} registrada.`);
        } catch (error) {
            this.showToast(this.errorMessage(error));
        } finally {
            this.state.wasteSaving = false;
        }
    }

    // ------------------------------------------------------------------
    // Conteos
    // ------------------------------------------------------------------
    async openCount(locationId = null) {
        if (!this.orm || this.state.countLoading) {
            return;
        }
        const target =
            locationId ||
            this.state.countLocationId ||
            this.state.data?.locations?.[0]?.id ||
            0;
        if (!target) {
            this.showToast("No hay ubicaciones internas para contar.");
            return;
        }
        this.state.countLoading = true;
        try {
            const count = await this.orm.call("pos.config", "lr_count_open", [
                this.pos.config.id,
                target,
            ]);
            count.lines = (count.lines || []).map((line) => ({
                ...line,
                countedInput: "",
                touched: false,
            }));
            this.state.count = count;
            this.state.countLocationId = target;
            this.state.countOpen = true;
        } catch (error) {
            this.showToast(this.errorMessage(error));
        } finally {
            this.state.countLoading = false;
        }
    }

    closeCount() {
        if (this.state.countSaving) {
            return;
        }
        this.state.countOpen = false;
        this.state.count = null;
    }

    touchedCountLines() {
        return (this.state.count?.lines || []).filter((line) => line.touched);
    }

    onCountLocationChange(ev) {
        const locationId = parseInt(ev.target.value, 10) || 0;
        if (locationId === this.state.count?.location_id) {
            return;
        }
        if (this.touchedCountLines().length) {
            this.showToast("Guarda el conteo actual antes de cambiar de ubicación.");
            return;
        }
        this.openCount(locationId);
    }

    onCountedInput(line, ev) {
        line.countedInput = ev.target.value;
        line.touched = ev.target.value.trim() !== "";
    }

    async saveCount(silent = false) {
        const count = this.state.count;
        if (!count || this.state.countSaving) {
            return false;
        }
        const lines = this.touchedCountLines().map((line) => ({
            line_id: line.id,
            counted_qty: Number(line.countedInput || 0),
            reason: line.reason || "",
        }));
        if (!lines.length) {
            this.showToast("Captura al menos una cantidad contada.");
            return false;
        }
        this.state.countSaving = true;
        try {
            const data = await this.orm.call("pos.config", "lr_count_save", [
                this.pos.config.id,
                count.id,
                lines,
            ]);
            data.lines = (data.lines || []).map((line) => {
                const previous = count.lines.find((row) => row.id === line.id);
                return {
                    ...line,
                    countedInput: previous?.countedInput || "",
                    touched: Boolean(previous?.touched),
                };
            });
            this.state.count = data;
            if (!silent) {
                this.showToast("Conteo guardado.");
            }
            return true;
        } catch (error) {
            this.showToast(this.errorMessage(error));
            return false;
        } finally {
            this.state.countSaving = false;
        }
    }

    async applyCount() {
        const count = this.state.count;
        if (!count || this.state.countSaving) {
            return;
        }
        if (!this.touchedCountLines().length) {
            this.showToast("Captura al menos una cantidad contada.");
            return;
        }
        const saved = await this.saveCount(true);
        if (!saved) {
            return;
        }
        this.state.countSaving = true;
        try {
            await this.orm.call("pos.config", "lr_count_apply", [
                this.pos.config.id,
                count.id,
            ]);
            this.state.countOpen = false;
            this.state.count = null;
            await this.load();
            this.showToast("Conteo aplicado al inventario.");
        } catch (error) {
            this.showToast(this.errorMessage(error));
        } finally {
            this.state.countSaving = false;
        }
    }

    // ------------------------------------------------------------------
    // Reintento de eventos
    // ------------------------------------------------------------------
    pendingEvents() {
        return this.state.data?.events || [];
    }

    async retryEvent(event) {
        if (this.state.retrying) {
            return;
        }
        this.state.retrying = true;
        try {
            const state = await this.orm.call("pos.config", "lr_event_retry", [
                this.pos.config.id,
                event.id,
            ]);
            await this.load();
            this.showToast(
                state === "applied"
                    ? `Evento ${event.name} aplicado.`
                    : `El evento ${event.name} volvió a quedar en error.`
            );
        } catch (error) {
            this.showToast(this.errorMessage(error));
        } finally {
            this.state.retrying = false;
        }
    }

    async retryAll() {
        if (this.state.retrying) {
            return;
        }
        this.state.retrying = true;
        let applied = 0;
        let failed = 0;
        try {
            for (const event of this.pendingEvents()) {
                try {
                    const state = await this.orm.call("pos.config", "lr_event_retry", [
                        this.pos.config.id,
                        event.id,
                    ]);
                    if (state === "applied") {
                        applied += 1;
                    } else {
                        failed += 1;
                    }
                } catch {
                    failed += 1;
                }
            }
            await this.load();
            this.showToast(
                failed
                    ? `${applied} eventos aplicados, ${failed} siguen en error.`
                    : `${applied} eventos aplicados.`
            );
        } finally {
            this.state.retrying = false;
        }
    }

    back() {
        this.pos.navigate("FloorScreen");
    }

    refresh() {
        this.load();
    }
}

registry.category("pos_pages").add("LrInventoryScreen", {
    name: "LrInventoryScreen",
    component: LrInventoryScreen,
    route: `/pos/ui/${odoo.pos_config_id}/inventory`,
    params: {},
});
