# Checklist de despliegue — `la_recaida_employees` 20.0.3.2.0 (E1–E3 + R12 + R16)

| | |
|---|---|
| **Documento** | Runbook de la ventana de despliegue de E1–E3 |
| **Fecha** | 2026-12-11 |
| **Alcance** | `la_recaida_employees` 20.0.3.2.0 + `la_recaida_pos_ops` 20.0.1.8.0 (E1–E3 + R12 + R16) |
| **Base destino** | `odoo_pos` (producción local), POS config **2** |
| **Base de ensayo** | `odoo_pos_test` |
| **Estado** | Listo para ejecutar; **no se ha tocado producción** |
| **Referencias** | `docs/historico/plan-personal-pos.md` Fase 6, `docs/blueprint-empleados-capacidades.md` §8/§13, `docs/pos-invariantes.md` |
| **Ventana estimada** | 60–90 min, sin sesión POS abierta y con el dueño presente |

---

## 0. Qué se despliega y qué no

**Entra:** B1–B6 (líneas, tope de descuento, precio manual, caja por capacidad, cobro,
cancelación) + capacidad efectiva por rol (B4) + bypass de split en `pos_ops` +
**R12** (borrar línea antes de KDS libre; después de KDS solo encargado, con registro
en `lr.pos.operation`).

**No entra (resto de Fase 5b):** R15 (aprobación por token/PIN sin cambiar sesión).
**R16 (arqueo ciego)** entra: el servidor deja de mandar el efectivo esperado al
cajero sin permiso; los tours de QA (`?debug=1&tour=…`) son opt-in y no se ejecutan
en la suite normal. En R12 la “aprobación” v1 es el cambio de cajero nativo: el
encargado borra con su PIN y la operación queda auditada con producto, cantidad y
estado de KDS. **No existe modo `log`**: los guards quedan en vigor al terminar el
`-u`. El paso 7 del blueprint §8 (“modo observación con `guard_mode = log`”) **no aplica**:
no se implementó, y el checklist no debe prometerlo.

---

## 1. Precondiciones (no negociables)

- [ ] Ventana acordada con el dueño; nadie cobrando en caja 2 ni en tablets.
- [ ] **Cero sesiones POS abiertas** en `odoo_pos`. Si hay una, se cierra por el flujo
      normal antes de la ventana (no se fuerza con scripts salvo decisión explícita).
- [ ] Commit a desplegar identificado y congelado: `git rev-parse HEAD` anotado abajo.
- [ ] Suite de ese commit en verde en `odoo_pos_test` (paso 2.1).
- [ ] Backup reciente **y restore verificado** (paso 3.1). Sin esto no se ejecuta el `-u`.
- [ ] Acceso a `odoo shell` de `odoo_pos` y a los logs del contenedor.
- [ ] Plan de comunicación: si algo falla, se revierte (paso 6) y se avisa a caja.

```
Commit: ______________________________________
Backup DB: ___________________________________
Backup filestore: ____________________________
Responsable: ________________________________
```

---

## 2. Bloqueantes verificados antes de la ventana

### 2.1 El código que se despliega es el que se probó

```bash
git status --short                      # debe estar limpio (o solo docs)
git rev-parse HEAD
docker compose exec -T odoo /entrypoint.sh odoo -d odoo_pos_test \
  --test-tags /la_recaida_employees --stop-after-init
```

Criterio: suite de `la_recaida_employees` en verde. Los 5 fallos de
`TestCustomerDisplay` son preexistentes por datos residuales de `odoo_pos_test`;
no bloquean, pero deben verse igual que en la entrega (no crecer en número).

### 2.2 `post_init_hook` **no** corre en `-u` → el backfill es un paso manual

Verificado en el fuente de Odoo 20 del contenedor
(`/usr/lib/python3/dist-packages/odoo/modules/loading.py`, líneas 238–241): el
`post_init_hook` se ejecuta **solo** cuando la operación es `install`. Un `-u` es
`upgrade` y **no** lo llama.

Consecuencia si se omite: los roles siguen asignados en las listas de `pos.config`,
pero los flags `lr_can_*` quedan en su default (`False`). En caja eso significa
botón de caja oculto, `try_cash_in_out` denegado, cancelación denegada y descuentos
denegados para quien no tenga preset aplicado. **No es un fallo de datos: es un paso
faltante del despliegue.**

Por eso el orden es: `-u` → `scripts/backfill_employee_caps.py` (dry-run, luego
aplicar) → verificar idempotencia.

### 2.3 `employees` y `pos_ops` se actualizan en la **misma** corrida

`la_recaida_pos_ops` no depende de `la_recaida_employees`; el bypass de split viaja
como contexto (`lr_skip_capacity_check`). Si se actualiza `employees` sin `pos_ops`,
la división de cuentas con líneas manuales puede chocar con el guard nuevo. Actualizar
ambos en el mismo comando evita la ventana intermedia.

> Nota de trazabilidad: `la_recaida_pos_ops` subió a `20.0.1.8.0` (split y R12) y
> ahora depende de `la_recaida_employees`, así que el orden de carga queda garantizado
> por el manifiesto.

### 2.4 Impactos de comportamiento que el dueño debe aceptar antes

| Cambio | Efecto en operación | Mitigación |
|---|---|---|
| R12: borrar línea no enviada es libre; la enviada exige encargado | Un cajero **sí** corrige lo que no salió a cocina; si ya salió, debe cambiar a encargado | Comunicarlo a caja; el encargado borra con su PIN y queda en auditoría |
| Descuento > tope y precio manual | Denegados al cajero (antes podía por UI) | Encargado con PIN; comunicación previa |
| Cobro exige rol de pago y capacidad efectiva | Un empleado sin rol (`none`) o archivado no cobra, aunque su usuario Odoo tenga grupo | Backfill + verificación del paso 3.3 |
| Caja exige actor logueado en **esa** sesión | Cambiar de cajero y mover efectivo sin PIN ya no funciona | Es el objetivo de B2; explicarlo a caja |
| Archivar empleado revoca roles y capacidades en todos los POS | Alta/baja desde Personal ya no deja accesos residuales | Ninguna: es el comportamiento buscado |

---

## 3. Secuencia de la ventana

### 3.1 Backup y restore verificado

```bash
cd /home/recaida/Desktop/UASTASI
./scripts/backup_odoo.sh          # imprime rutas de .dump y filestore
```

Verificar el restore en una base **de scratch** (nunca sobre `odoo_pos`). Sustituir
`STAMP` por el que imprimió el backup:

```bash
set -a; source .env; set +a
DUMP=/home/recaida/backups/odoo_pos_STAMP.dump
docker exec -e PGPASSWORD="$POSTGRES_PASSWORD" uastasi-odoo20-db \
  psql -U "$POSTGRES_USER" -d postgres \
  -c "DROP DATABASE IF EXISTS odoo_pos_restoretest;"
docker exec -e PGPASSWORD="$POSTGRES_PASSWORD" uastasi-odoo20-db \
  psql -U "$POSTGRES_USER" -d postgres \
  -c "CREATE DATABASE odoo_pos_restoretest OWNER \"$POSTGRES_USER\";"
docker exec -i -e PGPASSWORD="$POSTGRES_PASSWORD" uastasi-odoo20-db \
  pg_restore -U "$POSTGRES_USER" -d odoo_pos_restoretest --no-owner < "$DUMP"
```

**Cuidado:** el `DROP DATABASE` solo es aceptable con el nombre exacto
`odoo_pos_restoretest`. Nunca `odoo_pos`.

Conteos de control (producción vs. restore; deben coincidir):

```bash
docker exec -e PGPASSWORD="$POSTGRES_PASSWORD" uastasi-odoo20-db \
  psql -U "$POSTGRES_USER" -d odoo_pos_restoretest -tAc \
  "select 'orders', count(*) from pos_order
   union all select 'sessions', count(*) from pos_session
   union all select 'employees', count(*) from hr_employee
   union all select 'order_lines', count(*) from pos_order_line;"
```

Repetir la misma consulta contra `odoo_pos` (solo lectura) y anotar ambos resultados.
El restore también debe incluir el filestore (fotos de empleados): confirmar que
`odoo_pos_STAMP_filestore.tar.gz` existe y no está vacío.

- [ ] Backup DB OK, tamaño razonable.
- [ ] Restore OK, conteos iguales.
- [ ] Filestore respaldado.

### 3.2 Auditoría de solo lectura de roles y capacidades (antes)

> **Invocación:** `docker compose exec odoo odoo ...` **no** funciona: el CLI no hereda
> `db_password` (el `exec` no ejecuta el entrypoint). Usa `docker compose exec odoo
> /entrypoint.sh odoo ...`, que sí arma credenciales, o `docker compose run --rm odoo
> odoo ...` cuando el servicio esté detenido.

```bash
DRY_RUN=1 docker compose exec -T -e DRY_RUN=1 odoo \
  /entrypoint.sh odoo shell -d odoo_pos --no-http \
  < scripts/backfill_employee_caps.py | tee /tmp/backfill_antes.log
```

Guardar la salida: dice, por empleado con rol, qué campos cambiaría el preset.
Si aparece un empleado con rol y `lr_can_pay` en `AJUSTAR`, ese es exactamente quien
se quedaría sin cobrar si se omite el paso 3.4. El script aborta si hay sesión abierta.

- [ ] Salida guardada y revisada con el dueño (roles esperados, sin sorpresas).

### 3.3 Actualizar módulos (servicio detenido)

Detener el servicio evita dos registros de Odoo sobre el mismo esquema:

```bash
docker compose stop odoo
docker compose run --rm odoo odoo -d odoo_pos \
  -u la_recaida_employees,la_recaida_pos_ops --stop-after-init
```

Criterios de éxito: exit code 0; en el log aparece
`la_recaida_employees: backfill presets ...` **no** es obligatorio (no corre en upgrade);
no hay `ERROR`/`CRITICAL` ni `Traceback`. Revisar:

```bash
docker compose logs --tail=200 odoo
```

- [ ] Exit 0 y sin tracebacks.
- [ ] Versión instalada = `20.0.3.2.0` (employees) y `20.0.1.8.0` (pos_ops), paso 3.5.

### 3.4 Aplicar el backfill de presets (paso crítico)

```bash
# 1) Dry-run sobre producción: debe coincidir con /tmp/backfill_antes.log
DRY_RUN=1 docker compose exec -T -e DRY_RUN=1 odoo \
  /entrypoint.sh odoo shell -d odoo_pos --no-http \
  < scripts/backfill_employee_caps.py

# 2) Aplicar
CONFIRM_DESTRUCTIVE=1 docker compose exec -T -e CONFIRM_DESTRUCTIVE=1 odoo \
  /entrypoint.sh odoo shell -d odoo_pos --no-http \
  < scripts/backfill_employee_caps.py

# 3) Probar idempotencia: "a ajustar: 0"
DRY_RUN=1 docker compose exec -T -e DRY_RUN=1 odoo \
  /entrypoint.sh odoo shell -d odoo_pos --no-http \
  < scripts/backfill_employee_caps.py
```

El script es ORM puro, respeta `CONFIRM_DESTRUCTIVE=1` y no toca órdenes ni sesiones.

- [ ] Aplicado y reportado con “a ajustar: 0” en la tercera corrida.

### 3.5 Arrancar, versión y assets

```bash
docker compose start odoo
docker compose exec -T odoo /entrypoint.sh odoo shell -d odoo_pos --no-http <<'PY'
print(env["ir.module.module"].search([
    ("name", "in", ["la_recaida_employees", "la_recaida_pos_ops"])
]).mapped(lambda m: (m.name, m.latest_version, m.state)))
PY
```

Esperado: `la_recaida_employees` `20.0.3.2.0` y `la_recaida_pos_ops` `20.0.1.8.0`,
ambos `installed`. En la caja 2: **hard
reload** (Ctrl+Shift+R) o cerrar sesión del POS y volver a abrir, para que el service
worker suelte el JS viejo. El archivo nuevo es `pos_actor_patches.js`; si el navegador
no lo carga, la caja “funciona” pero sin atribución y B2/B6 no aplican.

- [ ] POS abre sin error 500.
- [ ] En devtools, `pos_actor_patches.js` aparece en los assets cargados.

### 3.6 Smoke test en caja 2 (con un cajero y un encargado reales)

| # | Caso | Resultado esperado |
|---|---|---|
| 1 | Login con PIN del cajero | Entra; nombre y rol correctos en la barra |
| 2 | Alta de orden y 2 líneas | Guarda sin bloqueo; comanda sale al KDS solo con lo nuevo |
| 3 | Cajero aplica descuento 5% | Permitido (tope de cajero) |
| 4 | Cajero intenta descuento 10% (R15) | Pide motivo + PIN de encargado; con PIN aplica |
| 5 | Cajero intenta cambiar precio a mano (R15) | Pide motivo + PIN; con PIN aplica |
| 6 | Encargado cambia precio a mano | Permitido, sin PIN extra |
| 7 | Cajero intenta reembolso (R15) | Pide motivo + PIN; con PIN aplica |
| 8 | Cajero cobra (efectivo/tarjeta) y propina | Cobro OK; propina atribuida a quien cobra |
| 9 | Cajero abre caja: entrada de efectivo con motivo | Permitido (B2); queda en el chatter/auditoría |
| 10 | Encargado abre caja | Permitido |
| 11 | Dividir cuenta con una línea de precio manual | La división **no** se bloquea (bypass de `pos_ops`) |
| 12 | Mover/copiar líneas entre cuentas | Sin error de capacidad |
| 13 | Cajero cancela una orden desde Órdenes (R15) | Pide motivo + PIN; sin PIN no cancela |
| 14 | Encargado cancela una orden | Permitido, con motivo |
| 15 | Cierre de sesión con diferencia | Se registra el faltante/sobrante; no se “cuadra” |
| 16 | Reabrir POS en otra tablet | Carga el JS nuevo y respeta las capacidades |
| 17 | Cajero borra una línea **no enviada** | Permitido (R12) |
| 18 | Cajero intenta borrar una línea **ya enviada** | Denegado con mensaje de encargado |
| 19 | Encargado borra la línea enviada | Permitido; queda registro `delete_sent_line` con producto y cantidad |
| 20 | Cierre de caja como **cajero** (R16) | No ve el efectivo esperado ni la diferencia; el conteo empieza vacío |
| 21 | Cierre de caja como **encargado** | Ve esperado, desglose y diferencia como siempre |

### 3.6.1 R15 — aprobación por PIN (desde 2026-12-11)

| # | Caso | Resultado esperado |
|---|---|---|
| 22 | Cajero: descuento 10% → motivo + PIN del encargado | Aplica; `discount_override` con solicitante, aprobador y motivo |
| 23 | Cajero: cambio de precio → motivo + PIN | Aplica; `price_override` |
| 24 | Cajero: reembolso → motivo + PIN | Aplica; `refund_override` |
| 25 | Cajero: cancela orden → motivo + PIN | Cancela; `cancel_override`; la orden no se pierde antes de autorizar |
| 26 | Cajero: entrada/salida de caja → motivo + PIN | Registra el movimiento; `cash_override`; el actor sigue siendo el cajero |
| 27 | PIN incorrecto o motivo de menos de 3 caracteres | No ejecuta; línea/orden/caja quedan igual |
| 28 | El encargado hace la acción él mismo | Sin PIN extra; sin registro `*_override` (el borrado post-KDS sí exige motivo) |
| 29 | Personal → ficha de un empleado | Muestra jornada semanal, horas trabajadas y desglose extra/doble/triple |

- [ ] 21/21 y 22–29. Cualquier fallo en 8, 9, 11, 13 o en un caso 22–26 es **criterio de rollback** (paso 6).

### 3.7 Cierre de la ventana

- [ ] Revisar `docker compose logs` de los últimos 15 min: sin `AccessError` repetidos
      de operación normal (un `AccessError` aislado por una prueba negativa es esperado).
- [ ] Confirmar en auditoría (`auditlog`) los movimientos de caja y la cancelación de prueba.
- [ ] Avisar a caja que el despliegue terminó y qué cambió (tabla 2.4).
- [ ] Registrar en `docs/historico/plan-personal-pos.md` Fase 6: fecha, commit, resultado.
- [ ] Borrar la base de verificación (`odoo_pos_restoretest`) cuando ya no se necesite.

---

## 4. Verificación de datos post-despliegue (solo lectura)

Empleados con rol y capacidad de cobro (debe salir 1 por empleado con rol, sin `False`
inesperados en cajeros/encargados):

```bash
docker compose exec -T odoo /entrypoint.sh odoo shell -d odoo_pos --no-http <<'PY'
Config = env["pos.config"].browse(2)
Emp = env["hr.employee"]
roles = Emp._lr_role_map(Config, Config.cashier_employee_ids | Config.manager_employee_ids |
                         Config.supervised_employee_ids | Config.restrictive_employee_ids)
for emp in Emp.browse([e for e in roles]):
    print(roles[emp.id], emp.name, "pay=", emp.lr_can_pay,
          "cash=", emp.lr_can_cash_in_out, "discount=", emp.lr_can_discount,
          "take=", emp.lr_can_take_orders)
PY
```

Sesiones abiertas (debe haber exactamente la que abrió caja 2 después del smoke test,
o ninguna si se cerró):

```bash
docker compose exec -T odoo /entrypoint.sh odoo shell -d odoo_pos --no-http <<'PY'
print(env["pos.session"].search([("state", "=", "opened")]).mapped(
    lambda s: (s.id, s.name, s.config_id.name)))
PY
```

---

## 5. Criterios de aceptación

1. `-u` sin errores y módulos en `20.0.3.2.0` / `20.0.1.8.0`.
2. Backfill aplicado; tercera corrida dry-run con “a ajustar: 0”.
3. Smoke test 21/21.
4. Sin `AccessError` en operación normal durante el primer turno.
5. Ninguna orden pagada ni sesión cerrada alterada (invariantes I4).
6. Bitácora actualizada con commit, backup y hora.

---

## 6. Rollback

**Disparadores:** cobro bloqueado en caja 2; caja (entrada/salida) denegada al cajero
tras aplicar el backfill; split bloqueado; KDS sin imprimir; POS no abre.

**A. Solo código (preferido si los datos están bien):**

```bash
git revert <commit_desplegado>        # o git checkout <commit_anterior> -- extra-addons/...
docker compose stop odoo
docker compose run --rm odoo odoo -d odoo_pos \
  -u la_recaida_employees,la_recaida_pos_ops --stop-after-init
docker compose start odoo
```

Los campos `lr_can_*` son aditivos: quedan inertes si el código vuelve atrás. Las
listas de rol no se pierden porque `la_recaida_employees` fue el único escritor
efectivo. Hard reload en las cajas.

**B. Restaurar datos (solo si hubo corrupción):**

Restaurar el `.dump` **y** el filestore del paso 3.1. Implica perder las órdenes
posteriores al backup: exige decisión explícita del dueño y aviso a caja.

**No hacer:** borrar campos, tocar `pos.order`/`pos.session` a mano, ni “cuadrar”
la caja para ocultar el efecto del rollback.

---

## 7. Registro de la ejecución (2026-12-11)

| Paso | Resultado |
|---|---|
| Backup | `odoo_pos_20261211_050935.dump` (9.7 MB) + filestore (44 MB); restore verificado antes ese mismo día con conteos idénticos |
| Cierre de sesión | Sesión 99 `La Recaída Bar/00057` cerrada por autorización del dueño; 3 cuentas en curso canceladas con motivo (mesas 6 y 5, barra) |
| `-u` | `la_recaida_employees` + `la_recaida_pos_ops`, exit 0, 0 errores (dos corridas: la segunda por el xpath del cierre ciego) |
| Backfill | 4 empleados ajustados; segunda corrida `a ajustar: 0` |
| Versiones | employees `20.0.3.2.0`, pos_ops `20.0.1.8.0`, ambos `installed` |
| Estado | 0 sesiones abiertas; servicio sano; sin errores en logs |
| **Pendiente** | Hard reload en caja 2 y smoke test 21/21 (el servidor no tiene navegador: las pantallas no se pudieron verificar) |

**Nota de orden:** el código nuevo en disco deja el esquema viejo hasta el `-u`; por eso el
cierre de sesión con `odoo shell` falla antes de actualizar. Secuencia correcta: backup →
`-u` (con servicio detenido) → arrancar → cerrar sesión → backfill.

## 8. Desviaciones conocidas respecto al blueprint

| Punto | Estado real |
|---|---|
| §8.7 modo `log` antes de `enforce` | **No implementado**. No hay `guard_mode`; el guard queda activo al desplegar. La observación se hace con logs + auditlog del primer turno |
| R12 borrar línea antes/después de KDS | **Implementado**: `lr_can_delete_unsent_line` (libre por rol) y `lr_can_delete_sent_line` (manager), guard en `pos_ops` con registro `delete_sent_line`. `lr_can_delete_line` queda obsoleto y oculto |
| R16 arqueo ciego | **Implementado**: `lr_blind_cash_close`; el servidor omite el esperado, el conteo no se prellena y la diferencia aparece al teclear |
| R15 aprobación por token | Pendiente; v1 usa cambio de cajero nativo |
| Versión de `pos_ops` | `20.0.1.8.0` (bump por split y por R12); ahora depende de `la_recaida_employees` |
| Tours de QA | `static/tests/tours/qa_tours.js`, opt-in con `--test-tags lr_qa_tour` o `?debug=1&tour=…`. No hay Chrome en el contenedor: no se pudieron ejecutar aquí |
| Backfill en upgrades | `post_init_hook` no corre en `-u`; paso manual obligatorio (3.4) |
