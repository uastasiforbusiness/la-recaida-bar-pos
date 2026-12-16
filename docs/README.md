# Documentación La Recaída

Documentación derivada **solo del código** del repositorio. No se usó la documentación anterior: está archivada en `docs/_legacy/` y no es fuente de verdad.

## Estado

| Documento | Contenido | Estado |
|---|---|---|
| `arquitectura.md` | Inventario de módulos, dependencias, capas, assets, puntos de entrada | ✅ |
| `seguridad.md` | Grupos, ACL, restricciones por compañía de `security/` | ✅ |
| `rpc.md` | Rutas HTTP/JSON-RPC, contratos y llamadas del frontend | ✅ |
| `dominio.md` | Entidades, estados, relaciones y flujos de dinero | ✅ |
| `invariantes.md` | Reglas codificadas en constraints, checks y tests | ✅ |
| `ui.md` | Owl: componentes, parches, servicios, menús | ✅ |
| `operacion.md` | Data, crons, orden de carga, despliegue | ✅ |
| `modulos/` | Una ficha por módulo (12) | ✅ |

## Referencias

- Reglas operativas vigentes: `docs/pos-invariantes.md` (catálogo I1–I23 con SQL de comprobación;
  se conserva porque `AGENTS.md` lo referencia y `invariantes.md` lo mapea contra el código).
- Documentación anterior: `docs/_legacy/`, solo consulta, no fuente de verdad.
- Instrucciones del proyecto: `AGENTS.md`.

## Verificación

```bash
python3 scripts/check_docs.py
# con contraste de modelos y campos contra la BD (volcado de ir_model_fields):
python3 scripts/check_docs.py --db-fields /tmp/lr_db_fields.json
```

El script comprueba que cada referencia `ruta:línea` resuelve a un único archivo y línea existente,
que los 12 módulos propios tienen ficha y, opcionalmente, que los modelos y campos declarados en el
código existen en la base.

Cada afirmación de esta documentación cita `ruta:línea` del código; si el código cambia, la referencia deja de resolver y el documento debe corregirse.
