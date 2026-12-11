/** @odoo-module **/
/*
 * La Recaída — avisos y errores legibles en el POS.
 *
 * El cajero no puede corregir lo que no entiende. Todo aviso de este módulo
 * lleva: qué pasó (título), el motivo en lenguaje de barra y qué hacer para
 * corregirlo. Los errores quedan fijos hasta que el cajero los cierre; los
 * avisos duran más que un toast normal para que se puedan leer.
 *
 * Los errores del servidor no se muestran crudos: se explican aquí y el
 * detalle técnico queda en la consola para el encargado o soporte.
 */

import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";
import { RPCError } from "@web/core/network/rpc";

const LEVELS = {
    error: { type: "danger", sticky: true, autocloseDelay: 0 },
    warning: { type: "warning", sticky: false, autocloseDelay: 12000 },
    success: { type: "success", sticky: false, autocloseDelay: 4000 },
    info: { type: "info", sticky: false, autocloseDelay: 6000 },
};

const USER_EXCEPTIONS = new Set([
    "odoo.exceptions.UserError",
    "odoo.exceptions.ValidationError",
    "odoo.exceptions.Warning",
]);

const ACCESS_EXCEPTIONS = new Set([
    "odoo.exceptions.AccessError",
    "odoo.exceptions.AccessDenied",
]);

const TECHNICAL_RE = /bad query|violates|Traceback|psycopg|odoo\.sql_db|relationship .* does not exist/i;

/*
 * El presentador no sabe donde se guardan los avisos: quien quiera
 * persistirlos registra un grabador (la_recaida_pos_ops lo hace). Asi el
 * branding no depende del modulo que almacena.
 */
let noticeRecorder = null;

export function setNoticeRecorder(recorder) {
    noticeRecorder = typeof recorder === "function" ? recorder : null;
}

function recordNotice(pos, level, detail) {
    if (!noticeRecorder || !pos || (level !== "error" && level !== "warning")) {
        return;
    }
    try {
        noticeRecorder(pos, { level, ...detail });
    } catch (error) {
        console.error("[La Recaída POS] no se pudo registrar el aviso", error);
    }
}

export function cleanText(value) {
    return String(value ?? "")
        .replace(/\s+/g, " ")
        .trim();
}

/** Mensaje del servidor, sin prefijos técnicos ni traceback. */
export function lrErrorText(error) {
    if (!error) {
        return "";
    }
    if (typeof error === "string") {
        return cleanText(error);
    }
    const data = error.data || {};
    let text = String(
        data.message || error.cause?.data?.message || error.cause?.message || error.message || ""
    );
    const tracebackAt = text.indexOf("Traceback (most recent call last)");
    if (tracebackAt >= 0) {
        text = text.slice(0, tracebackAt);
    }
    text = text.split(/\r?\n/).find((line) => line.trim()) || text;
    return cleanText(text)
        .replace(/^The operation cannot be completed:?\s*/i, "")
        .replace(/^Odoo Server Error\s*/i, "")
        .replace(/^Operación no permitida:?\s*/i, "");
}

/*
 * Traducciones de los errores que ya han frenado al bar: cada regla explica
 * el motivo y la corrección. El orden importa (lo específico primero).
 */
const RULES = [
    {
        re: /lr_order_type|Tipo de pedido/i,
        title: _t("Falta el tipo de pedido"),
        message: _t("La cuenta no se guardó porque no tiene tipo de pedido."),
        hint: _t(
            "Elige Mesa, Para llevar o Domicilio en el carrito y vuelve a enviar la cuenta."
        ),
    },
    {
        re: /Falta el campo requerido '([^']+)'/i,
        build: (match) => ({
            title: _t("Falta un dato obligatorio"),
            message: _t("Falta «%s» en la cuenta.", match[1]),
            hint: _t("Complétalo y vuelve a intentar."),
        }),
    },
    {
        re: /null value in column "([^"]+)"/i,
        build: (match) => ({
            title: _t("La cuenta llegó incompleta"),
            message: _t("El servidor rechazó la cuenta por un dato vacío (%s).", match[1]),
            hint: _t("Revisa el tipo de pedido y el cliente, y vuelve a enviar la cuenta."),
        }),
    },
    {
        re: /Solo un encargado|no tiene derechos|no autorizado|Access Error|permiso/i,
        build: (match, text) => ({
            title: _t("Permiso insuficiente"),
            message: text || _t("Esta acción requiere autorización de un encargado."),
            hint: _t("Pide a un encargado que la autorice e inténtalo de nuevo."),
        }),
    },
    {
        re: /(sesi[oó]n|session).*(cerrad|closed|no (hay|existe))|no hay (una )?sesi[oó]n|La caja est[aá] cerrada/i,
        title: _t("La caja está cerrada"),
        message: _t("No hay una sesión de caja abierta en esta terminal."),
        hint: _t("Abre la caja desde Punto de venta y repite la operación."),
    },
    {
        re: /existencias|sin stock|no hay suficiente|cantidad disponible|inventario/i,
        title: _t("Sin existencias suficientes"),
        message: _t("No hay unidades disponibles para completar la operación."),
        hint: _t("Ajusta la cantidad o avisa al encargado para reponer el producto."),
    },
    {
        re: /imprim|printer|impresora|socket|KDS/i,
        title: _t("No se pudo imprimir"),
        message: _t("La impresora o la pantalla de preparación no respondió."),
        hint: _t("Revisa que esté encendida y en red. El cobro no se bloquea por esto."),
    },
    {
        re: /dividir|split|cuenta hija|divisi[oó]n/i,
        title: _t("No se pudo dividir la cuenta"),
        message: _t("El servidor no aceptó la división de la cuenta."),
        hint: _t(
            "Actualiza la cuenta y vuelve a intentar; no cobres hasta que la división se guarde."
        ),
    },
    {
        re: /propina|tip amount/i,
        title: _t("No se pudo registrar la propina"),
        message: _t("El importe de la propina no se guardó."),
        hint: _t("Captura de nuevo la propina antes de cobrar."),
    },
    {
        re: /pago|payment|importe|redondeo/i,
        title: _t("No se pudo registrar el pago"),
        message: _t("El pago no se guardó en la cuenta."),
        hint: _t("Verifica el importe y el método de pago, y vuelve a cobrar."),
    },
    {
        re: /Failed to fetch|NetworkError|conexi[oó]n/i,
        title: _t("Sin conexión con el servidor"),
        message: _t("El POS no pudo comunicarse; la cuenta queda guardada en este equipo."),
        hint: _t("Espera a que vuelva la red y reintenta. Si dura, avisa al encargado."),
    },
];

/**
 * Explica un error para el cajero.
 * @returns {{title, message, hint, level, matched, technical}}
 */
export function lrExplainError(error) {
    const text = lrErrorText(error);
    const exceptionName = error?.exceptionName || "";
    for (const rule of RULES) {
        const match = text.match(rule.re);
        if (match) {
            const base = rule.build
                ? rule.build(match, text)
                : { title: rule.title, message: rule.message, hint: rule.hint };
            return { ...base, level: "error", matched: true };
        }
    }
    if (ACCESS_EXCEPTIONS.has(exceptionName)) {
        return {
            title: _t("Permiso insuficiente"),
            message: text || _t("Esta acción requiere autorización de un encargado."),
            hint: _t("Pide a un encargado que la autorice."),
            level: "error",
            matched: true,
        };
    }
    if (USER_EXCEPTIONS.has(exceptionName)) {
        return {
            title: _t("No se pudo completar la operación"),
            message: text || _t("El servidor rechazó la operación."),
            hint: _t("Corrige lo indicado y vuelve a intentar. Si persiste, avisa al encargado."),
            level: "error",
            matched: true,
        };
    }
    const technical = TECHNICAL_RE.test(text);
    return {
        title: _t("No se pudo completar la operación"),
        message:
            text && !technical && text.length <= 240
                ? text
                : _t("La operación no se guardó y la cuenta sigue como estaba."),
        hint: _t(
            "Vuelve a intentar. Si el problema sigue, avisa al encargado con la hora y lo que hacías."
        ),
        level: "error",
        matched: false,
        technical: technical ? text : "",
    };
}

/** Agrega un aviso legible. `level`: error | warning | success | info. */
export function lrNotify(
    pos,
    { level = "info", title = "", message = "", hint = "", technical = "", buttons = [] } = {}
) {
    const notification = pos?.notification;
    if (!notification) {
        console.error("[La Recaída POS] aviso sin servicio de notificaciones:", message);
        return;
    }
    const config = LEVELS[level] || LEVELS.info;
    const body = [message, hint].map(cleanText).filter(Boolean).join("\n");
    recordNotice(pos, level, {
        title: cleanText(title),
        message: cleanText(message),
        hint: cleanText(hint),
        technical: cleanText(technical),
    });
    return notification.add(body, {
        type: config.type,
        title: cleanText(title),
        sticky: config.sticky,
        autocloseDelay: config.autocloseDelay,
        className: `lr-notice lr-notice--${level}`,
        buttons: buttons || [],
    });
}

export function lrNotifyWarning(pos, message, { title = _t("Aviso"), hint = "" } = {}) {
    return lrNotify(pos, { level: "warning", title, message, hint });
}

/** Error con motivo y corrección; el detalle técnico solo va a consola. */
export function lrNotifyError(pos, error, { title = "", message = "", hint = "", buttons } = {}) {
    const explained = lrExplainError(error);
    if (error) {
        console.error("[La Recaída POS]", explained.technical || error);
    }
    return lrNotify(pos, {
        level: "error",
        title: title || explained.title,
        message: message || explained.message,
        hint: hint || explained.hint,
        technical:
            explained.technical ||
            String(error?.data?.debug || error?.stack || error?.message || error || ""),
        buttons,
    });
}

/*
 * Los errores RPC que ya sabemos explicar no vuelven a salir crudos ni en un
 * diálogo técnico: se muestran con el mismo formato legible. Lo que no está
 * mapeado sigue el camino nativo (diálogo del POS) para no ocultar fallos de
 * carga o de configuración.
 */
function posFromEnv(env) {
    try {
        const pos = env.services?.pos;
        return pos?.notification ? pos : null;
    } catch {
        return null;
    }
}

registry.category("error_handlers").add(
    "lr-readable-server-errors",
    (env, error, originalError) => {
        if (!(originalError instanceof RPCError)) {
            return false;
        }
        const explained = lrExplainError(originalError);
        const pos = posFromEnv(env);
        if (!explained.matched) {
            if (pos) {
                recordNotice(pos, "error", {
                    title: _t("Error del servidor"),
                    message: explained.message,
                    hint: explained.hint,
                    technical:
                        explained.technical ||
                        String(
                            originalError?.data?.debug ||
                                originalError?.message ||
                                originalError ||
                                ""
                        ),
                });
            }
            return false;
        }
        if (!pos) {
            return false;
        }
        lrNotifyError(pos, originalError);
        return true;
    },
    { sequence: 20 }
);

/*
 * Los errores que no son RPC (fallos del cliente) los pinta el POS con su
 * dialogo nativo: aqui solo se dejan registrados. Se devuelve false para no
 * cambiar la UI que ya conoce el cajero.
 */
registry.category("error_handlers").add(
    "lr-record-client-errors",
    (env, error, originalError) => {
        if (originalError instanceof RPCError) {
            return false;
        }
        const pos = posFromEnv(env);
        const message = cleanText(error?.message || originalError?.message || "");
        if (!pos || !message) {
            return false;
        }
        recordNotice(pos, "error", {
            title: _t("Error del cliente"),
            message,
            hint: "",
            technical: cleanText(
                error?.traceback || originalError?.stack || String(originalError || "")
            ),
        });
        return false;
    },
    { sequence: 90 }
);
