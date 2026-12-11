/** @odoo-module **/
/*
 * La Recaída Bar — Inventario dentro del POS.
 *
 * Lectura para usuarios POS; ajustes, mínimo y 86 solo encargado.
 * Pasa por `pos.config.lr_inventory_*`; el navegador no escribe stock.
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
