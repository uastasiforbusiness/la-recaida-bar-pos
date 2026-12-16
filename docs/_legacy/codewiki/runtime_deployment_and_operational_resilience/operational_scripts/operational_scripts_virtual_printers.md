# Virtual Printers (Emuladores de Impresión)

## Introducción

Este módulo agrupa las **herramientas operativas de impresión simulada** del POS de
La Recaída Bar. Permite validar de punta a punta el flujo de impresión (comandas de
barra/cocina y recibos de caja) **sin hardware físico**, y registrar las impresoras
virtuales en Odoo mediante el ORM.

Dos piezas complementarias:

| Componente | Archivo | Rol |
| --- | --- | --- |
| **Emulador de impresoras** | `scripts/virtual_printers.py` | Servicio sin dependencias externas que escucha en 4 puertos: panel web de tickets, dos impresoras ESC/POS raw por TCP (Barra y Cocina) y una impresora Epson ePOS por HTTP/XML (Caja). |
| **Configurador ORM** | `scripts/configure_virtual_printers.py` | Script de `odoo shell` que crea/actualiza los registros `kds.printer` y `pos.printer` apuntando a las IP/puertos del emulador. |

> **Alcance:** es una utilidad de **pruebas locales**. No sustituye al bridge
> real de impresión (ver [epos USB bridge](operational_scripts_epos_usb_bridge.md))
> ni a la impresión nativa del POS en producción.

El módulo se ubica dentro de los scripts operativos del despliegue:
[operational_scripts](../operational_scripts.md) → *virtual printers*.

---

## Arquitectura

```mermaid
flowchart LR
    subgraph Browser["Navegador del POS (terminal)"]
        POS["POS Odoo 20"]
    end

    subgraph Odoo["Contenedor odoo"]
        KC["kds.printer / kds.print.job"]
        RC["pos.printer (epson_epos)"]
    end

    subgraph VP["Servicio docker virtual-printers"]
        P9100["Panel web :9100<br/>GET / , GET /health , GET /ticket/..."]
        P9101["RawPrinterServer :9101<br/>Barra ESC/POS"]
        P9102["RawPrinterServer :9102<br/>Cocina ESC/POS"]
        P9103["VirtualHTTPServer :9103<br/>Caja Epson ePOS"]
        STORE["TicketStore<br/>deque x50 + archivos en /data"]
    end

    POS -->|"sync / comandas"| KC
    KC -->|"TCP raw ESC/POS"| P9101
    KC -->|"TCP raw ESC/POS"| P9102
    POS -->|"POST XML ePOS (CORS)"| P9103
    P9101 --> STORE
    P9102 --> STORE
    P9103 --> STORE
    STORE --> P9100
    RC -.->|"configura ip:puerto"| P9103
```

### Puertos y protocolos

Definidos en el diccionario `PRINTERS` de `scripts/virtual_printers.py` y publicados
por el servicio `virtual-printers` de `docker-compose.yml`:

| Puerto | Clave | Etiqueta | Protocolo | Consumidor en Odoo |
| --- | --- | --- | --- | --- |
| `9100` | — (panel) | Panel web | HTTP (`GET /`, `/health`, `/ticket/<printer>/<id>`) | Operador / healthcheck |
| `9101` | `bar` | Barra | ESC/POS raw sobre TCP | `kds.printer` estación `bar` |
| `9102` | `kitchen` | Cocina | ESC/POS raw sobre TCP | `kds.printer` estación `kitchen` |
| `9103` | `cash` | Caja | Epson ePOS HTTP (`POST /cgi-bin/epos/service.cgi`) | `pos.printer` tipo `epson_epos` |

---

## Componentes de `scripts/virtual_printers.py`

```mermaid
classDiagram
    class TicketStore {
        +root: Path
        +add_escpos(printer, payload) Ticket
        +add_epos(payload) Ticket
        +snapshot() dict
        +get(printer, ticket_id) Ticket
        -_add(printer, kind, text, content, raw, ext) Ticket
    }
    class Ticket {
        <<frozen dataclass>>
        +ticket_id: str
        +created: str
        +kind: str
        +text: str
        +content: bytes
        +files: tuple
        +content_type: str
    }
    class RawPrinterServer {
        +store: TicketStore
        +printer: str
    }
    class RawPrinterHandler {
        +handle()
    }
    class VirtualHTTPServer {
        +store: TicketStore
        +epos: bool
    }
    class VirtualHTTPHandler {
        +do_GET()
        +do_POST()
        +do_OPTIONS()
    }
    RawPrinterServer --> RawPrinterHandler
    RawPrinterServer --> TicketStore
    VirtualHTTPServer --> VirtualHTTPHandler
    VirtualHTTPServer --> TicketStore
    TicketStore --> Ticket
```

### `Ticket`

`@dataclass(frozen=True)` que representa un trabajo de impresión capturado.

- `ticket_id`: `str(time.time_ns())`, actúa también como nombre de archivo.
- `created`: marca de tiempo local `dd/mm/AAAA HH:MM:SS`.
- `kind`: `text` o `png`.
- `text`: representación legible (texto decodificado ESC/POS o resumen del XML ePOS).
- `content`: bytes renderizables (texto UTF-8 o PNG).
- `files`: par de nombres en disco, `(<id>.escpos|xml, <id>.txt|png)`.
- `content_type`: `image/png` si `kind == "png"`, si no `text/plain; charset=utf-8`.

### `TicketStore`

Almacén híbrido en memoria + disco.

- Crea un subdirectorio por impresora (`<root>/bar`, `<root>/kitchen`, `<root>/cash`)
  al construirse.
- Mantiene `HISTORY_SIZE = 50` tickets por impresora en un `deque` (más reciente
  en el índice 0 vía `appendleft`). Al superar el límite expulsa el más antiguo
  y borra sus archivos con `unlink(missing_ok=True)`.
- Escritura en disco: payload crudo (`raw_extension` = `escpos`/`xml`) y contenido
  derivado (`txt`/`png`).
- `_lock` es un `threading.Lock` que protege las estructuras en memoria; el acceso
  a disco ocurre antes de tomar el lock.
- `snapshot()` devuelve una copia inmutable por impresora para renderizar el panel.

### `RawPrinterServer` / `RawPrinterHandler`

- `ThreadingTCPServer` con `daemon_threads` y `allow_reuse_address`, ligado a
  `0.0.0.0:<puerto>` y con la clave de impresora (`bar` / `kitchen`) inyectada.
- `handle()` lee el socket en bloques de 64 KB con **timeout de 10 s**;
  - si la conexión no envía datos o el acumulado supera `MAX_RAW_BYTES` (4 MiB)
    registra un warning y descarta el paquete;
  - en caso contrario delega en `TicketStore.add_escpos`.
- El modelo de "lectura hasta EOF" encaja con el cliente KDS, que abre un socket,
  escribe la comanda y cierra (ver
  [la_recaida_kds_addon](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md)).

### `VirtualHTTPServer` / `VirtualHTTPHandler`

`ThreadingHTTPServer` con dos configuraciones de la misma clase: `epos=True`
(puerto 9103, solo API ePOS) y `epos=False` (puerto 9100, panel web + descarga de
tickets).

Rutas servidas:

| Método | Ruta | Servidor | Comportamiento |
| --- | --- | --- | --- |
| `OPTIONS` | cualquiera | ambos | `204` con cabeceras CORS. |
| `POST` | `/cgi-bin/epos/service.cgi` | solo `epos=True` | Decodifica el XML; responde sobre SOAP con `success="true"`/`"false"` y `code="EXTRERR"` en error. Otras rutas → `404`. |
| `GET` | `/health` | ambos | `{"status": "ok", "printers": [...]}` (usado por el healthcheck de Docker). |
| `GET` | `/` | solo `epos=False` | Panel HTML con los últimos tickets (refresco automático cada 5 s). |
| `GET` | `/ticket/<printer>/<id>` | ambos | Devuelve `content` con el `content_type` del ticket; `404` si no existe. |

Detalles relevantes de `do_POST`:

- Valida `Content-Length`: si es `< 1` o `> MAX_HTTP_BYTES` (32 MiB) cierra la
  conexión y responde `success="false" code="EXTRERR"`.
- Los errores de parseo (`ElementTree.ParseError`, `KeyError`, `TypeError`,
  `ValueError` — p. ej. dimensiones o base64 de imagen inválidos) se traducen a
  la misma respuesta de error, sin propagar excepciones al hilo.
- Las cabeceras incluyen `Access-Control-Allow-Origin: *`,
  `Access-Control-Allow-Private-Network: true` y `X-Content-Type-Options: nosniff`.
  Esto es **funcionalmente necesario**: el navegador del POS llama directamente a
  `http://<ip>:9103/cgi-bin/epos/service.cgi` desde el contexto del terminal, que
  es un origen distinto y, además, una petición de red privada.

### Decodificación de payloads

```mermaid
flowchart TD
    A["payload ESC/POS"] --> B{"decode_escpos"}
    B -->|"salta ESC 0x1B + cmd<br/>(3 o 5 bytes segun cmd)"| B
    B -->|"salta GS 0x1D + cmd"| B
    B -->|"descarta 0x00 / 0x10"| B
    B -->|"acumula resto"| C["decode cp437<br/>normaliza CR y trim"]
    C --> D["Ticket kind=text"]

    E["payload ePOS XML"] --> F{"decode_epos"}
    F -->|"contiene nodo image"| G["raster_to_png(width, height, base64)"]
    G --> H["Ticket kind=png"]
    F -->|"sin image"| I["une nodos text"]
    I --> J["Ticket kind=text"]
```

- **`decode_escpos(payload)`**: recorrido manual de bytes que descarta secuencias de
  comando ESC/POS (`ESC 0x21/0x2D/0x33/0x45/0x4D/0x61/0x74` de 3 bytes, `ESC 0x70` de
  5, `GS 0x21/0x56` de 3, resto de `ESC`/`GS` de 2), ignora `0x00`/`0x10`, decodifica
  el resto como `cp437` (compatible con los acentos españoles que emite el KDS) y
  devuelve un texto con líneas recortadas. Si no queda texto, emite
  `"Comando ESC/POS recibido sin texto."`.
- **`decode_epos(payload)`**: parsea el XML. Si hay nodos `image` (comparación por
  *local name*, tolerando namespaces), toma la primera, valida `width`/`height` y
  convierte el ráster monocromo empaquetado en base64 a PNG; si hay más de una
  imagen lo indica en el texto. Si no hay imágenes, concatena los nodos `text` o
  cae al mensaje de corte/pulso de cajón simulado.
- **`raster_to_png(width, height, encoded)`**: construcción **manual** del PNG
  (firma, `IHDR`, `IDAT` con `zlib.compress(level=6)`, `IEND`) para no depender de
  Pillow. Valida `width*height <= MAX_RASTER_PIXELS` (16 Mi pixels), que el base64
  sea estricto y que la longitud sea exactamente `(width*height+7)//8`; invierte el
  bit negro→blanco (fondo blanco) y rellena los bits sobrantes del último byte de
  cada fila.

### `dashboard(store)`

Genera el HTML del panel (`:9100`): una `<section>` por impresora con etiqueta,
puerto, protocolo y número de tickets; los tickets se renderizan como `<details>`
(el más reciente abierto) con `<pre>` para texto o `<img>` para PNG, servidos desde
`/ticket/<printer>/<id>`. Incluye `<meta http-equiv="refresh" content="5">` y
escapa todo el contenido con `html.escape`.

### `main()`

1. Configura `logging` a nivel `INFO` con logger `virtual-printers`.
2. Crea el `TicketStore` en `TICKET_DIR` (por defecto `/data`).
3. Levanta los 4 servidores (9101, 9102, 9103 ePOS, 9100 panel) en hilos daemon.
4. Instala manejadores de `SIGTERM`/`SIGINT` que liberan un `threading.Event`;
   el hilo principal espera y luego ejecuta `shutdown()` + `server_close()` en
   orden, garantizando un apagado limpio del contenedor.

### Límites y constantes

| Constante | Valor | Efecto |
| --- | --- | --- |
| `MAX_RAW_BYTES` | 4 MiB | Tamaño máximo de un paquete ESC/POS entrante. |
| `MAX_HTTP_BYTES` | 32 MiB | `Content-Length` máximo aceptado en el ePOS HTTP. |
| `MAX_RASTER_PIXELS` | 16 Mi pixels | Cota anti-DoS al reconstruir un PNG ePOS. |
| `HISTORY_SIZE` | 50 | Tickets retenidos en memoria y en disco por impresora. |
| Timeout del socket raw | 10 s | Cota de lectura por conexión ESC/POS. |

---

## Flujos de datos

### Comanda ESC/POS (Barra / Cocina)

```mermaid
sequenceDiagram
    participant POS as "POS (navegador)"
    participant KDS as "kds.printer / kds.print.job"
    participant RAW as "RawPrinterServer :9101/:9102"
    participant ST as "TicketStore"
    participant UI as "Panel :9100"

    POS->>KDS: sync de orden / comanda
    KDS->>KDS: _queue_ticket encola job pending (postcommit)
    KDS->>RAW: connect, write payload ESC/POS, close
    RAW->>ST: add_escpos(printer, payload)
    ST->>ST: decode_escpos devuelve texto cp437
    ST->>ST: escribe id.escpos e id.txt en /data/impresora
    ST-->>UI: snapshot para el dashboard
    UI-->>UI: refresco automatico cada 5 s
```

### Recibo de Caja ePOS

```mermaid
sequenceDiagram
    participant POS as "Navegador POS"
    participant E as "VirtualHTTPHandler :9103"
    participant ST as "TicketStore"

    POS->>E: OPTIONS /cgi-bin/epos/service.cgi (CORS)
    E-->>POS: 204 + Access-Control-Allow-*
    POS->>E: POST /cgi-bin/epos/service.cgi (XML ePOS)
    E->>E: valida Content-Length (1 .. 32 MiB)
    E->>ST: add_epos(payload)
    ST->>ST: decode_epos / raster_to_png
    ST-->>E: Ticket (text o png)
    E-->>POS: 200 SOAP success="true"
    Note over E,POS: En error responde success="false" code="EXTRERR"
```

---

## Configurador ORM: `scripts/configure_virtual_printers.py`

Script pensado para ejecutarse con `odoo shell`, no como servicio. Registra en la
base de datos las tres impresoras virtuales que consumen el emulador.

### Invocación

```bash
CONFIRM_DESTRUCTIVE=1 docker compose exec \
    -e CONFIRM_DESTRUCTIVE=1 -e VIRTUAL_PRINTER_HOST=192.168.1.8 \
    odoo odoo shell -d odoo_pos --no-http < scripts/configure_virtual_printers.py
```

### Variables de entorno

| Variable | Requerida | Default | Descripción |
| --- | --- | --- | --- |
| `VIRTUAL_PRINTER_HOST` | Sí | — | IP del host que publica los puertos del emulador. Se valida con `ipaddress.ip_address`; si no es una IP válida el script termina con `SystemExit`. |
| `POS_CONFIG_ID` | No | `2` | `pos.config` destino. Si no existe (`.exists()` falso) el script aborta. |
| `CONFIRM_DESTRUCTIVE` | No | — | Solo con el valor exacto `1` se escriben cambios. En cualquier otro caso el script hace un recorrido de solo lectura y sale con código `0`. |

### Registros que gestiona

```mermaid
flowchart TD
    ENV["VIRTUAL_PRINTER_HOST<br/>POS_CONFIG_ID<br/>CONFIRM_DESTRUCTIVE"] --> HOST["valida IP"]
    HOST --> CFG["pos.config(id)"]
    CFG --> DRY{"CONFIRM_DESTRUCTIVE == 1 ?"}
    DRY -->|"no"| OUT["imprime estado actual y sale 0"]
    DRY -->|"si"| KDS["upsert kds.printer<br/>VIRTUAL Barra (bar, 9101)<br/>VIRTUAL Cocina (kitchen, 9102)"]
    KDS --> PR[["upsert pos.printer<br/>VIRTUAL Caja (epson_epos, HOST:9103)"]]
    PR --> PC["pos.config: other_devices=True<br/>link receipt_printer_ids"]
    PC --> CM["env.cr.commit()"]
```

**`kds.printer`** (`with_context(active_test=False)` para reactivar registros
archivados; búsqueda por `name` + `company_id` de la configuración):

| Campo | Valor |
| --- | --- |
| `name` / `station` / `port` | `VIRTUAL Barra` / `bar` / `9101`, `VIRTUAL Cocina` / `kitchen` / `9102` |
| `ip` | `VIRTUAL_PRINTER_HOST` |
| `company_id` | compañía del `pos.config` |
| `auto_print`, `active` | `True` |
| `lr_floor_ids`, `lr_table_ids` | `Command.clear()` → **sin alcance**, imprime todas las salas y mesas |

**`pos.printer`** (`VIRTUAL Caja`):

| Campo | Valor |
| --- | --- |
| `printer_type` / `use_type` | `epson_epos` / `receipt` |
| `printer_ip` | `<HOST>:9103` |
| `use_lna`, `use_cashdrawer` | `True`, `False` |
| `paper_size`, `timeout` | `"80"`, `5000` ms |
| `is_split_per_product` | `False` |

**`pos.config`**: activa `other_devices` y enlaza el recibo mediante
`Command.link(receipt.id)` solo si aún no está asociado.

### Garantías de diseño

- **Idempotente**: hace *upsert* por nombre; los `kds.printer` nuevos se crean en
  bloque (`to_create`) y los existentes se actualizan con `write`.
- **Solo lectura por defecto**: sin `CONFIRM_DESTRUCTIVE=1` no hay escrituras.
- **No toca sesiones ni órdenes** de POS: el script no cierra `pos.session` ni
  modifica `pos.order`. Tampoco crea impresoras nativas de preparación que
  duplicarían las comandas de `la_recaida_kds`.
- **Transacción propia**: al ser un shell independiente, confirma explícitamente
  con `env.cr.commit()` al final y luego imprime los IDs resultantes.

> La IP usada debe cumplir la restricción `_check_network_target` de
> `kds.printer`: IP privada, no loopback y no link-local, con puerto entre 1 y
> 65535. Una IP inválida provoca `ValidationError` al escribir.

---

## Despliegue en Docker

El servicio está definido en `docker-compose.yml` (proyecto `uastasi-odoo20-pos`):

```yaml
  virtual-printers:
    image: odoo:20.0                       # reutiliza la imagen por tener python3
    container_name: uastasi-odoo20-virtual-printers
    restart: unless-stopped
    user: "0:0"
    entrypoint: ["python3", "/scripts/virtual_printers.py"]
    environment:
      PYTHONDONTWRITEBYTECODE: "1"
      TICKET_DIR: /data
    ports:
      - "0.0.0.0:9100:9100"   # panel
      - "0.0.0.0:9101:9101"   # Barra ESC/POS
      - "0.0.0.0:9102:9102"   # Cocina ESC/POS
      - "0.0.0.0:9103:9103"   # Caja ePOS
    volumes:
      - ./scripts/virtual_printers.py:/scripts/virtual_printers.py:ro
      - virtual-printer-data:/data
    healthcheck:
      test: ["CMD", "python3", "-c",
             "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9100/health', timeout=3)"]
      interval: 15s
      timeout: 5s
      retries: 4
      start_period: 5s
    networks: [odoo-net]
```

Puntos clave del empaquetado:

- El script se **monta como archivo único** (`ro`): no requiere reconstruir la
  imagen para cambiarlo, basta reiniciar el servicio.
- Los tickets se persisten en el volumen nombrado `uastasi-virtual-printer-data`
  montado en `/data`, sobreviviendo a recreaciones del contenedor.
- Se ejecuta como `root` (`user: "0:0"`) porque el volumen nombrado es propiedad de
  root y el script escribe en `/data/<impresora>`.
- Los puertos se publican en `0.0.0.0` para que **los navegadores de la red local**
  (tablets del bar) alcancen el ePOS y el panel; el tráfico interno Odoo→KDS usa la
  red `uastasi-odoo20-net`.
- El healthcheck consulta `/health` en el panel (`:9100`), endpoint servido por el
  `VirtualHTTPServer` con `epos=False`.

La configuración de red, TLS y perfiles del resto de servicios se documenta en
[runtime_deployment_configuration](../runtime_deployment_configuration.md).

---

## Runbook operativo

### 1. Levantar el emulador

```bash
docker compose up -d virtual-printers
docker compose logs -f virtual-printers     # "Escuchando en puerto 9100..9103"
curl -s http://127.0.0.1:9100/health        # {"status": "ok", "printers": [...]}
```

### 2. Registrar las impresoras en Odoo

```bash
docker compose exec -e VIRTUAL_PRINTER_HOST=<ip-lan> odoo \
    odoo shell -d odoo_pos --no-http < scripts/configure_virtual_printers.py   # dry-run
CONFIRM_DESTRUCTIVE=1 docker compose exec \
    -e CONFIRM_DESTRUCTIVE=1 -e VIRTUAL_PRINTER_HOST=<ip-lan> odoo \
    odoo shell -d odoo_pos --no-http < scripts/configure_virtual_printers.py
```

La IP debe ser la de la máquina que publica los puertos 9101–9103 y ser una IP
**privada** (p. ej. `192.168.x.x`). Tras confirmar, el script imprime
`Impresoras KDS: [...]; recibo: <id>; POS: <id>` y recuerda **recargar el POS** en
el navegador para que cargue `VIRTUAL Caja`.

### 3. Verificar la impresión

- **Barra / Cocina**: lanzar una comanda desde el POS (o el botón de prueba de
  `kds.printer.print_test()`), abrir `http://<ip>:9100` y comprobar que aparece el
  ticket con el texto de la comanda.
- **Caja**: imprimir un recibo; debe aparecer una sección *Caja* con la imagen PNG
  o el texto del XML. El `pos.printer` responde vía el navegador, por lo que la
  petición se observa en la pestaña de red del terminal.

### 4. Inspeccionar y limpiar

- Panel: `http://<ip>:9100` (se refresca solo cada 5 s; el ticket más reciente
  aparece desplegado).
- Ticket individual: `http://<ip>:9100/ticket/<bar|kitchen|cash>/<ticket_id>`.
- Archivos: el volumen `uastasi-virtual-printer-data` contiene
  `/data/<impresora>/<id>.escpos|.xml` y `<id>.txt|.png`, recortado a 50 tickets.
- Reinicio limpio: `docker compose restart virtual-printers`; para vaciar el
  historial, eliminar el volumen (`docker compose down` + borrado de
  `uastasi-virtual-printer-data`) o los archivos dentro de `/data`.

### 5. Volver a impresión real

Los registros `VIRTUAL *` deben archivar/eliminar y reemplazarse por las
impresoras reales del local: `kds.printer` para comandas Ethernet ESC/POS y
`pos.printer` para el recibo (ePOS nativo o bridge USB, ver
[epos USB bridge](operational_scripts_epos_usb_bridge.md)). El emulador puede
quedarse apagado sin afectar al POS.

---

## Diagnóstico rápido

| Síntoma | Causa probable | Verificación / solución |
| --- | --- | --- |
| `Define VIRTUAL_PRINTER_HOST con una IP valida.` | Variable ausente o mal formada | Exportar una IP válida; el script usa `ipaddress.ip_address`. |
| `No existe pos.config 2.` | `POS_CONFIG_ID` incorrecto | Listar configuraciones en Odoo y exportar el ID correcto. |
| `ValidationError: La impresora debe estar en la red privada del bar.` | IP loopback/link-local/pública | El constraint de `kds.printer` exige IP privada. |
| Nada aparece en el panel pero el POS no da error | `auto_print` desactivado, impresora archivada o con alcance de salas/mesas | El configurador pone `auto_print=True`, `active=True` y **limpia** `lr_floor_ids`/`lr_table_ids`. |
| La comanda no llega al emulador | Firewall/red entre contenedor `odoo` y el host de la IP | Probar `kds.printer.print_test()`; revisar `docker compose logs virtual-printers`. Nota: el tráfico desde `odoo` también depende de la red `uastasi-odoo20-net`. |
| El recibo de Caja falla con error de red en el navegador | CORS, certificado o IP inalcanzable desde el terminal | El emulador responde cabeceras CORS y `Allow-Private-Network`; verificar que los puertos se publican en `0.0.0.0` y que el POS usa `http://` (no `https://`) hacia `HOST:9103`. |
| `success="false" code="EXTRERR"` | `Content-Length` fuera de rango, XML inválido o imagen ePOS mal formada | Revisar los warnings `Caja: peticion ePOS rechazada: ...` en el log. |
| Tickets desaparecen | Rotación de `HISTORY_SIZE = 50` por impresora | Es el comportamiento esperado; los archivos expulsados se borran de `/data`. |
| Contenedor `unhealthy` | Panel no responde | Comprobar `/health` en `:9100` y el log de arranque. |

---

## Consideraciones de seguridad

- **Sin autenticación**: cualquiera en la red local puede enviar trabajos a
  `:9101`, `:9102`, `:9103` y leer el panel `:9100`. Es aceptable solo en la red
  privada del bar y con los puertos publicados únicamente en el segmento de
  confianza.
- `Access-Control-Allow-Origin: *` es intencional (lo exige el navegador del POS),
  lo que implica que cualquier página visitada desde la LAN podría enviar XML al
  emulador.
- Cotas explícitas contra consumo de memoria: `MAX_RAW_BYTES`, `MAX_HTTP_BYTES`,
  `MAX_RASTER_PIXELS` y el timeout de 10 s en el socket raw.
- El HTML del panel escapa el contenido de los tickets con `html.escape` y las
  respuestas incluyen `X-Content-Type-Options: nosniff`.
- El configurador exige la bandera explícita `CONFIRM_DESTRUCTIVE=1`, evitando
  escrituras accidentales al ejecutar el script por error.

---

## Referencias relacionadas

- [Operational scripts](../operational_scripts.md) — catálogo completo de scripts
  operativos y su propósito.
- [epos USB bridge](operational_scripts_epos_usb_bridge.md) — bridge real de
  impresión USB/ePOS usado cuando no se emula.
- [la_recaida_kds_addon](../../inventory_management_and_kitchen_fulfillment/la_recaida_kds_addon.md)
  — modelos `kds.printer` y `kds.print.job` que envían las comandas ESC/POS y sus
  restricciones de red.
- [runtime_deployment_configuration](../runtime_deployment_configuration.md) —
  `docker-compose.yml`, red `uastasi-odoo20-net`, proxy TLS y perfiles de
  despliegue.
- [Runtime, deployment and operational resilience](../../runtime_deployment_and_operational_resilience.md)
  — visión general del módulo padre.
