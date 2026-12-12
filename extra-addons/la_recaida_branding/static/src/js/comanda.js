/** @odoo-module **/
/*
 * Estado de la comanda de una cuenta: qué líneas ya salieron a estación y
 * cuáles cambiaron desde el último envío.
 *
 * El POS no refresca las líneas locales al sincronizar (`missingRecursive`
 * descarta los registros que ya existen), así que `kds_sent_at` no aparece en
 * la línea recién enviada. El dispositivo guarda la cantidad enviada de cada
 * línea; las líneas que llegan del servidor ya enviadas traen `kds_sent_at` y
 * su cantidad es la que se imprimió (el delta se imprime al sincronizar).
 *
 * Solo las líneas con estación (`kds_station`) generan comanda: un producto
 * "Sin comanda" nunca queda pendiente de envío.
 */

export const LR_SENT_LINES_KEY = "lr_sent_order_lines";

// Cuentas recordadas por dispositivo: sobra con el turno en curso.
export const LR_SENT_CAP = 40;

function lineQty(line) {
    return line?.getQuantity ? line.getQuantity() : line?.qty || 0;
}

// Línea que aún no está en estación o que cambió después del último envío.
// `kds_station` lo calcula el servidor: una línea recién capturada no lo trae
// y cuenta como pendiente; `false` es "Sin comanda" y nunca se manda.
function needsSend(line, legend) {
    const qty = lineQty(line);
    if (qty <= 0 || line.kds_station === false) {
        return false;
    }
    const sent = legend[line.uuid];
    return sent === undefined ? !line.kds_sent_at : qty > sent;
}

// Un curso sin disparar todavía no salió: sus líneas son la siguiente
// comanda, así que no se registran como enviadas.
function courseFired(line) {
    return !line.course_id || Boolean(line.course_id.fired);
}

// Completa la leyenda con las líneas que el servidor ya tiene enviadas.
// Devuelve true cuando agregó entradas y hay que persistirlas.
export function fillLegend(order, legend) {
    let filled = false;
    for (const line of order?.lines || []) {
        if (line.kds_sent_at && line.uuid && legend[line.uuid] === undefined) {
            legend[line.uuid] = lineQty(line);
            filled = true;
        }
    }
    return filled;
}

// Líneas nuevas o con más cantidad que lo ya enviado.
export function pendingLines(order, legend) {
    return (order?.lines || []).filter((line) => needsSend(line, legend));
}

// Unidades que faltan por mandar (delta, no la cantidad total de la línea).
export function pendingQty(order, legend) {
    let total = 0;
    for (const line of pendingLines(order, legend)) {
        total += lineQty(line) - (legend[line.uuid] ?? 0);
    }
    return total;
}

// ¿La cuenta cambió desde el último envío? Líneas nuevas o aumentadas se
// mandan a estación; líneas borradas o disminuidas avisan cancelación parcial.
export function changedSinceSend(order, legend) {
    if (!Array.isArray(order?.lines) || !order.lines.length) {
        return false;
    }
    if (pendingLines(order, legend).length) {
        return true;
    }
    for (const [uuid, sent] of Object.entries(legend)) {
        const line = order.lines.find((candidate) => candidate.uuid === uuid);
        if (!line || lineQty(line) < sent) {
            return true;
        }
    }
    return false;
}

// Leyenda después de un envío: lo que el servidor marca enviado, con su
// cantidad. Las líneas de un curso sin disparar quedan pendientes.
export function legendFromOrder(order) {
    const legend = {};
    for (const line of order?.lines || []) {
        const qty = lineQty(line);
        if (line.uuid && line.kds_station !== false && qty > 0 && courseFired(line)) {
            legend[line.uuid] = qty;
        }
    }
    return legend;
}
