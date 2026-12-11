/** @odoo-module **/
/*
 * La Recaída — menús del POS con vigencia.
 *
 * El menú es una entidad propia (conjunto de categorías con fecha, día y
 * hora). Si `lr_menu_filter` está activo, la carta muestra solo las
 * categorías de los menús vigentes; sin menú vigente se mantiene la carta
 * completa para no bloquear la venta.
 */
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { CategorySelector } from "@point_of_sale/app/components/category_selector/category_selector";
import { LrSalonMenu } from "@la_recaida_branding/js/pos_sidebar";

const WEEKDAYS = [
    "sunday",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
];

function lrMenuIsCurrent(menu, now = new Date()) {
    if (!menu || menu.active === false) {
        return false;
    }
    if (!menu[WEEKDAYS[now.getDay()]]) {
        return false;
    }
    const pad = (value) => String(value).padStart(2, "0");
    const today = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
    if (menu.date_from && today < menu.date_from) {
        return false;
    }
    if (menu.date_to && today > menu.date_to) {
        return false;
    }
    const minutes = now.getHours() * 60 + now.getMinutes();
    const start = Math.round((menu.hour_from || 0) * 60);
    const end = Math.round((menu.hour_to === undefined ? 24 : menu.hour_to) * 60);
    if (start === end) {
        return true;
    }
    if (start < end) {
        return minutes >= start && minutes < end;
    }
    // Cruza la medianoche: cena de 18:00 a 02:00.
    return minutes >= start || minutes < end;
}

patch(PosStore.prototype, {
    _lrMenuIsCurrent(menu, now = new Date()) {
        return lrMenuIsCurrent(menu, now);
    },

    _lrActiveMenus() {
        const menus = this.models["lr.pos.menu"]?.getAll?.() || [];
        const now = new Date();
        return menus.filter((menu) => lrMenuIsCurrent(menu, now));
    },

    _lrAllowedCategoryIds() {
        if (!this.config.lr_menu_filter) {
            return null;
        }
        const active = this._lrActiveMenus();
        if (!active.length) {
            return null;
        }
        const allowed = new Set();
        for (const menu of active) {
            for (const raw of menu.category_ids || []) {
                const id = typeof raw === "object" ? raw.id : raw;
                const category = this.models["pos.category"].get(id);
                if (!category) {
                    continue;
                }
                allowed.add(category.id);
                for (const child of category.getAllChildren()) {
                    allowed.add(child.id);
                }
            }
        }
        return allowed;
    },

    filterExcludedProducts(products) {
        const filtered = super.filterExcludedProducts(products);
        const allowed = this._lrAllowedCategoryIds();
        if (!allowed) {
            return filtered;
        }
        return filtered.filter((product) =>
            (product.pos_categ_ids || []).some((category) => allowed.has(category.id))
        );
    },
});

patch(CategorySelector.prototype, {
    getCategoriesAndSub() {
        const categories = super.getCategoriesAndSub();
        const allowed = this.pos._lrAllowedCategoryIds();
        if (!allowed) {
            return categories;
        }
        return categories.filter((category) => allowed.has(category.id));
    },

    lrActiveMenuNames() {
        return this.pos
            ._lrActiveMenus()
            .map((menu) => menu.name)
            .join(" · ");
    },
});

patch(LrSalonMenu.prototype, {
    categories() {
        const categories = super.categories();
        const allowed = this.pos._lrAllowedCategoryIds();
        if (!allowed) {
            return categories;
        }
        return categories.filter((category) => allowed.has(category.id));
    },

    products() {
        const products = super.products();
        const allowed = this.pos._lrAllowedCategoryIds();
        if (!allowed) {
            return products;
        }
        return products.filter((product) =>
            (product.pos_categ_ids || []).some((category) =>
                allowed.has(typeof category === "number" ? category : category.id)
            )
        );
    },

    lrActiveMenuNames() {
        return this.pos
            ._lrActiveMenus()
            .map((menu) => menu.name)
            .join(" · ");
    },
});
