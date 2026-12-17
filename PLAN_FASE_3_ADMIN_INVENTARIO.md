# Plan de migración de consumidores restantes: administración e inventario

## Objetivo

Completar la siguiente etapa de la migración gradual de contratos compartidos, eliminando los imports privados restantes en `la_recaida_pos_admin` y revisando los usos de `la_recaida_inventory` sin mover contratos internos de inventario fuera de su addon sin necesidad arquitectónica.

La etapa debe conservar el comportamiento funcional de la consola administrativa, el consumo de inventario, los eventos de merma, las reversiones, el split y las integraciones KDS.

## Hallazgos basados en el código actual

### `la_recaida_pos_admin`

Hay dos consumidores de producción que importan un helper desde un archivo de implementación de configuración:

- `extra-addons/la_recaida_pos_admin/models/pos_config_admin.py`
- `extra-addons/la_recaida_pos_admin/models/pos_config_settings.py`

Ambos importan actualmente `lr_check_params_by_key` desde:

```python
odoo.addons.la_recaida_pos_config.models.res_config_settings
```

La ruta pública ya existe:

```python
odoo.addons.la_recaida_pos_config.contracts
```

No se debe cambiar la firma ni el resultado del helper. Tampoco se debe mover lógica de permisos, RPC, snapshots o configuración.

### `la_recaida_inventory`

No se encontraron imports privados de otros addons en los modelos de producción de inventario.

El único uso externo identificado está en:

```text
extra-addons/la_recaida_inventory/tests/test_kds_integration.py
```

Ese test importa wrappers legacy de empleados y KDS para crear contextos internos durante escenarios de cancelación y consumo.

El addon inventario mantiene su propio sentinela:

```python
_LR_SKIP_CONSUME
```

usado internamente por `models/pos_order_line.py` y `models/pos_config_events.py`. Este sentinela protege escrituras internas de consumo y debe permanecer propiedad de `la_recaida_inventory`. No debe publicarse en `la_recaida_base` solo por simetría.

## Alcance incluido

1. Migrar los dos imports de producción de `la_recaida_pos_admin`.
2. Migrar el test de integración de inventario a las rutas públicas de empleados y KDS.
3. Mantener `_LR_SKIP_CONSUME` local a inventario.
4. Retirar del baseline estático los dos modelos de administración una vez migrados.
5. Mantener temporalmente el baseline del test de integración hasta que se migre.
6. Añadir pruebas estáticas y funcionales específicas de las rutas públicas.

## Fuera de alcance

- No mover `_LR_SKIP_CONSUME` a `la_recaida_base`.
- No cambiar la lógica de consumo, reversiones, desperdicios, reservas o movimientos de stock.
- No modificar el protocolo RPC de la consola.
- No cambiar permisos, grupos ni reglas de autorización.
- No eliminar todavía los wrappers privados de empleados o KDS.
- No migrar otros addons no incluidos en esta etapa.

## Tareas detalladas

### F3-00 — Congelar el estado previo

Registrar:

```bash
git status --short
git log -1 --oneline
python3 -m compileall -q extra-addons scripts
python3 scripts/check_module_boundaries.py --baseline
```

Confirmar que los cambios pendientes de Fase 1 y Fase 2 siguen sin commit y no mezclarlos con una limpieza no solicitada.

**Criterio de aceptación:** el baseline pasa antes de modificar archivos y se conserva una separación clara entre fallos previos y nuevos.

### F3-01 — Migrar `pos_config_admin.py`

Cambiar únicamente:

```python
from odoo.addons.la_recaida_pos_config.models.res_config_settings import (
    lr_check_params_by_key,
)
```

a:

```python
from odoo.addons.la_recaida_pos_config.contracts import lr_check_params_by_key
```

No modificar `_lr_admin_checklist`, permisos, dominios ni respuestas RPC.

### F3-02 — Migrar `pos_config_settings.py`

Aplicar el mismo reemplazo en:

```text
extra-addons/la_recaida_pos_admin/models/pos_config_settings.py
```

Mantener intacto el uso en la línea de construcción de checklist y la firma del método.

### F3-03 — Proteger el contrato de configuración

Añadir o ampliar pruebas para demostrar que:

1. La ruta pública devuelve el mismo mapa que la ruta legacy.
2. Las claves resultantes siguen siendo las esperadas.
3. El addon `la_recaida_pos_admin` no importa `models.res_config_settings` desde producción.
4. La carga de los dos modelos administrativos sigue compilando.

Si el runtime Odoo está disponible, ejecutar las pruebas del addon de configuración y de administración.

### F3-04 — Migrar el test de integración de inventario

Actualizar únicamente los imports de:

```text
extra-addons/la_recaida_inventory/tests/test_kds_integration.py
```

Usar:

```python
from odoo.addons.la_recaida_employees.contracts import lr_capacity_context
from odoo.addons.la_recaida_kds.contracts import lr_kds_context
```

Sustituir:

- `lr_skip_capacity_context()` por `lr_capacity_context()`.
- `lr_kds_internal_context()` por `lr_kds_context()`.

Conservar exactamente los contextos combinados y los escenarios T6-T9. No cambiar asserts de cantidades, eventos, desperdicios o stock.

### F3-05 — Confirmar la frontera interna de inventario

Verificar que:

- `_LR_SKIP_CONSUME` sigue definido una sola vez en `la_recaida_inventory`.
- Sus consumidores permanecen dentro de `la_recaida_inventory`.
- Ningún addon externo importa `la_recaida_inventory.models.pos_order_line` para obtener ese sentinela.
- El cliente no puede fabricar el bypass enviando `True` por RPC.

No crear un contrato público para consumo hasta que exista un consumidor externo real y una necesidad de coordinación inter-addon.

### F3-06 — Actualizar el checker de fronteras

Retirar del baseline:

```text
la_recaida_pos_admin/models/pos_config_admin.py
la_recaida_pos_admin/models/pos_config_settings.py
```

Retirar también del baseline del test de inventario solo después de completar F3-04.

El modo estricto debe dejar de reportar imports privados en `la_recaida_pos_admin` e inventario. Si quedan imports en otros addons, deben permanecer separados y documentados como trabajo posterior.

### F3-07 — Validación estática y funcional

Ejecutar:

```bash
python3 -m compileall -q extra-addons/la_recaida_base \
  extra-addons/la_recaida_employees \
  extra-addons/la_recaida_kds \
  extra-addons/la_recaida_pos_config \
  extra-addons/la_recaida_pos_admin \
  extra-addons/la_recaida_inventory \
  scripts

python3 -m unittest scripts.test_check_module_boundaries -v
python3 scripts/check_module_boundaries.py --baseline
git diff --check
```

Si existe runtime Odoo, ejecutar como mínimo los tests de:

```bash
odoo-bin --test-enable \
  -i la_recaida_pos_config,la_recaida_pos_admin,la_recaida_inventory \
  --test-tags /la_recaida_pos_admin,/la_recaida_inventory \
  --stop-after-init
```

Ejecutar especialmente:

- checklist y snapshot administrativo;
- validación de acceso de la consola;
- integración KDS-inventario T6-T9;
- cancelaciones parciales;
- reversiones e idempotencia;
- creación de eventos de consumo y desperdicio.

### F3-08 — Revisión final de imports

Confirmar con búsquedas estáticas:

```bash
grep -RInE 'models\\.(res_config_settings|_security|pos_authorization|pos_order_line)' \
  extra-addons/la_recaida_pos_admin/models \
  extra-addons/la_recaida_inventory/models \
  --include='*.py'
```

La salida debe estar vacía para los módulos privados incluidos en la regla de fronteras.

Comprobar también que no se hayan modificado:

- permisos;
- nombres de campos;
- métodos RPC;
- claves de payload;
- cantidades de consumo;
- estados de eventos;
- reglas de reintento o idempotencia.

## Orden recomendado de ejecución

1. F3-00, congelar baseline.
2. F3-01 y F3-02, migrar administración.
3. F3-03, validar contrato de configuración.
4. F3-04, migrar test de integración de inventario.
5. F3-05, confirmar que el sentinela de consumo sigue siendo local.
6. F3-06, actualizar allowlist del checker.
7. F3-07 y F3-08, ejecutar validaciones y revisión final.

## Riesgos y mitigaciones

| Riesgo | Mitigación |
|---|---|
| Cambiar accidentalmente la respuesta de la consola | Modificar solo imports; conservar helper, payloads y métodos RPC |
| Romper el checklist administrativo | Comparar mapa público y legacy; ejecutar tests de configuración |
| Cambiar semántica de bypass en integración KDS-inventario | Usar los contratos públicos que comparten identidad de token |
| Publicar indebidamente el bypass de consumo | Mantener `_LR_SKIP_CONSUME` dentro de inventario |
| Ocultar imports nuevos con el baseline | Usar una allowlist por ruta exacta y validar el modo estricto |
| Mezclar cambios funcionales de inventario | Revisar diff limitado a imports y pruebas de contratos |

## Criterios de terminado

La etapa se considera terminada cuando:

- Los dos modelos de `la_recaida_pos_admin` usan `la_recaida_pos_config.contracts`.
- El test de integración de inventario usa los contratos públicos de empleados y KDS.
- No quedan imports privados en modelos de producción de administración o inventario.
- `_LR_SKIP_CONSUME` continúa siendo local a inventario.
- Compilación y `git diff --check` pasan.
- El checker con baseline pasa.
- Con runtime Odoo disponible, pasan los tests administrativos y de integración de inventario.
- No cambia el comportamiento de permisos, RPC, consumo, desperdicio, reversiones o stock.

## Entrega propuesta

Mantener la entrega revisable en dos commits lógicos, si posteriormente se solicita crear commits:

1. `refactor(pos-admin): use public configuration contracts`
2. `test(inventory): use public employee and kds contracts`

No eliminar todavía los wrappers legacy. Esa limpieza queda para una fase posterior, después de migrar los consumidores restantes y ejecutar los tests completos en Odoo.
