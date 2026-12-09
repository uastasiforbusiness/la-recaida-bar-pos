/** @odoo-module **/
/*
 * La Recaída Bar — Impresión, Inventario y Personal dentro del POS.
 * Antes el rail abría el backend en otra pestaña; ahora cada módulo consulta
 * sus datos en una pantalla propia, sin salir de la sesión de caja.
 */

import { Component, onMounted, onWillUpdateProps, proxy, t, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { KeepLast } from "@web/core/utils/concurrency";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";

const STATIONS = { bar: "Barra", kitchen: "Cocina" };

const num = (value) => Number(value || 0);
const qty = (value) => (Number.isInteger(num(value)) ? String(num(value)) : num(value).toFixed(2));
const displayName = (many2one) => (Array.isArray(many2one) ? many2one[1] : "—");

/**
 * Una entrada por módulo del rail que muestra datos: de qué modelo se lee,
 * qué columnas se pintan y cómo se traduce cada fila.
 */
export const LR_TOOL_SOURCES = {
    impresion: {
        title: "Impresión y Rutas",
        hint: "Impresoras ESC/POS que reciben las comandas de barra y cocina.",
        model: "kds.printer",
        fields: ["name", "station", "ip", "port", "auto_print", "active"],
        order: "station, name",
        empty: "No hay impresoras configuradas. Créalas en Punto de Venta > Impresoras KDS.",
        columns: ["Impresora", "Estación", "Dirección", "Automática", "Estado"],
        row: (record) => ({
            id: record.id,
            tone: record.active ? "ok" : "off",
            cells: [
                record.name || "Sin nombre",
                STATIONS[record.station] || record.station || "—",
                `${record.ip || "—"}:${record.port || 9100}`,
                record.auto_print ? "Sí" : "No",
                record.active ? "Activa" : "Inactiva",
            ],
        }),
    },
    inventario: {
        title: "Control de Stock",
        hint: "Existencias por ubicación interna de la compañía.",
        model: "stock.quant",
        fields: ["product_id", "location_id", "quantity", "reserved_quantity"],
        domain: [
            ["product_id", "!=", false],
            ["location_id.usage", "=", "internal"],
        ],
        order: "id desc",
        limit: 300,
        empty:
            "Sin existencias registradas. Activa el seguimiento de inventario en los productos para ver stock aquí.",
        columns: ["Producto", "Ubicación", "Cantidad", "Reservado", "Disponible"],
        row: (record) => ({
            id: record.id,
            tone: num(record.quantity) > 0 ? "ok" : "off",
            cells: [
                displayName(record.product_id),
                displayName(record.location_id),
                qty(record.quantity),
                qty(record.reserved_quantity),
                qty(num(record.quantity) - num(record.reserved_quantity)),
            ],
        }),
    },
    personal: {
        title: "Usuarios y Turnos",
        hint: "Personal de la compañía con su puesto y contacto.",
        model: "hr.employee.public",
        fields: ["name", "job_id", "department_id", "work_phone", "active"],
        order: "name",
        empty: "No hay empleados registrados en la compañía.",
        columns: ["Empleado", "Puesto", "Departamento", "Teléfono"],
        row: (record) => ({
            id: record.id,
            tone: record.active === false ? "off" : "ok",
            cells: [
                record.name || "—",
                displayName(record.job_id),
                displayName(record.department_id),
                record.work_phone || "—",
            ],
        }),
    },
};

export class LrToolsScreen extends Component {
    static template = "la_recaida_branding.LrToolsScreen";
    static storeOnOrder = false;
    props = useProps({ module: t.string() });

    setup() {
        this.pos = usePos();
        this.orm = this.pos.data?.orm ?? null;
        this.keepLast = new KeepLast();
        this.state = proxy({ rows: [], query: "", loading: false, error: "" });

        onMounted(() => this.load());
        onWillUpdateProps((nextProps) => {
            if (nextProps.module !== this.props.module) {
                this.state.query = "";
                this.state.rows = [];
                this.load(nextProps.module);
            }
        });
    }

    currentSource() {
        return LR_TOOL_SOURCES[this.props.module] || LR_TOOL_SOURCES.inventario;
    }

    visibleRows() {
        const query = this.state.query.trim().toLowerCase();
        if (!query) {
            return this.state.rows;
        }
        return this.state.rows.filter((row) =>
            row.cells.join(" ").toLowerCase().includes(query)
        );
    }

    onQueryInput(ev) {
        this.state.query = ev.target.value || "";
    }

    back() {
        this.pos.navigate("FloorScreen");
    }

    refresh() {
        this.load();
    }

    async load(moduleKey = this.props.module) {
        const source = LR_TOOL_SOURCES[moduleKey];
        if (!source) {
            return;
        }
        if (!this.orm) {
            this.state.error = "El servicio de datos del punto de venta no está disponible.";
            return;
        }
        this.state.loading = true;
        this.state.error = "";
        try {
            const records = await this.keepLast.add(
                this.orm.searchRead(source.model, source.domain || [], source.fields, {
                    order: source.order,
                    limit: source.limit || 200,
                })
            );
            this.state.rows = records.map(source.row);
        } catch (error) {
            this.state.rows = [];
            this.state.error =
                error?.data?.message ||
                error?.message ||
                "No se pudo cargar la información.";
        } finally {
            this.state.loading = false;
        }
    }
}

registry.category("pos_pages").add("LrToolsScreen", {
    name: "LrToolsScreen",
    component: LrToolsScreen,
    route: `/pos/ui/${odoo.pos_config_id}/module/{string:module}`,
    params: {},
});
