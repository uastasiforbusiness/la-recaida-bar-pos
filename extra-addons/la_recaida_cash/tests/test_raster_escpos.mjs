import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(
    new URL("../static/src/js/lr_raster_escpos.js", import.meta.url),
    "utf8"
);
const moduleUrl = `data:text/javascript;base64,${Buffer.from(source).toString("base64")}`;
const { lr_bytes_to_base64, lr_raster_to_escpos } = await import(moduleUrl);

function hex(bytes) {
    return Buffer.from(bytes).toString("hex");
}

test("raster 8x1 negro en el primer punto", () => {
    // ePOS: 8x1, primer pixel negro (bit MSB = 1).
    const rasterB64 = Buffer.from([0x80]).toString("base64");
    const output = lr_raster_to_escpos(8, 1, rasterB64);
    assert.equal(hex(output), "1b401d76300001000100801b64061d5600");
    assert.equal(lr_bytes_to_base64(output), Buffer.from(output).toString("base64"));
});

test("raster ancho no multiplo de 8 reparte bits en filas alineadas", () => {
    // 13x3 todos negros: 39 bits corridos (ultimos 7 bits en 1 y el 40 en 0).
    const sourceBytes = Buffer.from([0xff, 0xff, 0xff, 0xff, 0xfe]);
    const output = lr_raster_to_escpos(13, 3, sourceBytes.toString("base64"));
    assert.equal(hex(output.slice(6, 10)), "02000300"); // 2 bytes por fila, 3 filas
    assert.equal(
        hex(output.slice(10, 16)),
        "fff8fff8fff8"
    );
});

test("raster alto se divide en bloques de 200 filas", () => {
    const output = lr_raster_to_escpos(8, 300, Buffer.alloc(300).toString("base64"));
    assert.equal(hex(output.slice(0, 10)), "1b401d7630000100c800");
    assert.equal(hex(output.slice(210, 218)), "1d76300001006400");
    assert.equal(output.length, 2 + 2 * 8 + 300 + 6);
});

test("raster invalido falla ruidoso", () => {
    assert.throws(() => lr_raster_to_escpos(8, 1, "AAAA"));
    assert.throws(() => lr_raster_to_escpos(0, 1, ""));
});
