# la_recaida_base

Ficha derivada del código el 2026-12-16. No se usó la documentación anterior (`docs/_legacy/`).

## 1. Identidad

- Nombre: La Recaída Base. Versión: `20.0.3.0.0` (`__manifest__.py:3`). Categoría: Technical.
- `depends`: `point_of_sale` (`:8`). Sin `data/`, sin `post_init_hook`, no es aplicación.
- Concern real: primitivas compartidas: fechas, autoridad de encargado POS, tokens CSS y utilidades JS.

## 2. Modelos

### `res.users` (hereda)
`extra-addons/la_recaida_base/models/res_users.py:4-15`

| Miembro | Contrato |
|---|---|
| `lr_is_pos_manager(user=None)` | Devuelve `True` si el usuario (por defecto `self`) tiene `point_of_sale.group_pos_manager` o `base.group_system`; `False` si el recordset está vacío (`:9-15`). |

Es la autoridad única de "encargado": ningún otro módulo la redefine (comentario en `:7-8`).

### `pos.config` (hereda)
`extra-addons/la_recaida_base/models/pos_config.py:5-39`

| Miembro | Contrato |
|---|---|
| `_lr_pos_require_manager()` | Lanza `AccessError` si `env.user.lr_is_pos_manager()` es falso (`:8-12`). |
| `_lr_pos_is_viewer()` | Encargado o miembro de `la_recaida_pos_config.group_lr_config_viewer` (`:14-18`). |
| `_lr_pos_require_viewer()` | Lanza `AccessError` si no es viewer (`:20-24`). |
| `_lr_pos_config(config_id)` | Coerciona a entero (`UserError` si no), exige que exista (`UserError`) y que su compañía esté en `env.companies` (`AccessError`). Devuelve el `pos.config` (`:26-39`). |

### Helper de fechas
`extra-addons/la_recaida_base/models/lr_dates.py:5-19`

- `lr_day_bounds(tz_name, start_date, end_date) -> (datetime, datetime)`: convierte el rango local `[start_date, end_date)` a UTC naive, que es como Odoo guarda `Datetime`. Usa `zoneinfo` y respeta DST.

## 3. Frontend

- `static/src/css/tokens.css:1-48`: variables CSS bajo `:where(.pos, .lr-app)`. Define paleta (fondos, texto, sand, acento, ok/warn/danger/info), espaciados 4-32 px, radios 8-999 px, alturas de control 44/48 px, sombras, anillo de foco, overlay y familias tipográficas. Es la identidad por defecto del POS y del KDS; `branding` la refuerza.
- `static/src/js/utils.js:4-15`: `errorMessage(error, fallback)`, `toInt(value, fallback=0)` e `initial(name)`.
- Carga: `tokens.css` en `web.assets_backend` y en `point_of_sale._assets_pos`; `utils.js` solo en el bundle POS (`__manifest__.py:9-19`).

## 4. Vistas, menús y datos

Ninguno: el módulo no declara `data/` en el manifiesto.

## 5. Seguridad

Sin archivos de seguridad propios. La autorización se delega en grupos core (`group_pos_manager`, `group_system`) más el grupo `group_lr_config_viewer` de `la_recaida_pos_config`. ACL y reglas de ese grupo en `seguridad.md`.

## 6. Tests

`extra-addons/la_recaida_base/tests/test_shared_helpers.py` (4 tests, `post_install`):

- `test_day_bounds_cover_local_day_across_dst` (`:12-19`): en `America/New_York` el día del cambio a DST dura 23 h.
- `test_manager_authority_checks_the_requested_user` (`:21-29`): encargado POS sí; usuario público no; un manager puede consultar a otro usuario.
- `test_manager_guard_rejects_non_manager` (`:31-36`): `_lr_pos_require_manager` lanza `AccessError` con usuario público.
- `test_config_helper_rejects_invalid_or_missing_ids` (`:38-43`): `_lr_pos_config("invalid")` y `_lr_pos_config(0)` lanzan `UserError`.

## 7. Observaciones

1. `lr_is_pos_manager` considera encargado también a un administrador del sistema (`base.group_system`), no solo al grupo POS (`res_users.py:13-15`).
2. `_lr_pos_config` hace su propia comprobación de compañía; el modelo no declara reglas de registro propias (`pos_config.py:35-38`).
3. El módulo es el único sin `data/` ni vistas; todo su efecto es herencia de modelos, CSS y JS.
