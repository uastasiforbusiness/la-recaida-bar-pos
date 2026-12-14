"""Tests del traductor ePOS -> ESC/POS (scripts/epos_usb_bridge.py).

Los fixtures de `fixtures/epos/` tienen la forma exacta que manda el driver de
Odoo 20: sobre SOAP con `<image>` (raster del canvas) + `<cut type="feed">`, o
un `<pulse>` suelto para la gaveta. Cuando haya una captura real del POS, se
reemplazan con `--dump-dir` y los tests siguen valiendo.
"""

import base64
import http.client
import importlib.util
import json
import pathlib
import socket
import sys
import threading
import unittest

_spec = importlib.util.spec_from_file_location(
    "epos_usb_bridge", pathlib.Path(__file__).with_name("epos_usb_bridge.py")
)
assert _spec is not None and _spec.loader is not None
bridge = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = bridge  # dataclasses necesita el modulo registrado
_spec.loader.exec_module(bridge)

FIXTURES = pathlib.Path(__file__).with_name("fixtures") / "epos"
PREFIX = bridge.ESC_INIT + bridge.CP437


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def envelope(inner: str) -> bytes:
    return (
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>'
        '<epos-print xmlns="http://www.epson-pos.com/schemas/2011/03/epos-print">'
        + inner
        + "</epos-print></s:Body></s:Envelope>"
    ).encode()


def raster_block(payload: bytes) -> tuple[int, int, bytes]:
    start = payload.index(b"\x1d\x76\x30\x00")
    header = payload[start + 4 : start + 8]
    rows = header[0] | header[1] << 8
    height = header[2] | header[3] << 8
    body = payload[start + 8 :]
    return rows, height, body[: rows * height]


class TranslateRaster(unittest.TestCase):
    def test_recibo_80_centrado_y_corte(self):
        payload, ignored = bridge.translate(fixture("recibo_80.xml"))
        self.assertEqual(ignored, [])
        self.assertTrue(payload.startswith(PREFIX))
        rows, height, data = raster_block(payload)
        self.assertEqual((rows, height), (72, 120))  # 576 puntos de cabezal
        self.assertEqual(len(data), 72 * 120)
        first_row = data[:72]
        # (576 - 512) / 2 = 32 puntos de margen = 4 bytes en cero.
        self.assertEqual(first_row[:4], b"\x00" * 4)
        self.assertNotEqual(first_row[4:], b"\x00" * 68)
        self.assertTrue(payload.endswith(b"\x1b\x64\x04\x1d\x56\x41\x00"))

    def test_recibo_58_centrado(self):
        payload, _ignored = bridge.translate(fixture("recibo_58.xml"))
        rows, height, data = raster_block(payload)
        self.assertEqual((rows, height), (72, 90))
        first_row = data[:72]
        # (576 - 360) / 2 = 108 -> se redondea a 104 puntos = 13 bytes.
        self.assertEqual(first_row[:13], b"\x00" * 13)
        self.assertNotEqual(first_row[13], 0)

    def test_raster_ancho_no_multiplo_de_8(self):
        # 13 x 3 pixeles, todos negros: 39 bits empaquetados corridos.
        raw = bytes([0xFF, 0xFF, 0xFF, 0xFF, 0x80])
        payload, _ignored = bridge.translate(
            envelope(
                f'<image width="13" height="3">{base64.b64encode(raw).decode()}</image>'
            )
        )
        rows, height, data = raster_block(payload)
        self.assertEqual((rows, height), (72, 3))
        self.assertEqual(data[:2], b"\xff\xf8")
        self.assertEqual(data[2:72], b"\x00" * 70)

    def test_raster_invalido_falla_ruidoso(self):
        # Mejor error visible que un recibo en blanco: el cajero reintenta.
        with self.assertRaises(ValueError):
            bridge.translate(envelope('<image width="8" height="8">no-base64!</image>'))


class TranslateOther(unittest.TestCase):
    def test_pulso_de_gaveta(self):
        payload, _ignored = bridge.translate(fixture("pulso.xml"))
        self.assertEqual(payload, PREFIX + b"\x1b\x70\x00\x19\xfa")

    def test_pulso_pin_5(self):
        payload, _ignored = bridge.translate(fixture("pulso.xml"), drawer_pin=1)
        self.assertEqual(payload, PREFIX + b"\x1b\x70\x01\x19\xfa")

    def test_texto_acentos_y_corte_parcial(self):
        payload, _ignored = bridge.translate(fixture("texto.xml"))
        self.assertIn("LA RECAIDA BAR".encode("cp437"), payload)
        self.assertIn("Recibo de prueba \u00f1".encode("cp437"), payload)
        self.assertIn(b"\x1b\x45\x01", payload)
        self.assertIn(b"\x1b\x45\x00", payload)
        self.assertIn(b"\x1b\x64\x03", payload)
        self.assertTrue(payload.endswith(b"\x1d\x56\x42\x00"))

    def test_etiquetas_desconocidas_se_reportan(self):
        payload, ignored = bridge.translate(
            envelope('<barcode type="ean13">123</barcode><pulse/>')
        )
        self.assertEqual(ignored, ["barcode"])
        self.assertIn(b"\x1b\x70", payload)


class BridgeBehaviour(unittest.TestCase):
    def test_duplicado_dentro_de_la_ventana(self):
        payload = fixture("recibo_80.xml")
        b = bridge.Bridge(dry_run=True, dedupe_window=60)
        first = b.handle(payload)
        second = b.handle(payload)
        self.assertTrue(first.ok)
        self.assertFalse(first.duplicate)
        self.assertTrue(second.ok)
        self.assertTrue(second.duplicate)
        self.assertEqual(b.printed, 1)
        self.assertEqual(b.duplicates, 1)

    def test_payloads_distintos_imprimen(self):
        b = bridge.Bridge(dry_run=True, dedupe_window=60)
        self.assertTrue(b.handle(fixture("recibo_80.xml")).ok)
        self.assertTrue(b.handle(fixture("recibo_58.xml")).ok)
        self.assertTrue(b.handle(fixture("pulso.xml")).ok)
        self.assertEqual(b.printed, 3)

    def test_error_no_guarda_hash(self):
        class Fallando(bridge.Bridge):
            fallos = 2

            def _write(self, payload):
                if self.fallos:
                    self.fallos -= 1
                    return "impresora ausente"
                return ""

        b = Fallando(dry_run=False, dedupe_window=60)
        payload = fixture("recibo_80.xml")
        self.assertEqual(b.handle(payload).code, "EXTRERR")
        self.assertFalse(b.handle(payload).duplicate)
        self.assertTrue(b.handle(payload).ok)
        self.assertEqual(b.printed, 1)
        self.assertEqual(b.errors, 2)

    def test_ventana_vencida_no_bloquea(self):
        payload = fixture("pulso.xml")
        b = bridge.Bridge(dry_run=True, dedupe_window=0.01)
        self.assertTrue(b.handle(payload).ok)
        b._seen.clear()
        self.assertFalse(b.handle(payload).duplicate)

    def test_xml_invalido(self):
        b = bridge.Bridge(dry_run=True)
        self.assertEqual(b.handle(b"<x").code, "EXTRERR")
        self.assertEqual(b.errors, 1)

    def test_peticion_vacia(self):
        b = bridge.Bridge(dry_run=True)
        self.assertEqual(b.handle(envelope("")).code, "EXTRERR")

    def test_dispositivo_ausente(self):
        b = bridge.Bridge(device="/nonexistent/pos80", dry_run=False)
        result = b.handle(fixture("pulso.xml"))
        self.assertFalse(result.ok)
        self.assertEqual(result.code, "EXTRERR")
        self.assertFalse(b.health()["device_present"])


class HttpSurface(unittest.TestCase):
    def setUp(self):
        self.bridge = bridge.Bridge(dry_run=True)
        self.server = bridge.serve(self.bridge, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _post(self, body: bytes):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("POST", bridge.EPOS_PATH + "?devid=local_printer&timeout=5000", body)
        response = conn.getresponse()
        payload = response.read()
        conn.close()
        return response, payload

    def test_post_responde_soap_y_cors(self):
        response, payload = self._post(fixture("recibo_80.xml"))
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Access-Control-Allow-Origin"), "*")
        self.assertIn(b'success="true"', payload)

    def test_preflight_options(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request(
            "OPTIONS",
            bridge.EPOS_PATH,
            headers={
                "Origin": "https://192.168.1.8:8443",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Private-Network": "true",
            },
        )
        response = conn.getresponse()
        response.read()
        conn.close()
        self.assertEqual(response.status, 204)
        self.assertEqual(
            response.getheader("Access-Control-Allow-Private-Network"), "true"
        )

    def test_health(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/health")
        response = conn.getresponse()
        data = json.loads(response.read())
        conn.close()
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["printed"], 0)

    def test_post_vacio_no_imprime(self):
        response, payload = self._post(b"")
        self.assertEqual(response.status, 200)
        self.assertIn(b'success="false"', payload)
        self.assertEqual(self.bridge.printed, 0)

    def test_ruta_incorrecta(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("POST", "/otra", b"x")
        response = conn.getresponse()
        response.read()
        conn.close()
        self.assertEqual(response.status, 404)


class Arranque(unittest.TestCase):
    """El servicio debe morir con error claro si el puerto esta ocupado."""

    def test_puerto_ocupado_sale_con_codigo_98(self):
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen(1)
            port = busy.getsockname()[1]
            with self.assertLogs("epos-usb-bridge", level="ERROR") as logs:
                code = bridge.main(
                    ["--host", "127.0.0.1", "--port", str(port), "--dry-run"]
                )
        self.assertEqual(code, bridge.EXIT_PORT_BUSY)
        self.assertIn("ocupado", "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
