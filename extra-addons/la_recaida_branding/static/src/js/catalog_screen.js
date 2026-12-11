/** @odoo-module **/
/*
 * La Recaída Bar — Carta y precios.
 *
 * Lectura y escritura pasan por `pos.config.lr_catalog_*`:
 *  - permisos de encargado en servidor
 *  - impuesto por defecto al crear
 *  - múltiples categorías POS
 *  - costo, código de barras, imagen y archivar
 */

import { Component, onMounted, onWillUnmount, proxy } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { errorMessage, initial as initialOf } from "@la_recaida_branding/js/utils";

const MAX_IMAGE_BYTES = 2 * 1024 * 1024;

export class LrCatalogScreen extends Component {
    static template = "la_recaida_branding.LrCatalogScreen";
    static storeOnOrder = false;

    setup() {
        this.pos = usePos();
        this.orm = this.pos.data?.orm;
        this._toastTimer = null;
        this.state = proxy({
            products: [],
            categories: [],
            taxes: [],
            defaultTaxIds: [],
            currency: "$",
            canEdit: false,
            selectedId: null,
            isNew: false,
            activeCategoryId: 0,
            availFilter: "all",
            query: "",
            saving: false,
            loading: false,
            toast: "",
            draft: this.blankDraft(),
        });
        onMounted(() => this.loadCatalog());
        onWillUnmount(() => clearTimeout(this._toastTimer));
    }

    blankDraft() {
        return {
            id: null,
            name: "",
            list_price: 0,
            standard_price: 0,
            barcode: "",
            available_in_pos: true,
            active: true,
            categoryIds: [],
            taxIds: [],
            image: false,
            newImage: false,
        };
    }

    async loadCatalog() {
        if (!this.orm) {
            this.showToast("Servicio ORM no disponible.");
            return;
        }
        this.state.loading = true;
        try {
            const data = await this.orm.call("pos.config", "lr_catalog_data", [
                this.pos.config.id,
            ]);
            this.state.products = data.products;
            this.state.categories = data.categories;
            this.state.taxes = data.taxes;
            this.state.defaultTaxIds = data.default_tax_ids;
            this.state.currency = data.currency;
            this.state.canEdit = data.can_edit;
            if (this.state.isNew) {
                return;
            }
            const current = this.state.products.find((p) => p.id === this.state.selectedId);
            if (current) {
                this.selectProduct(current);
            } else if (this.state.products.length) {
                this.selectProduct(this.state.products[0]);
            } else {
                this.state.selectedId = null;
                this.state.draft = this.blankDraft();
            }
        } catch (error) {
            this.showToast(errorMessage(error, "No se pudo cargar la carta."));
        } finally {
            this.state.loading = false;
        }
    }

    getCategoryName(product) {
        const ids = product?.pos_categ_ids || [];
        if (!ids.length) {
            return "Sin categoría";
        }
        const names = ids
            .map((id) => this.state.categories.find((c) => c.id === id)?.name)
            .filter(Boolean);
        return names.length ? names.join(" · ") : "General";
    }

    getFilteredProducts() {
        const query = (this.state.query || "").trim().toLowerCase();
        return this.state.products.filter((product) => {
            const categoryIds = product.pos_categ_ids || [];
            const matchCategory =
                this.state.activeCategoryId === 0 ||
                categoryIds.includes(this.state.activeCategoryId);
            const archived = !product.active;
            if (this.state.availFilter === "archived") {
                if (!archived) {
                    return false;
                }
            } else if (archived) {
                return false;
            }
            const matchAvailability =
                this.state.availFilter === "all" ||
                (this.state.availFilter === "active"
                    ? product.available_in_pos
                    : !product.available_in_pos);
            const matchQuery =
                !query ||
                (product.name || "").toLowerCase().includes(query) ||
                String(Math.round(product.list_price)).includes(query) ||
                (product.barcode || "").toLowerCase().includes(query);
            return matchCategory && matchAvailability && matchQuery;
        });
    }

    formatPrice(value) {
        const amount = Number(value || 0);
        return Number.isInteger(amount) ? `$${amount}` : `$${amount.toFixed(2)}`;
    }

    initial(name) {
        return initialOf(name);
    }

    hasCategory(categoryId) {
        return this.state.draft.categoryIds.includes(categoryId);
    }

    hasTax(taxId) {
        return this.state.draft.taxIds.includes(taxId);
    }

    setAvailFilter(value) {
        this.state.availFilter = value;
    }

    setCategory(categoryId) {
        this.state.activeCategoryId = categoryId;
    }

    onQueryInput(ev) {
        this.state.query = ev.target.value || "";
    }

    onNameInput(ev) {
        this.state.draft.name = ev.target.value || "";
    }

    onBarcodeInput(ev) {
        this.state.draft.barcode = ev.target.value || "";
    }

    onPriceInput(ev) {
        const value = parseFloat(ev.target.value);
        this.state.draft.list_price = Number.isFinite(value) && value >= 0 ? value : 0;
    }

    onCostInput(ev) {
        if (!this.state.canEdit) {
            return;
        }
        const value = parseFloat(ev.target.value);
        this.state.draft.standard_price =
            Number.isFinite(value) && value >= 0 ? value : 0;
    }

    selectProduct(product) {
        this.state.isNew = false;
        this.state.selectedId = product.id;
        this.state.draft = {
            id: product.id,
            name: product.name || "",
            list_price: Number(product.list_price || 0),
            standard_price: this.state.canEdit
                ? Number(product.standard_price || 0)
                : 0,
            barcode: product.barcode || "",
            available_in_pos: Boolean(product.available_in_pos),
            active: Boolean(product.active),
            categoryIds: [...(product.pos_categ_ids || [])],
            taxIds: [...(product.taxes_id || [])],
            image: product.image || false,
            newImage: false,
        };
    }

    startNewProduct() {
        if (!this.state.canEdit) {
            return;
        }
        this.state.isNew = true;
        this.state.selectedId = null;
        const defaultCategory = this.state.activeCategoryId || 0;
        this.state.draft = {
            ...this.blankDraft(),
            categoryIds: defaultCategory ? [defaultCategory] : [],
            taxIds: [...this.state.defaultTaxIds],
        };
    }

    toggleCategory(categoryId) {
        const ids = new Set(this.state.draft.categoryIds);
        if (ids.has(categoryId)) {
            ids.delete(categoryId);
        } else {
            ids.add(categoryId);
        }
        this.state.draft.categoryIds = [...ids];
    }

    toggleTax(taxId) {
        const ids = new Set(this.state.draft.taxIds);
        if (ids.has(taxId)) {
            ids.delete(taxId);
        } else {
            ids.add(taxId);
        }
        this.state.draft.taxIds = [...ids];
    }

    adjustPrice(delta) {
        const next = Math.max(0, Number(this.state.draft.list_price || 0) + delta);
        this.state.draft.list_price = Math.round(next * 100) / 100;
    }

    toggleDraftAvailability() {
        this.state.draft.available_in_pos = !this.state.draft.available_in_pos;
    }

    onImage(ev) {
        const file = ev.target.files?.[0];
        if (!file) {
            return;
        }
        if (file.size > MAX_IMAGE_BYTES) {
            this.showToast("La imagen no puede superar 2 MB.");
            return;
        }
        const reader = new FileReader();
        reader.onload = () => {
            const result = String(reader.result || "");
            this.state.draft.newImage = result.split(",")[1] || false;
            this.state.draft.image = result || false;
        };
        reader.readAsDataURL(file);
    }

    showToast(message) {
        this.state.toast = message;
        clearTimeout(this._toastTimer);
        this._toastTimer = setTimeout(() => {
            this.state.toast = "";
        }, 3000);
    }

    _syncPosMemory(productId, vals) {
        const posRecord = this.pos.models["product.template"]?.get(productId);
        if (!posRecord) {
            return;
        }
        if (typeof vals.name === "string") {
            posRecord.name = vals.name;
        }
        if (typeof vals.list_price === "number") {
            posRecord.list_price = vals.list_price;
        }
        if (typeof vals.available_in_pos === "boolean") {
            posRecord.available_in_pos = vals.available_in_pos;
        }
    }

    async saveDraft() {
        if (!this.orm || this.state.saving) {
            return;
        }
        if (!this.state.canEdit) {
            this.showToast("Solo un encargado puede modificar la carta.");
            return;
        }
        const name = (this.state.draft.name || "").trim();
        if (!name) {
            this.showToast("Escribe un nombre para el producto.");
            return;
        }
        const vals = {
            name,
            list_price: Math.max(0, Number(this.state.draft.list_price || 0)),
            barcode: this.state.draft.barcode || "",
            available_in_pos: Boolean(this.state.draft.available_in_pos),
            pos_categ_ids: [...this.state.draft.categoryIds],
            taxes_id: [...this.state.draft.taxIds],
        };
        if (this.state.canEdit) {
            vals.standard_price = Math.max(
                0,
                Number(this.state.draft.standard_price || 0)
            );
        }
        if (this.state.draft.newImage) {
            vals.image_1920 = this.state.draft.newImage;
        }
        const isNew = !this.state.draft.id;
        this.state.saving = true;
        try {
            const productId = await this.orm.call("pos.config", "lr_catalog_save", [
                this.pos.config.id,
                this.state.draft.id || false,
                vals,
            ]);
            this.state.isNew = false;
            this.state.selectedId = productId;
            await this.loadCatalog();
            this._syncPosMemory(productId, vals);
            this.showToast(isNew ? "Producto creado." : "Cambios guardados.");
        } catch (error) {
            this.showToast(errorMessage(error, "No se pudo cargar la carta."));
        } finally {
            this.state.saving = false;
        }
    }

    back() {
        this.pos.navigate("FloorScreen");
    }

    archiveProduct() {
        if (!this.state.canEdit || !this.state.draft.id) {
            return;
        }
        const productId = this.state.draft.id;
        const archiving = Boolean(this.state.draft.active);
        this.pos.dialog.add(ConfirmationDialog, {
            title: archiving ? "Archivar producto" : "Reactivar producto",
            body: archiving
                ? "El producto saldrá de la carta. No se borra su historial."
                : "El producto volverá a estar disponible en la carta.",
            confirmLabel: archiving ? "Archivar" : "Reactivar",
            cancelLabel: "Cancelar",
            cancel: () => {},
            backdrop: true,
            confirm: async () => {
                try {
                    await this.orm.call("pos.config", "lr_catalog_archive", [
                        this.pos.config.id,
                        productId,
                        archiving,
                    ]);
                    this.state.selectedId = null;
                    await this.loadCatalog();
                    this._syncPosMemory(productId, { available_in_pos: !archiving });
                    this.showToast(
                        archiving ? "Producto archivado." : "Producto reactivado."
                    );
                } catch (error) {
                    this.showToast(errorMessage(error, "No se pudo cargar la carta."));
                }
            },
        });
    }
}

registry.category("pos_pages").add("LrCatalogScreen", {
    name: "LrCatalogScreen",
    component: LrCatalogScreen,
    route: `/pos/ui/${odoo.pos_config_id}/catalog`,
    params: {},
});
