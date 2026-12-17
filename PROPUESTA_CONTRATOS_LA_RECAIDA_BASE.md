# Propuesta de contratos compartidos para `la_recaida_base`

## Decisión propuesta

Convertir `la_recaida_base` en la capa de contratos técnicos compartidos entre addons. El módulo debe publicar APIs pequeñas y estables para contexto interno de servidor, resultados de operaciones y validaciones básicas. No debe contener reglas de empleados, KDS, inventario, caja ni split.

Cada addon seguirá siendo dueño de su dominio. Cuando un contrato solo tiene significado dentro de un dominio, debe publicarse desde el addon propietario en un módulo llamado `contracts.py` o `api.py`, nunca desde un archivo de implementación como `pos_order_line.py` o `_security.py`.

La migración debe eliminar estos imports entre implementaciones:

```python
from odoo.addons.la_recaida_employees.models._security import ...
from odoo.addons.la_recaida_employees.models.pos_authorization import MSG_NO_SHIFT
from odoo.addons.la_recaida_kds.models.pos_order_line import lr_kds_internal_context
from odoo.addons.la_recaida_pos_config.models.res_config_settings import lr_check_params_by_key
```

No hace falta mover toda la lógica a `la_recaida_base`. El objetivo es estabilizar los puntos de contacto.

## Límites de responsabilidad

| Capa | Dueño | Puede contener |
|---|---|---|
| Contratos técnicos | `la_recaida_base` | Sentinelas de servidor, contextos internos, resultados comunes, fechas, transporte de impresión |
| Autorización de empleados | `la_recaida_employees` | Capacidades, turnos, roles, resolución del actor y autorización POS |
| Estado KDS | `la_recaida_kds` | Transiciones KDS, campos técnicos, impresión de comandas y validación de estado |
| Consumo de inventario | `la_recaida_inventory` | Recetas, eventos de consumo, reversiones, mermas y reintentos |
| Operaciones POS | `la_recaida_pos_ops` | Mesas, reservas, split, transferencias y bitácora operacional |
| Configuración | `la_recaida_pos_config` | Campos y validación específica de configuración |
| Consola administrativa | `la_recaida_pos_admin` | RPC y UI que coordinan contratos de los addons |

`la_recaida_base` puede definir que una operación interna existe, pero no debe decidir qué significa `lr_can_pay`, qué estado KDS es válido o cómo se consume una receta.

## Estructura propuesta

```text
extra-addons/la_recaida_base/
├── contracts/
│   ├── __init__.py
│   ├── context.py
│   ├── operation.py
│   └── result.py
├── models/
│   ├── __init__.py
│   ├── lr_dates.py
│   ├── lr_print_transport.py
│   ├── pos_config.py
│   └── res_users.py
└── tests/
    ├── test_contract_context.py
    └── test_operation_result.py
```

Los imports desde otros addons quedarían así:

```python
from odoo.addons.la_recaida_base.contracts.context import (
    lr_internal_context,
    lr_is_internal,
)
```

Y los contratos propios de un dominio quedarían así:

```python
from odoo.addons.la_recaida_employees.contracts import (
    MSG_NO_SHIFT,
    lr_capacity_context,
)

from odoo.addons.la_recaida_kds.contracts import (
    lr_kds_context,
)
```

La diferencia importante es que `contracts.py` es una API pública deliberada. Los módulos consumidores no deben importar clases de modelos para obtener helpers o constantes.

## Contrato 1: contexto interno de servidor

### Problema actual

`la_recaida_employees` define `_LR_SKIP_CAPACITY` en un archivo privado. `la_recaida_cash` y `la_recaida_pos_ops` lo importan directamente. KDS repite el mismo patrón con `_LR_KDS_INTERNAL`, e inventario tiene otro sentinela privado para consumo.

El patrón de usar un objeto por identidad es correcto. Lo que debe cambiar es la ubicación y el nombre del contrato.

### API propuesta

Archivo: `la_recaida_base/contracts/context.py`

```python
from __future__ import annotations

from collections.abc import Mapping


class _InternalToken:
    __slots__ = ("name",)

    def __init__(self, name: str):
        self.name = name


_TOKENS = {
    "capacity": _InternalToken("capacity"),
    "kds": _InternalToken("kds"),
    "order_structure": _InternalToken("order_structure"),
}


def lr_internal_context(kind: str, **extra_context) -> dict:
    """Construye contexto confiable para operaciones internas del servidor."""
    try:
        token = _TOKENS[kind]
    except KeyError:
        raise ValueError(f"Unknown internal context: {kind}") from None
    context = dict(extra_context)
    context[f"lr_internal_{kind}"] = token
    return context


def lr_is_internal(context: Mapping, kind: str) -> bool:
    """Comprueba un contexto interno mediante identidad, nunca mediante bool."""
    token = _TOKENS.get(kind)
    return token is not None and context.get(f"lr_internal_{kind}") is token
```

El contrato debe conservar la propiedad de seguridad actual: un cliente JSON-RPC puede enviar `True`, pero no puede fabricar el objeto token de Python.

### Adaptadores de dominio

Cada addon puede ofrecer un wrapper legible, sin duplicar el sentinela:

```python
# la_recaida_employees/contracts.py
from odoo.addons.la_recaida_base.contracts.context import (
    lr_internal_context,
    lr_is_internal,
)

MSG_NO_SHIFT = (
    "No puedes tomar órdenes porque no tienes un turno iniciado. "
    "Registra tu entrada y vuelve a intentarlo."
)


def lr_capacity_context(**extra_context):
    return lr_internal_context("capacity", **extra_context)


def lr_is_capacity_context(context):
    return lr_is_internal(context, "capacity")
```

```python
# la_recaida_kds/contracts.py
from odoo.addons.la_recaida_base.contracts.context import (
    lr_internal_context,
    lr_is_internal,
)


def lr_kds_context(**extra_context):
    return lr_internal_context("kds", **extra_context)


def lr_is_kds_context(context):
    return lr_is_internal(context, "kds")
```

Los módulos consumidores pueden importar directamente desde `la_recaida_base` cuando necesitan el concepto técnico, o desde el addon dueño cuando quieren expresar una intención de dominio. La preferencia es usar el wrapper de dominio en código de negocio.

### Migraciones concretas

| Código actual | Sustitución |
|---|---|
| `lr_is_skip_capacity(...)` en caja | `lr_is_capacity_context(...)` desde `la_recaida_employees.contracts` |
| `lr_skip_capacity_context()` en operaciones | `lr_capacity_context()` desde `la_recaida_employees.contracts` |
| `lr_kds_internal_context()` en operaciones | `lr_kds_context()` desde `la_recaida_kds.contracts` |
| `_LR_KDS_INTERNAL` dentro de KDS | `lr_kds_context()` y `lr_is_kds_context()` |
| `_LR_SKIP_CONSUME` dentro de inventario | mantenerlo local mientras no exista consumidor externo |

El sentinela de consumo no debe moverse a `la_recaida_base` solo por simetría. Es una regla interna de inventario y actualmente sus consumidores están dentro del mismo addon.

## Contrato 2: mensajes y autorización de empleados

`MSG_NO_SHIFT` no es un contrato técnico general. Es un mensaje propio de autorización de empleados. Debe salir de `models/pos_authorization.py` y pasar a:

```text
la_recaida_employees/contracts.py
```

El módulo `la_recaida_employees` debe exponer funciones públicas para las operaciones que otros dominios necesitan:

```python
def lr_require_actor(config, capability=None, *, require_shift=False):
    """Valida actor, sesión, rol, capacidad y asistencia."""


def lr_current_actor(config=None):
    """Devuelve el empleado actor o un recordset vacío."""


def lr_capacity_context(**extra_context):
    """Marca una operación estructural interna autorizada."""
```

Los módulos caja y operaciones no deberían importar `hr.employee` para conocer cómo se resuelve el actor ni leer mensajes del archivo de autorización.

El método actual `_lr_check_pos_authorization` puede conservarse como implementación interna durante la migración. El wrapper público puede delegar en él. Después, los consumidores migran al wrapper y el método privado queda aislado.

## Contrato 3: API pública del KDS

### Problema actual

`la_recaida_pos_ops/models/split_check.py` copia campos técnicos del KDS y usa el sentinela de KDS directamente. El split conoce detalles como `kds_started_at`, `kds_ready_at` y `lr_kds_event`.

### API propuesta

Archivo: `la_recaida_kds/contracts.py`

```python
KDS_LINE_STATE_FIELDS = (
    "kds_state",
    "kds_sent_at",
    "kds_started_at",
    "kds_ready_at",
    "kds_done_at",
    "lr_kds_event",
)


def lr_kds_split_values(line, *, moved_qty: float) -> dict:
    """Devuelve valores KDS seguros para una copia parcial de línea."""


def lr_kds_mark_split_copy(values: dict, line) -> dict:
    """Marca como entregada la copia si la comanda original ya salió."""
```

Una opción mejor es que KDS exponga un método sobre el modelo:

```python
def _lr_prepare_split_copy(self, moved_qty):
    """Devuelve vals y contexto para copiar esta línea sin duplicar ticket."""
```

Aunque el método tenga guion bajo por ser una operación interna del servidor, el módulo consumidor debe importarlo desde `la_recaida_kds.contracts` o invocarlo mediante el modelo. No debe importar `pos_order_line.py` para obtener un sentinela.

El código de `split_check.py` quedaría conceptualmente así:

```python
from odoo.addons.la_recaida_kds.contracts import lr_kds_prepare_split_copy

kds_values, kds_context = lr_kds_prepare_split_copy(line, moved_qty=qty)
new_line = line.with_context(**kds_context, **capacity_context).copy(
    {"order_id": child.id, "qty": qty, **kds_values}
)
```

El KDS seguiría siendo dueño de la interpretación de sus estados.

## Contrato 4: configuración pública

`la_recaida_pos_admin` importa `lr_check_params_by_key` desde `la_recaida_pos_config.models.res_config_settings`. Ese helper no debe vivir en un archivo de implementación de settings.

Moverlo a:

```text
la_recaida_pos_config/contracts.py
```

La API podría ser:

```python
def lr_check_params_by_key(params: dict, allowed: dict) -> dict:
    """Valida y normaliza parámetros de configuración recibidos por RPC."""
```

Después, ambos módulos importarían:

```python
from odoo.addons.la_recaida_pos_config.contracts import lr_check_params_by_key
```

No recomiendo poner esta función en `la_recaida_base`, porque conoce reglas propias de configuración del POS. `la_recaida_base` debe contener contratos realmente transversales, no convertirse en un cajón de helpers.

## Contrato 5: resultados de operaciones internas

El split y el consumo de inventario intercambian diccionarios sin tipo formal. Por ejemplo, `lr_split_apply` devuelve `child_id`, `child_uuid` y `operation_uuid`, y `la_recaida_inventory` depende de esas claves.

Archivo: `la_recaida_base/contracts/result.py`

```python
from dataclasses import dataclass


@dataclass(frozen=True)
class LrOperationResult:
    status: str
    operation_uuid: str = ""
    record_id: int = 0
    error_code: str = ""
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"
```

Para compatibilidad con RPC, el contrato debe tener una representación estable:

```python
def to_rpc(self) -> dict:
    return {
        "status": self.status,
        "operation_uuid": self.operation_uuid,
        "record_id": self.record_id,
        "error_code": self.error_code,
        "detail": self.detail,
    }
```

En una primera etapa no hace falta reemplazar todos los diccionarios. Se puede documentar y validar la forma mediante funciones:

```python
def lr_split_result(data: dict) -> dict:
    """Valida y normaliza la respuesta pública del split."""
```

La migración posterior puede introducir `LrOperationResult` sin cambiar el protocolo del frontend.

## Contrato 6: eventos de operación

`lr.pos.operation` es la bitácora operativa de `la_recaida_pos_ops`, mientras que auditoría observa muchos cambios desde `write()`. El contrato compartido no debe mover el modelo de operaciones a `la_recaida_base`, pero sí puede definir una forma común para emitir eventos técnicos:

```python
@dataclass(frozen=True)
class LrOperationEvent:
    name: str
    operation_uuid: str = ""
    source_id: int = 0
    target_id: int = 0
    payload: dict | None = None
```

`la_recaida_pos_ops` convertiría ese evento en `lr.pos.operation`. Auditoría podría consumir el mismo identificador y evitar deduplicación basada únicamente en ventanas de tiempo.

Este punto debe ser una fase posterior. Primero hay que estabilizar contextos e imports.

## Contratos que no deben entrar en `la_recaida_base`

No movería a `la_recaida_base` los siguientes elementos:

- `MSG_NO_SHIFT`, porque pertenece a empleados;
- `lr_check_params_by_key`, porque pertenece a configuración;
- `_LR_SKIP_CONSUME`, porque pertenece a inventario;
- campos KDS como `kds_state` y `kds_sent_at`;
- `lr_can_pay`, `lr_can_refund` y demás capacidades;
- `LR_RESERVATION_WINDOW`, porque solo pertenece a reservas;
- lógica de recálculo de consumo o rebalanceo de split.

Moverlos a base reduciría imports, pero aumentaría la concentración de reglas y convertiría el módulo técnico en una dependencia semántica de toda la aplicación.

## Orden de migración

### Fase 1: introducir contratos sin cambiar comportamiento

1. Crear `la_recaida_base/contracts/context.py`.
2. Crear `la_recaida_employees/contracts.py`.
3. Crear `la_recaida_kds/contracts.py`.
4. Crear `la_recaida_pos_config/contracts.py`.
5. Añadir pruebas unitarias de identidad de sentinelas y de rechazo de booleanos RPC.
6. Mantener wrappers de compatibilidad en los archivos actuales.

Ejemplo de compatibilidad temporal:

```python
# employees/models/_security.py
from odoo.addons.la_recaida_employees.contracts import (
    lr_capacity_context as lr_skip_capacity_context,
    lr_is_capacity_context as lr_is_skip_capacity,
)
```

Ese wrapper evita una migración atómica.

### Fase 2: migrar consumidores

Cambiar imports en este orden:

1. `la_recaida_cash`.
2. `la_recaida_pos_ops`.
3. `la_recaida_pos_admin`.
4. `la_recaida_kds` internamente.
5. `la_recaida_inventory` solo cuando exista un consumidor externo real.

Durante esta fase debe mantenerse el comportamiento de los nombres de contexto para no romper llamadas internas existentes. El nuevo contrato puede generar las mismas claves mientras se completa la migración.

### Fase 3: encapsular KDS en split

1. Crear la API `lr_kds_prepare_split_copy`.
2. Mover a KDS la construcción de `kds_values`.
3. Eliminar de `split_check.py` la lista de campos KDS.
4. Eliminar la importación directa de `lr_kds_internal_context`.
5. Añadir pruebas de split total, split parcial y línea ya enviada.

### Fase 4: eliminar archivos privados como puntos de integración

Cuando ningún addon importe directamente los archivos antiguos:

- eliminar `_security.py`, o dejarlo solo como wrapper deprecated;
- sacar `MSG_NO_SHIFT` de `pos_authorization.py`;
- eliminar `lr_kds_internal_context` del archivo de modelo;
- mover `lr_check_params_by_key` fuera de `res_config_settings.py`.

## Pruebas de aceptación

### Contextos internos

- Un contexto generado por `lr_capacity_context()` pasa `lr_is_capacity_context()`.
- El valor RPC `True` no pasa la comprobación.
- Un contexto de KDS no pasa la comprobación de capacidad.
- Los campos extra se conservan en el contexto.
- Un tipo de contexto desconocido produce un error claro.

### Integración de caja y empleados

- Caja puede validar turno sin importar `pos_authorization.py`.
- Caja puede omitir el guard de capacidad solo con un contexto de servidor válido.
- Un cajero no puede fabricar el bypass desde JSON-RPC.

### Integración de operaciones y KDS

- Split total conserva el estado KDS de la línea original.
- Split parcial no duplica la impresión.
- Una línea ya enviada no crea una segunda tarea de preparación.
- El split no depende de nombres de campos KDS dentro de `split_check.py`.

### Integración de configuración

- Admin y configuración comparten la misma validación de parámetros.
- Mover el helper de settings no cambia el protocolo RPC.
- Ningún módulo importa `res_config_settings.py` para acceder a helpers.

### Regla estática

Añadir un chequeo que falle si aparece alguno de estos imports fuera de su propio addon:

```text
odoo.addons.la_recaida_employees.models._security
odoo.addons.la_recaida_employees.models.pos_authorization
odoo.addons.la_recaida_kds.models.pos_order_line
odoo.addons.la_recaida_pos_config.models.res_config_settings
```

El chequeo puede vivir en `scripts/check_module_boundaries.py` y ejecutarse junto con las validaciones existentes.

## Resultado esperado

Después de la migración:

- `la_recaida_base` será dueño de los contratos técnicos compartidos.
- empleados, KDS y configuración expondrán sus contratos de dominio desde rutas públicas.
- los módulos dejarán de importar archivos de implementación ajenos.
- el split dejará de conocer la representación interna de KDS.
- los cambios internos de un addon romperán pruebas de contrato si afectan una API pública, en vez de romper otro addon de forma indirecta.

La propuesta no busca eliminar toda herencia Odoo. Busca que la herencia y el contexto sean mecanismos internos de cada dominio, mientras que las interacciones entre dominios pasen por contratos pequeños, visibles y testeables.
