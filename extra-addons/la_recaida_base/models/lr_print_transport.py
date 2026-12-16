"""Envío ESC/POS por nodos USB (usblp) compartido por KDS y Caja.

El kernel sólo confirma que el driver aceptó los bytes; no hay acuse de
impresión real. Por eso se lee el estado del dispositivo con LPGETSTATUS
(0x060b) antes y después de escribir, y se devuelven errores concretos
("papel agotado", "impresora en error", ...) en vez de un booleano.

Bits de usblp verificados en `drivers/usb/class/usblp.c` y
`include/uapi/linux/lp.h`:
- LP_POUTPA (0x20): 1 = papel agotado.
- LP_PERRORP (0x08): activo bajo; 0 = error de impresora.
- LP_PSELECD (0x10): 1 = seleccionada/en línea.
"""

from __future__ import annotations

import errno
import fcntl
import os
import re
import select
import struct
import time

# Solo nodos de dispositivo: la ruta se configura desde la UI y nunca puede
# servir para escribir archivos arbitrarios del contenedor.
USB_DEVICE_RE = re.compile(r"^/dev/(?:usb/lp|ttyUSB|ttyACM|lp)\d+$")

LPGETSTATUS = 0x060B
LP_PERRORP = 0x08
LP_PSELECD = 0x10
LP_POUTPA = 0x20

_IGNORED_FSYNC_ERRORS = {
    errno.EINVAL,
    errno.ENOTSUP,
    getattr(errno, "EOPNOTSUPP", errno.ENOTSUP),
}


def _lp_status(fd):
    """Lee el byte de estado de usblp; None si el nodo no lo soporta."""
    buf = bytearray(struct.pack("I", 0))
    try:
        fcntl.ioctl(fd, LPGETSTATUS, buf)
    except OSError:
        return None
    return struct.unpack("I", bytes(buf))[0] & 0xFF


def _status_error(status):
    if status is None:
        return None
    # LP_POUTPA tiene prioridad: con papel agotado también falta PERRORP.
    if status & LP_POUTPA:
        return "papel agotado"
    if not status & LP_PERRORP:
        return "impresora en error"
    if not status & LP_PSELECD:
        return "impresora fuera de línea"
    return None


def _error_text(exc):
    if isinstance(exc, PermissionError) or getattr(exc, "errno", None) == errno.EACCES:
        return "permiso denegado"
    return str(exc)


def lr_send_escpos(path: str, payload: bytes, timeout_s: float = 5.0) -> dict:
    """Entrega `payload` al nodo USB y devuelve `{ok, error, status}`.

    `ok=True` significa "entregado al driver", no "impreso": el estado final
    se relee con LPGETSTATUS y se devuelve tal cual.
    """
    if not isinstance(path, str) or not USB_DEVICE_RE.match(path):
        return {"ok": False, "error": "ruta USB inválida", "status": None}
    try:
        fd = os.open(path, os.O_WRONLY | os.O_NOCTTY | os.O_CLOEXEC)
    except OSError as exc:
        return {"ok": False, "error": _error_text(exc), "status": None}

    try:
        status = _lp_status(fd)
        blocked = _status_error(status)
        if blocked:
            return {"ok": False, "error": blocked, "status": status}

        view = memoryview(payload or b"")
        written = 0
        deadline = time.monotonic() + max(float(timeout_s), 0.1)
        while written < len(view):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return {
                    "ok": False,
                    "error": "tiempo de espera agotado",
                    "status": status,
                }
            try:
                _, ready, _ = select.select([], [fd], [], remaining)
            except (OSError, ValueError) as exc:
                return {"ok": False, "error": _error_text(exc), "status": status}
            if not ready:
                return {
                    "ok": False,
                    "error": "tiempo de espera agotado",
                    "status": status,
                }
            try:
                chunk = os.write(fd, view[written:])
            except OSError as exc:
                return {"ok": False, "error": _error_text(exc), "status": status}
            if chunk <= 0:
                return {
                    "ok": False,
                    "error": "escritura incompleta",
                    "status": status,
                }
            written += chunk

        try:
            os.fsync(fd)
        except OSError as exc:
            # usblp no implementa fsync (EINVAL); los bytes ya están en el driver.
            if exc.errno not in _IGNORED_FSYNC_ERRORS:
                return {"ok": False, "error": _error_text(exc), "status": status}
        final_status = _lp_status(fd)
        return {
            "ok": True,
            "error": "",
            "status": final_status if final_status is not None else status,
        }
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
