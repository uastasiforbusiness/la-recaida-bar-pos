/** @odoo-module **/
/*
 * Convierte el raster monocromo de ePOS (1 bit por punto, MSB primero, bits
 * corridos entre filas) al comando `GS v 0` de ESC/POS (1 = punto negro).
 * Misma regla que `raster_to_png` de scripts/virtual_printers.py, pero sin
 * invertir: en ESC/POS el bit 1 imprime.
 */

export function lr_raster_to_escpos(width, height, rasterB64) {
    const w = Number(width);
    const h = Number(height);
    if (!Number.isInteger(w) || !Number.isInteger(h) || w < 1 || h < 1) {
        throw new Error("Dimensiones de raster invalidas");
    }
    const binary = atob(rasterB64 || "");
    const source = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) {
        source[i] = binary.charCodeAt(i);
    }
    const expected = Math.ceil((w * h) / 8);
    if (source.length !== expected) {
        throw new Error("Longitud de raster invalida");
    }
    const bytesPerRow = Math.ceil(w / 8);
    const scanlines = new Uint8Array(bytesPerRow * h);
    for (let y = 0; y < h; y++) {
        for (let x = 0; x < w; x++) {
            const index = y * w + x;
            const black = (source[index >> 3] >> (7 - (index & 7))) & 1;
            if (black) {
                scanlines[y * bytesPerRow + (x >> 3)] |= 0x80 >> (x & 7);
            }
        }
    }
    // Algunos clones POS80 no respetan yH y cortan el raster en 255 filas.
    // Se emite en bloques de 200 filas; el bloque final puede ser menor.
    const maxRows = 200;
    const chunks = Math.ceil(h / maxRows);
    const output = new Uint8Array(2 + chunks * 8 + scanlines.length + 6);
    let offset = 0;
    output.set([0x1b, 0x40], offset);
    offset += 2;
    for (let start = 0; start < h; start += maxRows) {
        const rows = Math.min(maxRows, h - start);
        output.set(
            [
                0x1d,
                0x76,
                0x30,
                0x00,
                bytesPerRow & 0xff,
                (bytesPerRow >> 8) & 0xff,
                rows & 0xff,
                (rows >> 8) & 0xff,
            ],
            offset
        );
        offset += 8;
        output.set(
            scanlines.subarray(start * bytesPerRow, (start + rows) * bytesPerRow),
            offset
        );
        offset += rows * bytesPerRow;
    }
    // Avance antes del corte para que la ultima linea (pie) pase la cuchilla.
    output.set([0x1b, 0x64, 0x06], offset);
    offset += 3;
    output.set([0x1d, 0x56, 0x00], offset);
    return output;
}

export function lr_bytes_to_base64(bytes) {
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
        binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
}
