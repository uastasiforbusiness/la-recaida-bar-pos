# Plan: impresora USB solo en caja + visibilidad del apartado de impresión

Estado: **plan aprobado en alcance, pendiente Fase 1**. Fecha: 2026-12-13.
Revision tecnica del 2026-12-13: ver seccion 6 (9 fallas corregidas y
requisitos que faltaban antes de tocar el hardware).
Alcance cerrado por el dueño: la única impresora USB es la de **caja** (recibos).
Las comandas KDS no se tocan. La caja cobra desde el navegador de esta laptop
y la gaveta de efectivo está conectada aquí.

## 1. Hechos verificados

### Hardware (detectado en esta laptop)

- `POS80 Series / POS80 Printer USB`, USB `0416:5011`, serial `83700000000`.
- El kernel lo ata con `usblp` → `/dev/usb/lp0` (`crw-rw---- root lp`, major 180).
- CUPS lo ve (`usb://POS80 Series/POS80 Printer USB?serial=0.0`) pero no hay
  ninguna cola creada; AppArmor niega `cap_net_admin` al backend USB de `cupsd`
  y el kernel muestra ciclos `usblp0: removed` / re-registro cada pocos minutos.
- Odoo corre en Docker: el contenedor no tiene `/dev/usb`.
- Los puertos del host `9100-9103` ya los ocupan los emuladores
  (`virtual-printers`): 9100 Barra, 9101 Barra, 9102 Cocina, 9103 Caja ePOS.

### Hay dos mundos de impresión y no se mezclan

| | Comandas KDS | Caja (recibos) |
|---|---|---|
| Modelo | `kds.printer` (propio) | `pos.printer` del core |
| Quién imprime | Servidor Odoo, payload ESC/POS propio (`kds.print.job`) | El navegador del POS, driver `epson_printer.js` del core |
| Protocolo | ESC/POS crudo a `ip:9100` | ePOS HTTP/SOAP (`POST /cgi-bin/epos/service.cgi`) a `printer_ip` |
| Hoy en dev | Emuladores `:9100/:9101/:9102` | Emulador ePOS en `:9103` (`scripts/virtual_printers.py`) |

En el fuente 20.0, `createPrinterInstance()` solo conoce `epson_epos`
(y Zebra si `paper_size=label`); otro `printer_type` devuelve `false`
(`pos_ticket_printer_plugin.js`).

**Consecuencia:** un puente `lp0 -> TCP crudo` no sirve para caja, porque el
navegador no manda ESC/POS crudo: manda XML ePOS con el recibo renderizado
(raster de canvas + feed/corte/pulso). El puente de caja debe *traducir*
ePOS -> ESC/POS.

### Lo que el driver de caja manda de verdad (fuente 20.0)

Verificado en `pos_ticket_printer_plugin.js`, `epson_printer.js` y
`base_printer.js`:

- La URL del `pos.printer` usa **HTTPS salvo que `use_lna` sea cierto**:
  `const protocol = this.use_lna ? "http:" : "https:"`. Un traductor que
  hable HTTP plano solo funciona con `use_lna = Si`.
- El recibo va como **un solo `<image>`** (raster del canvas, `align=center`)
  mas `<cut type="feed">`. No manda `<text>` ni `<feed>`.
- La gaveta va en una peticion **aparte**: `<pulse>` solo, desde
  `openCashbox()`; no viene dentro del recibo. En `finalizeValidation` esa
  llamada no se espera, asi que no frena el cobro, pero si debe contestar
  rapido para no dejar sockets colgados.
- `timeout` viaja en la query (`?devid=local_printer&timeout=<ms>`) y ademas
  como `AbortSignal.timeout`: si el traductor no responde, el POS espera
  hasta `timeout` ms antes de dar error.
- Ancho del raster segun `paper_size`: 512 px para 80 mm y 360 px para 58 mm,
  contra 576 puntos del cabezal de 80 mm.
- `sendPrintingJob` siempre devuelve `canRetry: true`, y `printWithFallback`
  recorre `receipt_printer_ids` antes de mostrar el dialogo de reintento: un
  problema de red se convierte en popup, nunca en venta bloqueada.

### Estado real de la fila de caja en `odoo_pos`

`pos_printer` id 15 ("VIRTUAL Caja"): `printer_ip=192.168.1.8:9103`,
`use_lna=false`, `use_cashdrawer=false`, `paper_size=80`, `timeout=5000`, y es
la unica de `pos_config_receipt_printer_ids` para la config 2. Con
`use_lna=false` el navegador le habla por **HTTPS** a un emulador que solo
habla HTTP: hoy la impresion de caja no puede funcionar. La frase de la
seccion 5 ("el patron actual ya funciona contra el emulador") **no es una
linea base valida**; hay que verificarla antes de la Fase 2.

### El modelo tiene un problema conocido documentado

Para `0416:5011` (clones Zijiang/POS80) CUPS necesita la entrada
`0416:5011 unidir soft-reset` en `org.cups.usb-quirks`; sin ella imprime una
vez y despues sale basura o se cuelga hasta apagar/prender. Por eso la Fase 1
exige imprimir 3 veces seguidas antes de escribir codigo.

### Referencias de la industria consultadas

- Odoo oficial 20.0: directo sin IoT solo Epson ePOS por red; ESC/POS generico
  por USB/red requiere IoT o puente software.
  - <https://www.odoo.com/documentation/20.0/applications/sales/point_of_sale/configuration/epos_printers.html>
  - <https://www.odoo.com/documentation/20.0/applications/general/iot/devices/printer.html>
- Foro de Odoo: usuarios con impresora USB sin IP; las respuestas serias
  recomiendan puente/agente local o modulo server-side a `:9100`.
  - <https://www.odoo.com/forum/help-1/point-of-sale-how-do-i-connect-a-usb-based-esc-pos-printer-if-odoo-demands-an-ip-272767>
  - <https://www.odoo.com/forum/help-1/kitchen-printing-printer-other-than-odoo-provided-list-291268>
- Reddit r/Odoo: consenso practico anti-IoT cuando el servidor esta en la
  misma LAN; agentes locales (QZ Tray, PrintNode, Dooprint, WT Bridge).
  - <https://www.reddit.com/r/Odoo/comments/1nqd3ty/odoo_pos_direct_print>
  - <https://www.reddit.com/r/Odoo/comments/18xe0rk/alternatives_to_odoo_iot_box>
- Docker + USB: `devices:` es una foto al crear el contenedor; al desconectar
  o renumerar, el nodo muere dentro y hay que reiniciar el contenedor.
  - <https://github.com/OctoPrint/octoprint-docker/issues/158>
  - <https://github.com/anujdatar/cups-docker/issues/15>
- Quirk especifico `0416:5011`:
  <https://gist.github.com/Irdroid/09017dea81b9397bca2d71542633d21c>
- python-escpos (ruta directa a `/dev/usb/lpN` sin CUPS):
  <https://python-escpos.readthedocs.io/en/latest/user/usage.html>

## 2. Inventario: que existe vs. que se ve en el apartado de impresion

Apartado: bloque "4. Comandas e impresion" de `la_recaida_pos_config`
(`extra-addons/la_recaida_pos_config/views/res_config_settings_views.xml`).

### Hoy visible ahi

- `pos_receipt_printer_ids`, `pos_preparation_printer_ids` (tags del core)
- `pos_iface_print_auto` (impresion automatica del recibo)
- Boton "Configurar impresoras KDS (IP y puerto)" -> `kds.printer`, donde si
  se ven todos sus campos: estacion, IP, puerto, `auto_print`, alcance por
  sala/mesa (`lr_floor_ids`/`lr_table_ids`), `active`, boton Probar
- Encabezado/pie del ticket (`use_header_or_footer`, `receipt_header`,
  `receipt_footer`)
- Checklist de apertura: "Impresoras probadas" (`lr_check_printers`, bloque 8)

### Campos que existen en el core (`pos.printer` / `pos.config`, fuente 20.0)

- `pos.printer`: `name`, `printer_type` (solo `epson_epos` en core 20),
  `use_type` (receipt/preparation), `product_categories_ids`, `pos_config_ids`,
  `printer_ip`, `use_lna`, `use_cashdrawer`, `paper_size`, `timeout`,
  `is_split_per_product`
- `pos.config`: `iface_print_auto`, `iface_printbill` (pre-cuenta),
  `basic_receipt` (ticket de regalo sin precios), `receipt_header/footer`

### Huecos detectados

| # | Hueco | Detalle |
|---|---|---|
| G1 | `iface_printbill` no visible | Ya existe como `pos_iface_printbill` en la vista de Ajustes > Punto de venta del core (`point_of_sale/views/res_config_settings_views.xml`) y se exporta. Falta solo en el bloque 4: agregarlo ahi crea un segundo lugar para el mismo campo |
| G2 | `basic_receipt` no visible | Igual: `pos_basic_receipt` ya esta en Ajustes > Punto de venta del core, y se exporta |
| G3 | Campos de la impresora de caja no editables ahi | `printer_ip`, `use_lna`, `use_cashdrawer`, `paper_size`, `timeout` solo se editan hoy desde la consola in-POS (`la_recaida_pos_admin` -> `lr_receipt_printer_save`); en Configuracion solo aparecen los tags. En el form del core `timeout` esta con `groups="base.group_no_one"` (solo modo debug) |
| G4 | `is_split_per_product` y `product_categories_ids` invisibles | Solo existen en el form generico del core; ni Configuracion ni la consola los exponen |
| G5 | `printer_type` | En core 20 solo vale `epson_epos`. Si la caja USB se modela con tipo nuevo, hay que decidir donde se muestra y que driver JS lo atiende (hoy cualquier otro tipo devuelve `false`) |
| G6 | Estado de la cola KDS no visible | `kds.print.job` (pending/failed) tiene cron de reintento pero ningun aviso en Configuracion |
| G7 | El respaldo KDS no guarda el alcance | `PRINTER_FIELDS` no incluye `lr_floor_ids`/`lr_table_ids`, asi que el JSON no lleva el alcance por sala/mesa. El import **no** lo borra (escribe solo las claves presentes, `lr_config_import.py`), pero un POS reconstruido desde el respaldo queda con impresoras sin alcance. Bug latente, tarea separada del USB |
| G8 | `pos.printer` no se exporta | Decision documentada en el README del modulo ("No se exportan ... impresoras del core"); el respaldo no reproduce por si solo un POS nuevo. Solo se revisa, no se cambia sin decision expresa |

## 3. Rutas para la caja USB

| Ruta | Idea | Veredicto |
|---|---|---|
| **A. Traductor ePOS->ESC/POS en el host** | Servicio local que emula una Epson ePOS (`/cgi-bin/epos/service.cgi`), recibe el mismo SOAP que hoy va al emulador `:9103`, convierte raster/texto/feed/corte/pulso a ESC/POS y escribe a `/dev/usb/lp0`. En Odoo solo cambia `printer_ip` de la impresora de caja | **Elegida.** Reutiliza intacto el render del core (lo que se ve en pantalla es lo que sale), cero cambios JS, rollback = volver `printer_ip` al emulador. `scripts/virtual_printers.py` ya demuestra que el payload ePOS se puede parsear; falta el encoder inverso |
| B. Driver WebUSB en el navegador | Patch OWL que sustituye `EpsonPrinter` por clase USB (Chrome en esta laptop) | Viable solo porque la caja cobra en esta laptop, pero exige pairing por navegador, `usblp` bloqueado en Linux y mantenimiento JS propio. Descartada salvo que A falle |
| C. Recibo ESC/POS server-side | Generar el recibo en Python tras el pago (como KDS) y saltarse el driver ePOS | Duplica la plantilla del recibo: riesgo de divergencia pantalla/papel (impuestos, propina, QR). Solo si A falla |
| D. CUPS / IoT Box | Camino oficial Odoo | Enterprise + este modelo necesita quirk `soft-reset`; descartada |

### Decisiones ya cerradas

- Bind del traductor: **solo `127.0.0.1`** (la caja cobra desde el navegador
  de esta laptop). Puerto libre a elegir en Fase 2 (no 9100-9103, ocupados;
  9200+ estan libres).
- **Protocolo: HTTP + `use_lna = Si`** en la impresora de caja. Es la unica
  combinacion que evita certificados en loopback, porque el driver usa HTTPS
  cuando `use_lna` esta apagado. Consecuencia asumida: solo un navegador
  Chromium de esta laptop imprime; un iPad/Safari o cualquier tablet no
  (LNA no existe ahi) y ademas `127.0.0.1` en otra maquina es esa maquina, no
  esta. Si algun dia cobra otra terminal, hace falta LAN + token o el
  emulador como segunda impresora.
- **Gaveta incluida:** el traductor debe soportar `<pulse>` de ePOS ->
  `ESC p` al puerto RJ11 de la impresora, y `use_cashdrawer = Si` en la
  impresora de caja. Fixture obligatorio con pulso en Fase 2 y prueba en Fase 5.
- KDS fuera de alcance: sigue por red/emulador como hoy.
- Nada de `privileged`, nada de montar `/dev` completo, nada de tocar el
  `docker-compose.yml` de produccion.

## 4. Fases

### Fase 0 - Limpieza (15 min)

- Retirar la constante parcial `USB_DEVICE_RE` que quedo sin uso en
  `extra-addons/la_recaida_kds/models/kds_printer.py` (KDS no se toca).
- Sin cambios de codigo ni de BD hasta validar el hardware.

### Fase 1 - Validacion fisica en el host (go/no-go, 30 min)

Sin Odoo ni Docker. Todo esto lo ejecuta `scripts/pos80_fase1.py`:
`--check` revisa prerrequisitos, `--dry-run` no imprime, `--repeat 3` imprime
el set completo tres veces. Dos preparativos obligatorios (verificados hoy):

- El usuario `recaida` **no** esta en el grupo `lp` y el nodo es
  `crw-rw---- root lp` (`/dev/usb/lp0`): sin `sudo usermod -aG lp recaida`
  (o `sudo tee`) el paso 1 da "Permission denied" y parece un fallo de
  hardware.
- `cups` y `cups-browsed` estan **activos** y sondean el USB: pararlos
  (`sudo systemctl stop cups cups-browsed`) antes de probar y decidir despues
  si se quedan apagados en esta laptop (no hay colas creadas).

Criterio de salida antes de escribir codigo:

1. `printf '\x1b@\x1bt\x00PRUEBA\n\n\n\x1dV\x00' > /dev/usb/lp0` imprime y corta.
2. **Raster:** imprimir un `GS v 0` de 64x16 puntos. Es el comando que usa la
   ruta A de verdad; si el clon no lo soporta, hay que cambiar de estrategia
   antes de escribir el traductor.
3. Repetir 3 veces seguidas: si la 2a sale basura o se cuelga, se para todo y
   se reevalua. Ojo con la logica: el quirk `0416:5011` es de **CUPS**
   (`org.cups.usb-quirks`, backend libusb) y **no aplica** a
   `usblp`/`/dev/usb/lp0`. Un fallo en este paso no invalida CUPS; al
   contrario, deja CUPS con el quirk como plan B.
4. Desconectar/reconectar y repetir.
5. Confirmar papel bien orientado y que ningun otro proceso tiene el nodo
   abierto (`sudo fuser -v /dev/usb/lp0` sin salida).

### Fase 2 - Prototipo del traductor ePOS -> ESC/POS (ruta A)

Prototipo: `scripts/epos_usb_bridge.py`; tests: `scripts/test_epos_usb_bridge.py`
(20 casos) con fixtures en `scripts/fixtures/epos/`. Cubre traduccion, CORS,
preflight, corte, pulso y anti-duplicado. Falta el paso 1 (capturas reales del
POS, con `--dump-dir`) y la prueba con el navegador de la laptop.

Prueba en la laptop, sin tocar el dispositivo todavia:

```bash
python3 scripts/epos_usb_bridge.py --dry-run --dump-dir /tmp/epos --port 9200
# pos.printer de caja: printer_ip=127.0.0.1:9200, use_lna=Si
# cobrar una venta y revisar /tmp/epos/*.epos.xml (candidatos a fixture)
python3 scripts/epos_usb_bridge.py --device /dev/usb/lp0 --dump-dir /tmp/epos
```

1. Capturar payloads ePOS reales del emulador `:9103` como fixtures dorados:
   recibo simple, recibo con QR, corte, y pulso de gaveta (obligatorio).
2. Verificar que elementos manda realmente el driver en 20 (se espera raster
   de canvas + feed/cut/pulse, no texto linea a linea): eso define el tamano
   del traductor.
3. Escribir el encoder ePOS -> ESC/POS (raster `GS v 0`, feed, corte,
   `ESC p` para gaveta) con tests unitarios contra los fixtures.
4. Elegir puerto libre en `127.0.0.1` (9200+, verificado libre) y confirmar
   con el navegador real que el POS le habla: pagina en `https://<ip>:8443`,
   impresora con `printer_ip=127.0.0.1:<puerto>` y `use_lna=Si`.
5. CORS y preflight: el navegador hace un `POST` de otro origen. El traductor
   debe mandar `Access-Control-Allow-Origin` y contestar `OPTIONS` con
   `Access-Control-Allow-Private-Network: true`, igual que
   `scripts/virtual_printers.py`. Sin eso el fetch del POS falla en silencio
   (y el emulador ya lo hace, por eso no se nota).
6. Disposicion del raster: respetar `align` (el recibo llega centrado),
   centrar 512 px sobre los 576 del cabezal, y agregar 3-4 lineas de avance
   antes del corte porque el driver no manda `<feed>`.
7. Idempotencia: el driver siempre puede reintentar (`canRetry: true`) y el
   cajero ve "Reintentar". Guardar un hash del payload y no repetir el mismo
   trabajo dentro de N segundos evita el recibo duplicado.

### Fase 3 - Servicio en el host

Archivos listos (falta instalarlos con `sudo` en la laptop):
`scripts/systemd/lr-epos-bridge.service` y `scripts/udev/99-lr-pos80.rules`.
La regla udev se verifico contra `udevadm info -a -n /dev/usb/lp0`: el nodo es
`KERNEL=="lp0"` con `SUBSYSTEM=="usbmisc"` (no `usb`) y los `ATTRS`
(`0416`, `5011`, serial `83700000000`) vienen del dispositivo USB padre.

Instalacion (una sola vez, con `sudo`):

```bash
sudo usermod -aG lp recaida                       # el nodo es root:lp 0660
sudo install -m 0644 scripts/udev/99-lr-pos80.rules /etc/udev/rules.d/
sudo install -m 0644 scripts/systemd/lr-epos-bridge.service /etc/systemd/system/
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=usbmisc --action=add
ls -l /dev/lr-pos80                               # -> /dev/usb/lp0
sudo systemctl daemon-reload && sudo systemctl enable --now lr-epos-bridge
curl -s http://127.0.0.1:9200/health
```

1. Binario/servicio Python stdlib (sin dependencias nuevas) bajo systemd,
   escucha solo en `127.0.0.1:<puerto>`: con el puerto ocupado sale con codigo
   98 y mensaje claro en el journal; el unit trae `RestartPreventExitStatus=98`
   para no entrar en bucle de reinicios.
2. El servicio corre con `User=recaida` y `SupplementaryGroups=lp`; nunca como
   root.
3. Regla udev: symlink estable por serial (`0416:5011` + serial
   `83700000000` -> `/dev/lr-pos80`) para no depender de la numeracion `lpN`.
   La ruta del dispositivo va fija en el codigo; nunca se toma de la peticion.
   El unit no depende del nodo: sin impresora el servicio sigue arriba y
   contesta error SOAP por trabajo.
4. Cada trabajo: parsear una peticion ePOS, traducir, abrir el dispositivo
   por trabajo, escribir, cerrar. Si el dispositivo no existe -> responder
   error SOAP y loggear; el POS avisa por timeout y sigue (nunca bloquea).
5. Limites: tamano maximo de cuerpo (un recibo raster ronda 100-200 KB, no
   hace falta mas de 8 MB) y tiempo maximo de escritura, para que una
   impresora colgada no deje un hilo atorado. Un solo hilo de impresion con
   cola corta: el `<pulse>` de gaveta debe salir aunque haya un recibo grande
   en curso.
6. Guardar los ultimos N trabajos (payload ePOS y ESC/POS) en `/var/log` o
   `/var/lib`, como hace `virtual_printers.py`, para poder reimprimir o
   depurar un recibo que no salio.
7. Logs a journal; `enable --now`.

### Fase 4 - Apartado de impresion en Configuracion (cerrar G1-G4)

En el bloque 4 de `la_recaida_pos_config`:

1. **Hecho.** Pre-cuenta y regalo ya existen como `pos_iface_printbill` y
   `pos_basic_receipt` en `res.config.settings` del core; el bloque 4 los
   muestra y guarda el mismo valor. No hay campo ni modelo duplicado.
2. **Hecho.** Botones "Impresoras de recibos (caja)" e "Impresoras de
   preparacion" con `action_lr_pos_printer_receipt` y
   `action_lr_pos_printer_preparation`: abren `pos.printer` filtrado por
   `use_type`, solo encargados, y el boton Nuevo crea con el tipo correcto.
3. **Hecho.** Un solo lugar para editar `printer_ip/use_lna/use_cashdrawer/`
   `paper_size/timeout`: el formulario del core (boton "Impresoras de recibos
   (caja)") o la consola in-POS. Configuracion muestra un resumen de solo
   lectura con campos calculados `lr_cash_printer_*` (nombre, IP/puerto, LNA,
   gaveta, papel, timeout): no guardan nada y no se pueden editar ahi.
4. Exponer `is_split_per_product` y `product_categories_ids` donde aplique
   (G4), o documentar por que quedan solo en el form del core.
5. G6 (aviso de cola KDS) y G7 (alcance en `PRINTER_FIELDS`): tarea separada,
   con su propio cambio/tests; no mezclar con el USB.
6. G5: si el traductor se registra como `epson_epos` normal apuntando a
   `127.0.0.1:<puerto>`, no hay tipo nuevo que mostrar. Nombre visible
   sugerido: "Caja USB (POS80)".

### Fase 5 - Verificacion

- [ ] Unitarias del traductor contra fixtures dorados (incl. pulso de gaveta)
- [ ] Ticket de prueba fisico x3 seguidos (detecta el fallo de re-enumeracion
      USB, que no es el quirk de CUPS)
- [ ] Recibo real en `odoo_pos_staging` -> papel por USB: acentos/ñ legibles
      (al ser raster se imprimen tal cual), corte limpio, QR si se usa
- [ ] Cobro en efectivo abre la gaveta (`ESC p` via RJ11)
- [ ] Impresora apagada/desconectada -> el cobro termina, el POS avisa por
      timeout, la venta nunca se bloquea
- [ ] Reconectar -> vuelve a imprimir sin reiniciar contenedores ni Odoo
- [ ] Sin duplicados: un cobro = un recibo en papel
- [ ] `ruff`/`ty`/`oxlint` en lo tocado y tests del modulo en el contenedor

### Fase 6 - Salida a produccion y rollback

1. Primero `odoo_pos_staging` con la impresora de caja apuntando al traductor.
2. Despues config 2 en ventana tranquila: ajustar la `pos.printer` de caja
   (hoy id 15, nombre "Caja USB (POS80)") con `use_type=receipt`,
   `printer_ip=127.0.0.1:<puerto>`, `use_lna=Si`, `paper_size=80`,
   `use_cashdrawer=Si` y `timeout=5000` (3000-5000: es loopback, no hace falta
   esperar 15 s). Enlazarla en `receipt_printer_ids`; si se queda sola, el POS
   no pregunta cual usar. El emulador `:9103` se conserva como red de pruebas
   alcanzable desde la LAN.
3. Rollback inmediato: regresar `printer_ip` al emulador `:9103` y apagar el
   servicio systemd. La BD no necesita cambios estructurales.

## 5. Riesgos abiertos

- **Dialecto ePOS real del driver 20:** verificado que hoy manda un raster,
  un corte y el pulso; si aparece texto, codigo de barras o varias imagenes
  (p. ej. al cambiar `paper_size` o un modulo que patchee el render), el
  traductor crece. Se mide en la Fase 2 con fixtures antes de comprometerse.
- **HTTP vs HTTPS y LNA (corregido):** el driver pide HTTPS si `use_lna` esta
  apagado, y la fila actual esta asi contra un emulador HTTP: **hoy la caja no
  imprime**. La linea base no existe; se fija con `use_lna=Si` en Fase 2.
  Con LNA, Chrome pide `local-network-access` una vez por origen: si el
  cajero lo niega, no hay recibo.
- **Un solo punto de falla:** el recibo depende de esta laptop (navegador,
  sistema, servicio systemd, puerto USB). Si la laptop no arranca, no hay
  recibos de caja aunque el resto del bar siga vendiendo. Aceptable por
  decision del dueno, pero conviene dejar anotado el rollback rapido
  (`printer_ip` de vuelta al emulador `:9103`, que si es alcanzable en LAN).
- **Otras terminales:** `127.0.0.1` en una tablet apunta a la tablet. Si en
  algun turno se cobra desde otro equipo, ese cobro no imprime. Revisar si la
  config 2 se abre desde mas de un dispositivo (`pos.config.other_devices`).
- **CUPS en el host:** esta activo y sondea el USB, con ciclos de
  re-registro. Si interfiere, desactivar `cups`/`cups-browsed` en esta laptop
  (no tiene colas, no se usa para nada mas).
- **Estado de la impresora:** por `/dev/usb/lp0` no se puede leer status sin
  riesgo de colgar en unidireccional, asi que el traductor respondera
  `success=true` con `status=0`. El POS nunca avisara "sin papel" ni "tapa
  abierta"; el unico sintoma sera el papel en blanco. Documentarlo para el
  personal de caja.
- **Energia/USB:** caidas del dispositivo a mitad de un trabajo deben terminar
  en error visible, nunca en medio ticket silencioso.

## 6. Revision tecnica 2026-12-13: fallas encontradas

Cada punto se verifico en el fuente 20.0 o en el host, y ya quedo corregido
arriba.

| # | Falla | Evidencia | Correccion aplicada |
|---|---|---|---|
| F1 | Se asumia que el traductor HTTP "hereda el mismo comportamiento" del emulador | `epson_printer.js`: la URL es `https://` cuando `use_lna=false` | Decision explicita HTTP + `use_lna=Si`; riesgo de LNA documentado (seccion 3) |
| F2 | La linea base "ya funciona contra el emulador" no existe | `pos_printer` 15: `printer_ip=192.168.1.8:9103`, `use_lna=false` -> HTTPS contra emulador HTTP | Hecho nuevo en la seccion 1; Fase 2 verifica con el navegador real |
| F3 | Fase 1 no podia ejecutarse | `recaida` no esta en grupo `lp`; nodo `root:lp 660`; `cups`/`cups-browsed` activos | Preparativos obligatorios antes de los pasos (Fase 1) |
| F4 | Fase 1 solo probaba texto | La ruta A imprime **raster** (`processCanvas` -> `<image>`) | Paso 2 nuevo: probar `GS v 0` antes de escribir codigo |
| F5 | El quirk `0416:5011` se aplicaba al camino equivocado | El quirk es de CUPS/libusb; `usblp` no lo usa | Fase 1: un fallo en `usblp` no descarta CUPS, lo deja como plan B |
| F6 | Faltaba CORS/OPTIONS y el `pulse` en peticion aparte | `virtual_printers.py` ya manda esas cabeceras; `openCashbox()` manda solo `<pulse>` | Fase 2 pasos 5 y 7; Fase 3 limite de hilo para la gaveta |
| F7 | Se prometia "un cobro = un recibo" sin mecanismo | `sendPrintingJob` devuelve `canRetry: true` y el cajero puede reintentar | Fase 2 paso 7: hash de payload y ventana anti-duplicado |
| F8 | G7 estaba mal descrito | `lr_config_import.py` escribe solo las claves presentes: no borra el m2m | G7 reescrito: el respaldo no *guarda* el alcance, no lo borra |
| F9 | G1/G2 se planteaban como campos nuevos | `pos_iface_printbill` y `pos_basic_receipt` ya existen en Ajustes > Punto de venta | G1/G2 aclarados: es solo duplicar en el bloque 4 (decidir si conviene) |
