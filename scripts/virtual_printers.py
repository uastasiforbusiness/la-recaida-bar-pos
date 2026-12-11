"""Emula Barra/Cocina ESC-POS y Caja Epson ePOS para pruebas locales.

Puertos:
- 9100: panel web con los ultimos tickets.
- 9101: Barra, ESC/POS raw por TCP.
- 9102: Cocina, ESC/POS raw por TCP.
- 9103: Caja, Epson ePOS HTTP.

No requiere dependencias externas. Los ultimos 50 tickets de cada impresora se
conservan en TICKET_DIR (por defecto /data).
"""

from __future__ import annotations

import base64
import binascii
import html
import json
import logging
import os
import signal
import struct
import threading
import time
import zlib
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import BaseRequestHandler, ThreadingTCPServer
from typing import cast
from xml.etree import ElementTree

PRINTERS = {
    "bar": {"label": "Barra", "port": 9101, "protocol": "ESC/POS TCP"},
    "kitchen": {"label": "Cocina", "port": 9102, "protocol": "ESC/POS TCP"},
    "cash": {"label": "Caja", "port": 9103, "protocol": "Epson ePOS HTTP"},
}
MAX_RAW_BYTES = 4 * 1024 * 1024
MAX_HTTP_BYTES = 32 * 1024 * 1024
MAX_RASTER_PIXELS = 16 * 1024 * 1024
HISTORY_SIZE = 50
LOGGER = logging.getLogger("virtual-printers")


@dataclass(frozen=True)
class Ticket:
    ticket_id: str
    created: str
    kind: str
    text: str
    content: bytes
    files: tuple[str, ...]

    @property
    def content_type(self) -> str:
        return "image/png" if self.kind == "png" else "text/plain; charset=utf-8"


class TicketStore:
    def __init__(self, root: Path):
        self.root = root
        self._lock = threading.Lock()
        self._tickets: dict[str, deque[Ticket]] = {
            key: deque() for key in PRINTERS
        }
        for key in PRINTERS:
            (root / key).mkdir(parents=True, exist_ok=True)

    def add_escpos(self, printer: str, payload: bytes) -> Ticket:
        text = decode_escpos(payload)
        return self._add(printer, "text", text, text.encode(), payload, "escpos")

    def add_epos(self, payload: bytes) -> Ticket:
        kind, text, content = decode_epos(payload)
        return self._add("cash", kind, text, content, payload, "xml")

    def snapshot(self) -> dict[str, list[Ticket]]:
        with self._lock:
            return {key: list(tickets) for key, tickets in self._tickets.items()}

    def get(self, printer: str, ticket_id: str) -> Ticket | None:
        with self._lock:
            return next(
                (
                    ticket
                    for ticket in self._tickets.get(printer, ())
                    if ticket.ticket_id == ticket_id
                ),
                None,
            )

    def _add(
        self,
        printer: str,
        kind: str,
        text: str,
        content: bytes,
        raw: bytes,
        raw_extension: str,
    ) -> Ticket:
        ticket_id = str(time.time_ns())
        created = datetime.now().astimezone().strftime("%d/%m/%Y %H:%M:%S")
        display_extension = "png" if kind == "png" else "txt"
        raw_name = f"{ticket_id}.{raw_extension}"
        display_name = f"{ticket_id}.{display_extension}"
        ticket = Ticket(
            ticket_id=ticket_id,
            created=created,
            kind=kind,
            text=text,
            content=content,
            files=(raw_name, display_name),
        )
        directory = self.root / printer
        (directory / raw_name).write_bytes(raw)
        (directory / display_name).write_bytes(content)
        evicted = None
        with self._lock:
            tickets = self._tickets[printer]
            if len(tickets) == HISTORY_SIZE:
                evicted = tickets[-1]
            tickets.appendleft(ticket)
        if evicted:
            for filename in evicted.files:
                (directory / filename).unlink(missing_ok=True)
        LOGGER.info("%s: ticket %s (%d bytes)", printer, ticket_id, len(raw))
        return ticket


def decode_escpos(payload: bytes) -> str:
    output = bytearray()
    index = 0
    while index < len(payload):
        value = payload[index]
        if value == 0x1B and index + 1 < len(payload):
            command = payload[index + 1]
            if command in {0x21, 0x2D, 0x33, 0x45, 0x4D, 0x61, 0x74}:
                index += 3
            elif command == 0x70:
                index += 5
            else:
                index += 2
        elif value == 0x1D and index + 1 < len(payload):
            command = payload[index + 1]
            index += 3 if command in {0x21, 0x56} else 2
        elif value in {0x00, 0x10}:
            index += 1
        else:
            output.append(value)
            index += 1
    text = output.decode("cp437", errors="replace").replace("\r", "\n")
    return "\n".join(line.rstrip() for line in text.splitlines()).strip() or (
        "Comando ESC/POS recibido sin texto."
    )


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def decode_epos(payload: bytes) -> tuple[str, str, bytes]:
    root = ElementTree.fromstring(payload)
    images = [element for element in root.iter() if _local_name(element.tag) == "image"]
    if images:
        image = images[0]
        width = int(image.attrib["width"])
        height = int(image.attrib["height"])
        png = raster_to_png(width, height, "".join((image.text or "").split()))
        text = f"Recibo ePOS de {width} x {height} pixeles."
        if len(images) > 1:
            text += f" Se muestra la primera de {len(images)} imagenes."
        return "png", text, png
    texts = [
        "".join(element.itertext()).strip()
        for element in root.iter()
        if _local_name(element.tag) == "text" and "".join(element.itertext()).strip()
    ]
    text = "\n".join(texts) or "Comando ePOS recibido: corte o pulso de cajon simulado."
    return "text", text, text.encode()


def raster_to_png(width: int, height: int, encoded: str) -> bytes:
    if width < 1 or height < 1 or width * height > MAX_RASTER_PIXELS:
        raise ValueError("Dimensiones de imagen ePOS no validas")
    try:
        source = base64.b64decode(encoded, validate=True)
    except binascii.Error as exc:
        raise ValueError("Imagen ePOS base64 no valida") from exc
    expected = (width * height + 7) // 8
    if len(source) != expected:
        raise ValueError("Longitud de imagen ePOS no valida")

    row_size = (width + 7) // 8
    scanlines = bytearray()
    for y in range(height):
        row = bytearray(row_size)
        for x in range(width):
            pixel = y * width + x
            black = (source[pixel // 8] >> (7 - pixel % 8)) & 1
            if not black:
                row[x // 8] |= 0x80 >> (x % 8)
        if width % 8:
            row[-1] |= (1 << (8 - width % 8)) - 1
        scanlines.append(0)
        scanlines.extend(row)

    def chunk(name: bytes, data: bytes) -> bytes:
        checksum = zlib.crc32(name + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", checksum)

    header = struct.pack(">IIBBBBB", width, height, 1, 0, 0, 0, 0)
    return b"".join(
        (
            b"\x89PNG\r\n\x1a\n",
            chunk(b"IHDR", header),
            chunk(b"IDAT", zlib.compress(bytes(scanlines), level=6)),
            chunk(b"IEND", b""),
        )
    )


class RawPrinterServer(ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, port: int, store: TicketStore, printer: str):
        self.store = store
        self.printer = printer
        super().__init__(("0.0.0.0", port), RawPrinterHandler)


class RawPrinterHandler(BaseRequestHandler):
    @property
    def raw_server(self) -> RawPrinterServer:
        return cast(RawPrinterServer, self.server)

    def handle(self):
        chunks = []
        size = 0
        self.request.settimeout(10)
        try:
            while size <= MAX_RAW_BYTES:
                chunk = self.request.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
        except TimeoutError:
            pass
        if not chunks or size > MAX_RAW_BYTES:
            LOGGER.warning("%s: paquete vacio o demasiado grande", self.raw_server.printer)
            return
        self.raw_server.store.add_escpos(self.raw_server.printer, b"".join(chunks))


class VirtualHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, port: int, store: TicketStore, epos: bool = False):
        self.store = store
        self.epos = epos
        super().__init__(("0.0.0.0", port), VirtualHTTPHandler)


class VirtualHTTPHandler(BaseHTTPRequestHandler):
    @property
    def virtual_server(self) -> VirtualHTTPServer:
        return cast(VirtualHTTPServer, self.server)

    def _headers(self, status: int, content_type: str, length: int):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()

    def _bytes(self, status: int, content_type: str, content: bytes):
        self._headers(status, content_type, len(content))
        self.wfile.write(content)

    def _epos_response(self, success: bool, code: str = ""):
        success_text = "true" if success else "false"
        body = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
            "<s:Body>"
            '<response xmlns="http://www.epson-pos.com/schemas/2011/03/epos-print" '
            f'success="{success_text}" code="{html.escape(code)}" status="0" />'
            "</s:Body></s:Envelope>"
        ).encode()
        self._bytes(200, "text/xml; charset=utf-8", body)

    def do_OPTIONS(self):  # noqa: N802
        self._headers(204, "text/plain", 0)

    def do_POST(self):  # noqa: N802
        if (
            not self.virtual_server.epos
            or self.path.split("?", 1)[0] != "/cgi-bin/epos/service.cgi"
        ):
            self._bytes(404, "text/plain; charset=utf-8", b"Ruta no encontrada")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length < 1 or length > MAX_HTTP_BYTES:
            self.close_connection = True
            self._epos_response(False, "EXTRERR")
            return
        payload = self.rfile.read(length)
        try:
            self.virtual_server.store.add_epos(payload)
        except (ElementTree.ParseError, KeyError, TypeError, ValueError) as exc:
            LOGGER.warning("Caja: peticion ePOS rechazada: %s", exc)
            self._epos_response(False, "EXTRERR")
            return
        self._epos_response(True)

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/health":
            body = json.dumps({"status": "ok", "printers": list(PRINTERS)}).encode()
            self._bytes(200, "application/json", body)
            return
        if path == "/" and not self.virtual_server.epos:
            self._bytes(
                200,
                "text/html; charset=utf-8",
                dashboard(self.virtual_server.store).encode(),
            )
            return
        parts = path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "ticket" and parts[2].isdigit():
            ticket = self.virtual_server.store.get(parts[1], parts[2])
            if ticket:
                self._bytes(200, ticket.content_type, ticket.content)
                return
        self._bytes(404, "text/plain; charset=utf-8", b"No encontrado")


def dashboard(store: TicketStore) -> str:
    sections = []
    snapshots = store.snapshot()
    for key, printer in PRINTERS.items():
        tickets = snapshots[key]
        if tickets:
            rows = []
            for index, ticket in enumerate(tickets):
                content = (
                    f'<img src="/ticket/{key}/{ticket.ticket_id}" alt="Ticket de Caja">'
                    if ticket.kind == "png"
                    else f"<pre>{html.escape(ticket.text)}</pre>"
                )
                rows.append(
                    f'<details {"open" if index == 0 else ""}>'
                    f"<summary>{html.escape(ticket.created)} - {ticket.ticket_id}</summary>"
                    f"{content}</details>"
                )
            ticket_html = "".join(rows)
        else:
            ticket_html = '<p class="empty">Sin tickets. Envia una prueba desde el POS.</p>'
        sections.append(
            f'<section id="{key}"><h2>{printer["label"]}</h2>'
            f'<p>Puerto {printer["port"]} - {printer["protocol"]} - '
            f"{len(tickets)} ticket(s)</p>{ticket_html}</section>"
        )
    return """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="5">
<title>Impresoras virtuales - La Recaida</title>
<style>
:root { color-scheme: light dark; font-family: system-ui, sans-serif; }
body { max-width: 1400px; margin: 2rem auto; padding: 0 1rem; }
main { display: grid; grid-template-columns: repeat(auto-fit,minmax(300px,1fr)); gap: 1rem; }
section { border: 1px solid #888; border-radius: .5rem; padding: 1rem; min-width: 0; }
h1,h2,p { margin-top: 0; } details { margin: .6rem 0; } summary { cursor: pointer; }
pre,img { background: white; color: black; box-sizing: border-box; width: 100%; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; padding: 1rem; font: 14px monospace; }
img { display: block; max-width: 512px; margin: auto; image-rendering: pixelated; }
.empty { opacity: .7; }
</style></head><body>
<h1>Impresoras virtuales - La Recaida</h1>
<p>Solo pruebas. Esta pagina se actualiza cada 5 segundos.</p>
<main>""" + "".join(sections) + "</main></body></html>"


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    store = TicketStore(Path(os.environ.get("TICKET_DIR", "/data")))
    servers = [
        RawPrinterServer(9101, store, "bar"),
        RawPrinterServer(9102, store, "kitchen"),
        VirtualHTTPServer(9103, store, epos=True),
        VirtualHTTPServer(9100, store),
    ]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        LOGGER.info("Escuchando en puerto %d", server.server_address[1])
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    stop.wait()
    for server in servers:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
