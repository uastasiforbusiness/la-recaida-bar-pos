/** @odoo-module **/
/*
 * La Recaída — registro persistente de avisos y errores del POS.
 *
 * El presentador (la_recaida_branding) avisa por medio de un grabador; aquí
 * se guardan en lr.pos.notice. La escritura nunca bloquea la caja:
 *  - la cola vive en localStorage y sobrevive a un F5,
 *  - se envía en lote, en segundo plano,
 *  - si el servidor no responde, se reintenta hasta 5 veces y se descarta,
 *  - un fallo al registrar jamas se muestra ni se vuelve a registrar.
 */

import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { setNoticeRecorder } from "@la_recaida_branding/js/notify";

const QUEUE_KEY = "lr_pos_notice_queue";
const MAX_QUEUE = 200;
const MAX_ATTEMPTS = 5;
const BATCH_SIZE = 20;
const FLUSH_DELAY = 1500;

let lastPos = null;
let flushTimer = null;
let flushing = false;

function readQueue() {
    try {
        const value = JSON.parse(localStorage.getItem(QUEUE_KEY) || "[]");
        return Array.isArray(value) ? value : [];
    } catch {
        return [];
    }
}

function writeQueue(items) {
    try {
        localStorage.setItem(QUEUE_KEY, JSON.stringify(items.slice(-MAX_QUEUE)));
    } catch {
        // localStorage lleno o bloqueado: se pierde el lote, nunca la venta.
    }
}

function currentScreen(pos) {
    try {
        return String(pos?.router?.currentScreen?.() || "");
    } catch {
        return "";
    }
}

function buildPayload(pos, detail) {
    const order = pos?.getOrder?.();
    return {
        level: detail.level,
        title: String(detail.title || ""),
        message: String(detail.message || ""),
        hint: String(detail.hint || ""),
        technical: String(detail.technical || ""),
        source: "pos",
        screen: currentScreen(pos),
        config_id: pos?.config?.id || 0,
        session_id: pos?.session?.id || 0,
        order_id: order?.id || 0,
        order_uuid: order?.uuid || "",
    };
}

function enqueue(pos, detail) {
    if (!detail?.title && !detail?.message) {
        return;
    }
    const queue = readQueue();
    queue.push({
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`,
        attempts: 0,
        payload: buildPayload(pos, detail),
    });
    writeQueue(queue);
    scheduleFlush(pos);
}

function scheduleFlush(pos) {
    if (!pos) {
        return;
    }
    lastPos = pos;
    clearTimeout(flushTimer);
    flushTimer = setTimeout(() => flushQueue(pos), FLUSH_DELAY);
}

async function flushQueue(pos) {
    if (flushing || !pos?.data?.orm || pos.data.network?.offline) {
        return;
    }
    const queue = readQueue();
    if (!queue.length) {
        return;
    }
    flushing = true;
    const batch = queue.slice(0, BATCH_SIZE);
    try {
        await pos.data.orm.call(
            "lr.pos.notice",
            "lr_log",
            [batch.map((item) => item.payload)]
        );
        const sentIds = new Set(batch.map((item) => item.id));
        writeQueue(readQueue().filter((item) => !sentIds.has(item.id)));
    } catch (error) {
        // Si el modelo no existe o el RPC falla, no se insiste en bucle:
        // cada aviso se reintenta en el siguiente aviso, al volver la red
        // o al recargar, y se descarta tras MAX_ATTEMPTS.
        const attempted = new Set(batch.map((item) => item.id));
        writeQueue(
            readQueue()
                .map((item) =>
                    attempted.has(item.id)
                        ? { ...item, attempts: item.attempts + 1 }
                        : item
                )
                .filter((item) => item.attempts < MAX_ATTEMPTS)
        );
        console.warn("[La Recaída POS] avisos sin enviar; se reintentaran", error);
    } finally {
        flushing = false;
        if (readQueue().length) {
            scheduleFlush(pos);
        }
    }
}

setNoticeRecorder((pos, detail) => enqueue(pos, detail));

window.addEventListener("pos-network-online", () => {
    if (lastPos) {
        flushQueue(lastPos);
    }
});

window.addEventListener("online", () => {
    if (lastPos) {
        flushQueue(lastPos);
    }
});

patch(PosStore.prototype, {
    async setup() {
        const result = await super.setup(...arguments);
        lastPos = this;
        flushQueue(this);
        return result;
    },
});
