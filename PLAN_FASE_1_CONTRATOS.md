# Plan de tareas para la Fase 1 de la migración de contratos

## Objetivo de la fase

Introducir contratos públicos y estables sin cambiar el comportamiento funcional del sistema. La fase debe dejar preparados los puntos de migración para caja, empleados, KDS, operaciones, configuración e inventario.

Al terminar esta fase:

- `la_recaida_base` tendrá contratos técnicos para contextos internos de servidor.
- `la_recaida_employees` expondrá contratos públicos de autorización y capacidad.
- `la_recaida_kds` expondrá su contrato de contexto interno.
- `la_recaida_pos_config` expondrá su helper de validación desde una ruta pública.
- Los archivos antiguos seguirán funcionando mediante wrappers de compatibilidad.
- Ningún consumidor de producción habrá cambiado todavía sus imports.
- Las pruebas demostrarán que los nuevos contratos preservan la semántica actual.

La migración de consumidores queda fuera de esta fase. Se hará en la Fase 2.

## Alcance y restricciones

### Incluido

- Nuevos módulos `contracts.py` y `la_recaida_base/contracts/`.
- Sentinelas de servidor para contextos internos.
- Wrappers compatibles para los nombres actuales.
- Pruebas unitarias y de límites entre módulos.
- Regla estática que detecte imports privados prohibidos.
- Validación sintáctica y ejecución de las pruebas disponibles.

### No incluido

- Cambiar todavía imports en `la_recaida_cash`.
- Cambiar todavía imports en `la_recaida_pos_ops`.
- Cambiar la implementación del split.
- Mover la lógica de consumo de inventario.
- Cambiar el protocolo RPC del frontend.
- Cambiar permisos, grupos, capacidades o reglas de negocio.
- Eliminar todavía los archivos privados existentes.

## Estado inicial que debe conservarse

Los contratos actuales tienen estas propiedades que no se deben perder:

1. Los bypass internos se identifican por identidad de objeto, no por un booleano.
2. Un valor enviado por JSON-RPC, como `True`, no debe poder fabricar un contexto confiable.
3. Los campos adicionales del contexto se conservan.
4. Las constantes de mensajes mantienen exactamente el texto actual.
5. Los helpers de configuración mantienen la misma firma y resultado.
6. Los módulos existentes siguen importando sus rutas actuales durante esta fase.

## Tareas detalladas

## F1-00 — Congelar la línea base

### Propósito

Registrar el estado desde el que se ejecuta la migración y detectar cualquier fallo previo.

### Acciones

1. Confirmar la rama y el commit de trabajo.
2. Ejecutar compilación sintáctica de Python.
3. Ejecutar las pruebas unitarias disponibles para `la_recaida_base`.
4. Ejecutar las pruebas de empleados, KDS y configuración si el entorno Odoo está disponible.
5. Guardar los resultados en el registro de la tarea o en el sistema CI.

### Comandos mínimos

```bash
python3 -m compileall -q extra-addons/la_recaida_base
python3 -m compileall -q extra-addons/la_recaida_employees
python3 -m compileall -q extra-addons/la_recaida_kds
python3 -m compileall -q extra-addons/la_recaida_pos_config
```

Si existe un runner Odoo configurado, ejecutar al menos:

```bash
odoo-bin --test-enable \
  -i la_recaida_base \
  --test-tags /la_recaida_base \
  --stop-after-init
```

### Criterios de aceptación

- El commit inicial queda registrado.
- Los fallos existentes quedan separados de los fallos introducidos por la migración.
- La compilación de los cuatro addons termina sin errores.

### Dependencias

Ninguna.

---

## F1-01 — Crear el paquete de contratos técnicos de `la_recaida_base`

### Propósito

Crear una ruta pública para contratos técnicos sin mezclarla con los modelos Odoo existentes.

### Archivos

Crear:

```text
extra-addons/la_recaida_base/contracts/__init__.py
extra-addons/la_recaida_base/contracts/context.py
```

Actualizar:

```text
extra-addons/la_recaida_base/__init__.py
```

No es necesario importar el paquete desde `models/__init__.py`, porque no contiene modelos Odoo.

### API inicial

Implementar en `context.py`:

```python
from collections.abc import Mapping


def lr_internal_context(kind: str, **extra_context) -> dict:
    """Construye contexto confiable para operaciones internas del servidor."""


def lr_is_internal(context: Mapping, kind: str) -> bool:
    """Comprueba un contexto interno mediante identidad."""
```

Tipos de contexto iniciales:

```text
capacity
kds
order_structure
```

`order_structure` se introduce como contrato reservado para operaciones estructurales futuras. No debe usarse todavía por ningún consumidor.

### Decisiones de implementación

- Usar un objeto único por cada tipo de contexto.
- No guardar los tokens en el contexto bajo una clave genérica compartida.
- No aceptar strings o booleanos como prueba de confianza.
- Rechazar tipos desconocidos con `ValueError`.
- Copiar `extra_context` antes de insertar el token.
- Añadir anotaciones de tipo compatibles con la versión Python del proyecto.

### Criterios de aceptación

- Cada tipo devuelve un token distinto.
- Dos llamadas a `lr_internal_context("kds")` producen contextos distintos, pero ambos pasan la comprobación por compartir el mismo token interno.
- `True`, `1`, una cadena y un objeto creado externamente no pasan `lr_is_internal`.
- Los campos adicionales no se pierden.
- Un tipo desconocido falla de forma determinista.

### Dependencias

F1-00.

---

## F1-02 — Añadir pruebas unitarias para los contextos técnicos

### Propósito

Proteger la propiedad de seguridad principal antes de agregar wrappers de dominio.

### Archivo

Crear:

```text
extra-addons/la_recaida_base/tests/test_contract_context.py
```

### Casos mínimos

1. Contexto válido de capacidad.
2. Contexto válido de KDS.
3. Contexto válido de estructura.
4. Tokens entre tipos no intercambiables.
5. Booleano enviado por RPC rechazado.
6. Contexto vacío rechazado.
7. Token ausente rechazado.
8. Campos adicionales conservados.
9. Tipo desconocido rechazado.
10. Mutación del diccionario original no afecta al contexto devuelto.

### Ejemplo de prueba

```python
def test_json_boolean_does_not_pass_as_internal_context():
    context = {"lr_internal_kds": True}
    assert not lr_is_internal(context, "kds")
```

### Criterios de aceptación

- Las pruebas se ejecutan sin depender de una base de datos Odoo.
- Las pruebas cubren identidad, separación por tipo y datos extra.
- El nombre de cada prueba explica la propiedad protegida.

### Dependencias

F1-01.

---

## F1-03 — Crear contratos públicos de empleados

### Propósito

Dar una ruta pública a las capacidades y al mensaje de turno, sin obligar a otros módulos a importar archivos de implementación.

### Archivo

Crear:

```text
extra-addons/la_recaida_employees/contracts.py
```

### Contenido inicial

Exponer:

```python
MSG_NO_SHIFT


def lr_capacity_context(**extra_context) -> dict:
    ...


def lr_is_capacity_context(context) -> bool:
    ...
```

Los wrappers deben delegar en `la_recaida_base.contracts.context`.

### Regla de propiedad

`MSG_NO_SHIFT` se convierte en parte de la API pública de empleados. Su texto debe conservarse exactamente para no cambiar mensajes visibles ni pruebas existentes.

El contrato no debe exponer todavía toda la implementación de autorización. En esta fase no se moverá `_lr_check_pos_authorization` ni se reescribirán los guards.

### Criterios de aceptación

- `la_recaida_employees.contracts.MSG_NO_SHIFT` coincide con el texto actual.
- `lr_capacity_context()` produce el mismo tipo de contexto que los wrappers antiguos.
- `lr_is_capacity_context()` acepta únicamente el token emitido por el nuevo contrato.
- El addon sigue instalando y cargando aunque todavía ningún consumidor use la ruta nueva.

### Dependencias

F1-01, F1-02.

---

## F1-04 — Convertir `_security.py` en wrapper de compatibilidad

### Propósito

Evitar que existan dos implementaciones de los sentinelas durante la migración.

### Archivo

Actualizar:

```text
extra-addons/la_recaida_employees/models/_security.py
```

### Implementación prevista

El archivo debe dejar de crear `_LR_SKIP_CAPACITY`. Debe delegar en `contracts.py`:

```python
from odoo.addons.la_recaida_employees.contracts import (
    lr_capacity_context as lr_skip_capacity_context,
    lr_is_capacity_context as lr_is_skip_capacity,
)
```

Si alguna prueba o código interno necesita el nombre `_LR_SKIP_CAPACITY`, conservarlo temporalmente solo como alias controlado o eliminarlo después de comprobar que no hay referencias.

No debe existir un segundo token. Si el wrapper crea otro objeto, los consumidores antiguos y los nuevos dejarán de reconocerse entre sí.

### Criterios de aceptación

- `lr_skip_capacity_context()` y `lr_capacity_context()` generan contextos interoperables.
- `lr_is_skip_capacity()` y `lr_is_capacity_context()` reconocen el mismo token.
- No queda una asignación independiente de `_LR_SKIP_CAPACITY = object()`.
- Las pruebas actuales de empleados y caja siguen pasando.

### Dependencias

F1-03.

---

## F1-05 — Crear contratos públicos de KDS

### Propósito

Preparar una API pública para el contexto interno del KDS sin cambiar todavía sus consumidores.

### Archivo

Crear:

```text
extra-addons/la_recaida_kds/contracts.py
```

### API inicial

```python
def lr_kds_context(**extra_context) -> dict:
    ...


def lr_is_kds_context(context) -> bool:
    ...
```

Los wrappers deben usar el contexto técnico de `la_recaida_base`.

### Criterios de aceptación

- El nuevo wrapper comparte token con la implementación de compatibilidad.
- Un contexto de capacidad no pasa `lr_is_kds_context()`.
- El contrato no importa el modelo `pos.order.line`.
- No se mueve ninguna transición KDS en esta tarea.

### Dependencias

F1-01, F1-02.

---

## F1-06 — Convertir el contexto interno del KDS en wrapper

### Propósito

Evitar que otros módulos dependan directamente del sentinela definido en `pos_order_line.py`.

### Archivo

Actualizar:

```text
extra-addons/la_recaida_kds/models/pos_order_line.py
```

### Cambios

1. Eliminar la creación local de `_LR_KDS_INTERNAL`.
2. Importar `lr_kds_context` y `lr_is_kds_context` desde `la_recaida_kds.contracts`.
3. Mantener temporalmente los nombres actuales:

```python
lr_kds_internal_context = lr_kds_context
lr_is_kds_internal = lr_is_kds_context
```

4. Cambiar las comprobaciones internas del mismo archivo para usar el wrapper nuevo.
5. No modificar la lista de campos técnicos ni los guards de `write()`.

### Criterios de aceptación

- El KDS conserva exactamente los mismos permisos de escritura.
- `kds_set_state()` sigue pudiendo modificar campos técnicos internamente.
- Una escritura RPC con `lr_internal_kds=True` sigue siendo rechazada.
- No queda un token KDS duplicado.
- Las pruebas KDS existentes pasan.

### Dependencias

F1-05.

---

## F1-07 — Publicar el contrato de configuración

### Propósito

Separar el helper de parámetros de la implementación de `res.config.settings`.

### Archivo

Crear:

```text
extra-addons/la_recaida_pos_config/contracts.py
```

### Cambios

1. Mover la implementación de `lr_check_params_by_key` desde `models/res_config_settings.py` a `contracts.py`.
2. Mantener la misma firma, validaciones y valores de retorno.
3. En `models/res_config_settings.py`, importar y reexportar el helper:

```python
from odoo.addons.la_recaida_pos_config.contracts import lr_check_params_by_key
```

4. No cambiar aún los imports de `la_recaida_pos_admin`.

### Criterios de aceptación

- El helper nuevo y el wrapper antiguo devuelven resultados idénticos para entradas válidas.
- Las entradas inválidas producen las mismas excepciones.
- No se crea una segunda implementación.
- `res_config_settings.py` sigue siendo compatible con el código actual.

### Dependencias

F1-00.

---

## F1-08 — Añadir pruebas de compatibilidad entre rutas antiguas y nuevas

### Propósito

Demostrar que la introducción de contratos no cambia la semántica de los consumidores existentes.

### Archivos

Añadir pruebas en:

```text
extra-addons/la_recaida_base/tests/test_contract_context.py
extra-addons/la_recaida_employees/tests/test_contracts.py
extra-addons/la_recaida_kds/tests/test_contracts.py
extra-addons/la_recaida_pos_config/tests/test_contracts.py
```

### Casos mínimos

#### Empleados

- El wrapper antiguo y el nuevo reconocen el mismo contexto.
- El mensaje `MSG_NO_SHIFT` no cambia.

#### KDS

- El wrapper antiguo y el nuevo reconocen el mismo contexto.
- El wrapper no importa modelos.

#### Configuración

- La función antigua reexportada y la función nueva son la misma implementación o producen exactamente el mismo resultado.
- Las excepciones conservan tipo y mensaje cuando formen parte de pruebas existentes.

### Criterios de aceptación

- La compatibilidad se prueba explícitamente.
- Los tests fallan si se crean dos sentinelas para el mismo concepto.
- No se necesitan cambios en los consumidores actuales.

### Dependencias

F1-04, F1-06, F1-07.

---

## F1-09 — Añadir la regla estática de imports prohibidos

### Propósito

Impedir que nuevos cambios vuelvan a introducir dependencias contra archivos privados.

### Archivo

Crear:

```text
scripts/check_module_boundaries.py
```

### Imports a bloquear fuera del addon propietario

```text
odoo.addons.la_recaida_employees.models._security
odoo.addons.la_recaida_employees.models.pos_authorization
odoo.addons.la_recaida_kds.models.pos_order_line
odoo.addons.la_recaida_pos_config.models.res_config_settings
```

La regla debe distinguir entre:

- imports desde el mismo addon, permitidos temporalmente durante la fase;
- imports desde otro addon, reportados como error;
- archivos de prueba, que también deben cumplir la regla salvo que exista una excepción justificada.

### Salida esperada

```text
BOUNDARY ERROR: extra-addons/la_recaida_cash/models/pos_order.py:4
private import: la_recaida_employees.models._security
public replacement: la_recaida_employees.contracts
```

### Criterios de aceptación

- El script termina con código cero si no encuentra imports prohibidos nuevos.
- El script termina con código distinto de cero cuando recibe un fixture con un import prohibido.
- El mensaje propone la ruta pública correspondiente.
- El script no analiza `README.md`, documentación ni archivos generados.

### Dependencias

F1-03, F1-05, F1-07.

---

## F1-10 — Integrar la validación en el flujo existente

### Propósito

Hacer que los contratos formen parte de la validación normal del repositorio.

### Acciones

1. Añadir la ejecución de `scripts/check_module_boundaries.py` al mecanismo CI existente, si existe.
2. Si no existe un pipeline para Python, documentar el comando en el archivo de configuración ejecutable más cercano.
3. No convertir documentación en una dependencia de la validación.
4. Mantener `compileall` como verificación mínima.

### Comandos de validación

```bash
python3 scripts/check_module_boundaries.py
python3 -m compileall -q extra-addons/la_recaida_base
python3 -m compileall -q extra-addons/la_recaida_employees
python3 -m compileall -q extra-addons/la_recaida_kds
python3 -m compileall -q extra-addons/la_recaida_pos_config
```

### Criterios de aceptación

- La validación se puede ejecutar desde la raíz del repositorio.
- Una modificación que introduzca un import privado falla antes de llegar a revisión manual.
- La validación no requiere instalar dependencias de frontend.

### Dependencias

F1-09.

---

## F1-11 — Revisión de compatibilidad y limpieza controlada

### Propósito

Confirmar que la fase introdujo contratos, pero no cambió el comportamiento funcional.

### Lista de revisión

1. Buscar asignaciones duplicadas de tokens:

```bash
grep -RInE '_LR_(SKIP_CAPACITY|KDS_INTERNAL)\s*=\s*object\(\)' \
  extra-addons/la_recaida_* --include='*.py'
```

2. Buscar imports directos de implementación.
3. Comparar firmas de helpers antes y después.
4. Revisar cambios en mensajes visibles.
5. Confirmar que los consumidores aún usan sus rutas antiguas y pasan por wrappers.
6. Ejecutar las pruebas de base, empleados, KDS, configuración, caja y operaciones si el entorno Odoo está disponible.

### Criterios de aceptación

- No existen tokens duplicados para capacidad o KDS.
- No se modificaron capacidades ni permisos.
- No se modificó el resultado del split.
- No se modificó el consumo de inventario.
- No se modificó el protocolo de impresión.
- No se introdujeron cambios frontend.

### Dependencias

F1-10.

---

## F1-12 — Dividir la entrega en commits revisables

### Propósito

Mantener la migración reversible y facilitar la revisión.

### Secuencia sugerida

```text
1. base: add technical contract context package
2. base: add context contract tests
3. employees: publish capacity and authorization contracts
4. employees: keep security module as compatibility wrapper
5. kds: publish internal context contract
6. kds: keep model helpers as compatibility wrappers
7. pos_config: publish configuration contract
8. tests: add cross-route compatibility coverage
9. tooling: add private import boundary check
10. ci: run boundary and syntax checks
```

Cada commit debe poder revertirse sin dejar un addon cargando una implementación a medias.

### Criterios de aceptación

- Los commits tienen un solo objetivo.
- La rama compila después de cada commit.
- Los wrappers se introducen antes de cualquier migración de consumidores.
- La revisión puede comparar cada cambio con la línea base.

### Dependencias

F1-00 a F1-11.

## Matriz de riesgos

| Riesgo | Señal | Mitigación |
|---|---|---|
| Se crean dos sentinelas para el mismo concepto | Un contexto nuevo no pasa el wrapper antiguo | Reexportar funciones y probar identidad entre rutas |
| Cambia un mensaje visible | Falla una prueba de autorización | Mover la constante sin editar el texto |
| KDS deja de aceptar operaciones internas | Fallan transiciones de estado | Mantener alias de compatibilidad y probar `kds_set_state` |
| El helper de configuración cambia su comportamiento | Fallan tests de validación | Mover implementación, no reescribirla |
| El chequeo estático bloquea código legítimo | Falsos positivos en tests o mismo addon | Resolver la propiedad del addon antes de reportar |
| La fase cambia lógica funcional accidentalmente | Cambios en tests de caja, split o inventario | No migrar consumidores hasta la Fase 2 |

## Definición de terminado de la Fase 1

La fase se considera terminada solo cuando se cumplen todas estas condiciones:

- Existe `la_recaida_base/contracts/context.py`.
- Los contextos internos tienen tokens únicos y no falsificables desde RPC.
- Existen contratos públicos de empleados, KDS y configuración.
- Los archivos antiguos funcionan como wrappers y no crean tokens paralelos.
- Existen pruebas unitarias de los contratos.
- Existe una regla estática para imports privados.
- `compileall` pasa en los addons modificados.
- Las pruebas Odoo disponibles pasan sin cambios funcionales.
- La revisión de diff confirma que no se modificaron permisos, flujos de negocio ni payloads del frontend.
- La migración de consumidores está explícitamente reservada para la Fase 2.

## Resultado de la fase

La Fase 1 no elimina todavía todos los imports privados. Los vuelve reemplazables sin riesgo y establece las rutas públicas que utilizará la siguiente fase. La eliminación efectiva de los imports en caja, operaciones, administración y KDS debe ocurrir después de que estos contratos estén instalados, probados y protegidos por la regla estática.
