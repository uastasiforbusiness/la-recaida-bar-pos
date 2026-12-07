/** @odoo-module **/
/*
 * La Recaída Bar — pantalla separada de Catálogo y Precios ("Carta").
 * Permite consultar disponibilidad, buscar por nombre o precio, ajustar
 * precios, marcar agotados y crear productos sin mezclarse con la toma de órdenes.
 */

import { Component, onMounted, proxy } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";

function readStoreRecords(store) {
    if (!store) {
        return [];
    }
    if (typeof store.getAll === "function") {
        return [...store.getAll()];
    }
    if (typeof store.filter === "function") {
        return [...store.filter(() => true)];
    }
    return [...store];
}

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
            selectedId: null,
            isNew: false,
            activeCategoryId: 0,
            availFilter: "all",
            query: "",
            saving: false,
            loading: false,
            toast: "",
            draft: {
                id: null,
                name: "",
                list_price: 0,
                available_in_pos: true,
                categoryId: 0,
            },
        });

        this._loadFromPosMemory();

        onMounted(() => {
            this.loadCatalog();
        });
    }

    _loadFromPosMemory() {
        try {
            const posCategories = readStoreRecords(this.pos.models["pos.category"]).sort(
                (a, b) => ((a.sequence || 0) - (b.sequence || 0)) || (a.id - b.id)
            );
            this.state.categories = posCategories.map((c) => ({
                id: c.id,
                name: c.name || "",
            }));

            const memProducts = readStoreRecords(this.pos.models["product.template"]).sort(
                (a, b) => (a.name || "").localeCompare(b.name || "") || (a.id - b.id)
            );
            this.state.products = memProducts.map((p) => ({
                id: p.id,
                name: p.name || "",
                list_price: Number(p.list_price || 0),
                available_in_pos: p.available_in_pos !== false,
                pos_categ_ids: [...(p.pos_categ_ids || [])].map((c) => c?.id || c),
            }));

            if (this.state.products.length && !this.state.selectedId && !this.state.isNew) {
                this.selectProduct(this.state.products[0]);
            }
        } catch {
            // Mantiene el estado vacío si aún no se cargan los modelos en memoria.
        }
    }

    async loadCatalog() {
        if (!this.orm) {
            return;
        }
        this.state.loading = !this.state.products.length;
        try {
            const rows = await this.orm.searchRead(
                "product.template",
                [
                    ["sale_ok", "=", true],
                    ["type", "!=", "service"],
                ],
                ["id", "name", "list_price", "available_in_pos", "pos_categ_ids"],
                { order: "name asc" }
            );
            this.state.products = rows.map((r) => ({
                id: r.id,
                name: r.name || "",
                list_price: Number(r.list_price || 0),
                available_in_pos: Boolean(r.available_in_pos),
                pos_categ_ids: Array.isArray(r.pos_categ_ids) ? r.pos_categ_ids : [],
            }));

            if (this.state.products.length && !this.state.isNew) {
                const current = this.state.products.find((p) => p.id === this.state.selectedId);
                this.selectProduct(current || this.state.products[0]);
            }
        } catch {
            // Si falla la consulta al servidor, conserva los productos en memoria del POS.
        } finally {
            this.state.loading = false;
        }
    }

    getCategoryName(product) {
        const ids = product?.pos_categ_ids || [];
        if (!ids.length) {
            return "Sin categoría";
        }
        const cat = this.state.categories.find((c) => c.id === ids[0]);
        return cat ? cat.name : "General";
    }

    getFilteredProducts() {
        const q = (this.state.query || "").trim().toLowerCase();
        return this.state.products.filter((p) => {
            const matchCat =
                this.state.activeCategoryId === 0 ||
                p.pos_categ_ids.includes(this.state.activeCategoryId);
            const matchAvail =
                this.state.availFilter === "all" ||
                (this.state.availFilter === "active"
                    ? p.available_in_pos
                    : !p.available_in_pos);
            const matchQuery =
                !q ||
                (p.name || "").toLowerCase().includes(q) ||
                String(Math.round(p.list_price)).includes(q);
            return matchCat && matchAvail && matchQuery;
        });
    }

    formatPrice(value) {
        const num = Number(value || 0);
        return Number.isInteger(num) ? `$${num}` : `$${num.toFixed(2)}`;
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

    selectProduct(product) {
        this.state.isNew = false;
        this.state.selectedId = product.id;
        this.state.draft = {
            id: product.id,
            name: product.name,
            list_price: Number(product.list_price || 0),
            available_in_pos: Boolean(product.available_in_pos),
            categoryId: product.pos_categ_ids[0] || 0,
        };
    }

    startNewProduct() {
        this.state.isNew = true;
        this.state.selectedId = null;
        const defaultCat =
            this.state.activeCategoryId ||
            (this.state.categories[0] ? this.state.categories[0].id : 0);
        this.state.draft = {
            id: null,
            name: "",
            list_price: 0,
            available_in_pos: true,
            categoryId: defaultCat,
        };
    }

    adjustPrice(delta) {
        const next = Math.max(0, Number(this.state.draft.list_price || 0) + delta);
        this.state.draft.list_price = Math.round(next * 100) / 100;
    }

    onPriceInput(ev) {
        const val = parseFloat(ev.target.value);
        this.state.draft.list_price = Number.isFinite(val) && val >= 0 ? val : 0;
    }

    onCategoryChange(ev) {
        this.state.draft.categoryId = parseInt(ev.target.value, 10) || 0;
    }

    toggleDraftAvailability() {
        this.state.draft.available_in_pos = !this.state.draft.available_in_pos;
    }

    showToast(msg) {
        this.state.toast = msg;
        clearTimeout(this._toastTimer);
        this._toastTimer = setTimeout(() => {
            this.state.toast = "";
        }, 2600);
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
        if (!this.orm) {
            this.showToast("Servicio ORM no disponible.");
            return;
        }
        const name = (this.state.draft.name || "").trim();
        if (!name) {
            this.showToast("Escribe un nombre para el producto.");
            return;
        }
        const price = Math.max(0, Number(this.state.draft.list_price || 0));
        const categIds = this.state.draft.categoryId ? [this.state.draft.categoryId] : [];
        const vals = {
            name,
            list_price: price,
            available_in_pos: Boolean(this.state.draft.available_in_pos),
            pos_categ_ids: [[6, 0, categIds]],
        };

        this.state.saving = true;
        try {
            if (this.state.isNew) {
                const createdIds = await this.orm.create("product.template", [
                    {
                        ...vals,
                        type: "consu",
                        sale_ok: true,
                        taxes_id: [[6, 0, []]],
                        supplier_taxes_id: [[6, 0, []]],
                    },
                ]);
                const newId = Array.isArray(createdIds) ? createdIds[0] : createdIds;
                await this.loadCatalog();
                const created = this.state.products.find((p) => p.id === newId);
                if (created) {
                    this.selectProduct(created);
                }
                this.showToast("Producto creado en la carta.");
            } else if (this.state.draft.id) {
                await this.orm.write("product.template", [this.state.draft.id], vals);
                const item = this.state.products.find((p) => p.id === this.state.draft.id);
                if (item) {
                    item.name = name;
                    item.list_price = price;
                    item.available_in_pos = vals.available_in_pos;
                    item.pos_categ_ids = categIds;
                }
                this._syncPosMemory(this.state.draft.id, {
                    name,
                    list_price: price,
                    available_in_pos: vals.available_in_pos,
                });
                this.showToast("Cambios guardados.");
            }
        } catch (err) {
            const msg =
                err?.data?.message ||
                err?.message ||
                "Sin permisos para modificar el catálogo.";
            this.showToast(msg);
        } finally {
            this.state.saving = false;
        }
    }
}

registry.category("pos_pages").add("LrCatalogScreen", {
    name: "LrCatalogScreen",
    component: LrCatalogScreen,
    route: `/pos/ui/${odoo.pos_config_id}/catalog`,
    params: {},
});
