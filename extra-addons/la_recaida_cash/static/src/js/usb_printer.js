/** @odoo-module **/
/*
 * Impresora de recibos USB ESC/POS (POS80) del POS.
 *
 * Reutiliza `processCanvas` de epson_printer para rasterizar el ticket
 * (Floyd-Steinberg, canvas del recibo) y manda el raster en ESC/POS al
 * servidor, que escribe en el nodo USB con acuse de estado. El navegador no
 * toca el dispositivo.
 */
import { BasePrinter } from "@point_of_sale/app/utils/printer/base_printer";
import { processCanvas } from "@point_of_sale/app/utils/printer/epson_printer";
import { PosTicketPrinterPlugin } from "@point_of_sale/app/plugins/pos_ticket_printer_plugin";
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { lr_raster_to_escpos, lr_bytes_to_base64 } from "./lr_raster_escpos";

export class UsbEscposPrinter extends BasePrinter {
    setup({ printer, orm }) {
        super.setup({ printer });
        this.orm = orm;
    }

    getStyle() {
        const style = super.getStyle();
        if (Number(this.paperSize) === 80) {
            return { ...style, maxWidth: 576 };
        }
        return style;
    }

    async _callPrint(payloadB64, openCashbox = false) {
        const response = await this.orm.call("pos.printer", "lr_usb_receipt_print", [
            this.id,
            payloadB64,
            openCashbox,
        ]);
        return {
            result: Boolean(response?.ok),
            errorCode: response?.error || "",
            status: response?.status ?? null,
            canRetry: true,
        };
    }

    async sendPrintingJob(image) {
        if (!(image instanceof HTMLCanvasElement)) {
            return {
                result: false,
                errorCode: "ticket no soportado",
                status: null,
                canRetry: true,
            };
        }
        try {
            const processed = processCanvas(image);
            const xml = new DOMParser().parseFromString(processed, "application/xml");
            const element = xml.querySelector("image");
            const width = parseInt(element?.getAttribute("width"), 10);
            const height = parseInt(element?.getAttribute("height"), 10);
            const rasterB64 = (element?.textContent || "").trim();
            const payload = lr_raster_to_escpos(width, height, rasterB64);
            return await this._callPrint(lr_bytes_to_base64(payload), false);
        } catch (error) {
            return {
                result: false,
                errorCode: error?.data?.message || error?.message || "payload inválido",
                status: null,
                canRetry: true,
            };
        }
    }

    async openCashbox() {
        const result = await this._callPrint("", true);
        return result.result;
    }

    getResultsError(printResult) {
        const errorCode = printResult?.errorCode || "";
        let body;
        if (errorCode === "papel agotado") {
            body = _t("La impresora no tiene papel. Carga papel y reintenta.");
        } else if (errorCode === "impresora en error") {
            body = _t("La impresora está en error. Revisa la impresora y reintenta.");
        } else if (errorCode === "impresora fuera de línea") {
            body = _t("La impresora está desconectada o fuera de línea.");
        } else if (errorCode === "permiso denegado") {
            body = _t("El servidor no tiene permiso para escribir en la impresora USB.");
        } else if (errorCode === "ruta USB inválida") {
            body = _t("La ruta USB configurada para la impresora no es válida.");
        } else if (errorCode === "tiempo de espera agotado") {
            body = _t("La impresora no respondió a tiempo.");
        } else {
            body = _t("No se pudo imprimir el recibo: %s", errorCode || _t("error desconocido"));
        }
        return {
            successful: false,
            errorCode,
            status: printResult?.status ?? null,
            message: {
                title: _t("No se pudo imprimir"),
                body,
            },
            canRetry: true,
        };
    }
}

patch(PosTicketPrinterPlugin.prototype, {
    async createPrinterInstance(printer) {
        if (printer.printer_type === "lr_usb_escpos") {
            return new UsbEscposPrinter({ printer, orm: this.data.orm });
        }
        return super.createPrinterInstance(printer);
    },
});
