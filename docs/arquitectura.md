# Arquitectura

> Derivada del código el 2026-12-16 (manifiestos, `security/`, controllers y assets). La documentación anterior está archivada en `docs/_legacy/` y no se usó como fuente.

## 1. Stack

- Odoo 20 Community con POS. Módulos core usados por los addons propios: `point_of_sale`, `pos_restaurant`, `pos_hr`, `hr`, `hr_attendance`, `l10n_mx`, `stock`, `product`, `account`.
- 12 addons propios en `extra-addons/la_recaida_*`.
- 4 addons de terceros en `extra-addons/`: `auditlog`, `auto_backup`, `web_dark_mode`, `web_responsive`. No se editan; lo propio se hereda desde un módulo propio.
- Despliegue y operación: `docker-compose.yml`, `config/`, `scripts/`.

## 2. Inventario de módulos

Convención de esta sección: `:N` es una línea de `extra-addons/<módulo>/__manifest__.py`. La versión de cada módulo está en `:3`.

| Módulo | App | `depends` propios | `depends` core/terceros | `post_init_hook` | Fuente (`depends`) |
|---|---|---|---|---|---|
| `la_recaida_base` | no | — | `point_of_sale` | — | `:8` |
| `la_recaida_branding` | no | `la_recaida_base` | `point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx`, `stock`, `hr` | — | `:8` |
| `la_recaida_employees` | no | `la_recaida_branding`, `la_recaida_base` | `hr`, `hr_attendance`, `pos_hr`, `point_of_sale` | `:41` | `:8-15` |
| `la_recaida_kds` | no | `la_recaida_base` | `point_of_sale`, `pos_restaurant` | — | `:8` |
| `la_recaida_catalog` | no | `la_recaida_base` | `point_of_sale`, `product`, `account` | — | `:8` |
| `la_recaida_cash` | no | `la_recaida_base`, `la_recaida_employees` | `point_of_sale`, `pos_hr`, `hr`, `hr_attendance` | — | `:8-15` |
| `la_recaida_inventory` | no | `la_recaida_base`, `la_recaida_kds`, `la_recaida_pos_ops` | `stock` | `:35` | `:8-13` |
| `la_recaida_pos_config` | sí (`:35`) | `la_recaida_kds`, `la_recaida_branding`, `la_recaida_base`, `la_recaida_cash` | `point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx` | — | `:8-17` |
| `la_recaida_pos_ops` | no | `la_recaida_branding`, `la_recaida_base`, `la_recaida_kds`, `la_recaida_pos_config`, `la_recaida_employees` | `point_of_sale`, `pos_restaurant` | — | `:8-16` |
| `la_recaida_audit` | no | `la_recaida_base`, `la_recaida_branding`, `la_recaida_pos_ops`, `la_recaida_employees`, `la_recaida_cash`, `la_recaida_kds`, `la_recaida_inventory` | `point_of_sale`, `pos_hr`, `auditlog` | — | `:8-19` |
| `la_recaida_pos_admin` | no | `la_recaida_branding`, `la_recaida_base`, `la_recaida_kds`, `la_recaida_pos_config`, `la_recaida_employees`, `la_recaida_cash`, `la_recaida_pos_ops`, `la_recaida_catalog`, `la_recaida_audit` | `point_of_sale`, `stock`, `pos_hr`, `auditlog` | `:51` | `:8-22` |
| `la_recaida_pos_standard` | sí (`:27`), `auto_install` (`:28`) | `la_recaida_branding`, `la_recaida_kds`, `la_recaida_pos_config`, `la_recaida_employees`, `la_recaida_pos_ops`, `la_recaida_pos_admin`, `la_recaida_inventory` | `point_of_sale`, `pos_restaurant` | `:25` | `:8-18` |

## 3. Dependencias entre módulos propios

### 3.1 Grafo

42 aristas, 0 ciclos. La flecha apunta de la dependencia al dependiente (orden de carga).

```mermaid
flowchart LR
  base --> branding
  base --> kds
  base --> catalog
  base --> employees
  branding --> employees
  base --> cash
  employees --> cash
  kds --> pos_config
  branding --> pos_config
  base --> pos_config
  cash --> pos_config
  kds --> pos_ops
  branding --> pos_ops
  base --> pos_ops
  pos_config --> pos_ops
  employees --> pos_ops
  kds --> inventory
  pos_ops --> inventory
  base --> inventory
  branding --> pos_admin
  base --> pos_admin
  kds --> pos_admin
  pos_config --> pos_admin
  employees --> pos_admin
  cash --> pos_admin
  pos_ops --> pos_admin
  catalog --> pos_admin
  audit --> pos_admin
  base --> audit
  branding --> audit
  pos_ops --> audit
  employees --> audit
  cash --> audit
  kds --> audit
  inventory --> audit
  branding --> pos_standard
  kds --> pos_standard
  pos_config --> pos_standard
  employees --> pos_standard
  pos_ops --> pos_standard
  pos_admin --> pos_standard
  inventory --> pos_standard
```

### 3.2 Profundidad (camino más largo desde `base`)

| Nivel | Módulos |
|---|---|
| 0 | `la_recaida_base` |
| 1 | `la_recaida_branding`, `la_recaida_kds`, `la_recaida_catalog` |
| 2 | `la_recaida_employees` |
| 3 | `la_recaida_cash` |
| 4 | `la_recaida_pos_config` |
| 5 | `la_recaida_pos_ops` |
| 6 | `la_recaida_inventory` |
| 7 | `la_recaida_audit` |
| 8 | `la_recaida_pos_admin` |
| 9 | `la_recaida_pos_standard` |

La cadena más larga es `base → branding → employees → cash → pos_config → pos_ops → inventory → audit → pos_admin → pos_standard`.

### 3.3 Módulos más dependeridos

| Módulo | Dependientes |
|---|---|
| `la_recaida_base` | 11 |
| `la_recaida_branding` | 6 |
| `la_recaida_kds` | 6 |
| `la_recaida_employees` | 5 |
| `la_recaida_pos_ops` | 4 |
| `la_recaida_pos_config` | 3 |
| `la_recaida_cash` | 3 |
| `la_recaida_inventory` | 2 |
| `la_recaida_audit` | 1 |
| `la_recaida_catalog` | 1 |
| `la_recaida_pos_admin` | 1 |
| `la_recaida_pos_standard` | 0 |

## 4. Mapa de assets

Convención: `:N` es una línea del manifiesto del módulo indicado.

| Bundle | Módulos que aportan | Fuente |
|---|---|---|
| `point_of_sale._assets_pos` | `la_recaida_base`, `la_recaida_branding`, `la_recaida_catalog`, `la_recaida_employees`, `la_recaida_cash`, `la_recaida_inventory`, `la_recaida_pos_config`, `la_recaida_pos_ops`, `la_recaida_pos_admin`, `la_recaida_audit` | base `:15-18`; branding `:22-39`; catalog `:10-14`; employees `:26-33`; cash `:21-24`; inventory `:29-33`; pos_config `:30-32`; pos_ops `:25-36`; pos_admin `:30-46`; audit `:45-47` |
| `web.assets_backend` | `la_recaida_base`, `la_recaida_branding`, `la_recaida_audit` | base `:12-14`; branding `:15-17`; audit `:40-44` |
| `web.assets_frontend` | `la_recaida_branding` | branding `:18-21` |
| `point_of_sale.customer_display_assets` | `la_recaida_branding` | branding `:40-45` |
| `web.assets_tests` | `la_recaida_employees`, `la_recaida_pos_ops`, `la_recaida_pos_admin` | employees `:34-36`; pos_ops `:37-39`; pos_admin `:27-29` |

`la_recaida_kds` y `la_recaida_pos_standard` no aportan assets: el KDS sirve sus pantallas como HTML/JS inline desde el controller (ver `rpc.md`).

El orden de carga del bundle POS lo fija la dependencia de módulos; dentro de cada manifiesto, el orden de la lista es literal. Los tokens compartidos (`tokens.css`) entran primero por `la_recaida_base` (`:15-18`).

## 5. Puntos de entrada y datos

| Módulo | `post_init_hook` | `data/` declarado | Fuente |
|---|---|---|---|
| `la_recaida_audit` | — | secuencia, cron, tipos y motivos de auditoría | `:20-38` |
| `la_recaida_inventory` | `:35` | secuencia, ubicación de stock, reglas `auditlog`, cron | `:14-27` |
| `la_recaida_kds` | — | cron | `:9-17` |
| `la_recaida_employees` | `:41` | umbrales de jornada | `:16-24` |
| `la_recaida_pos_ops` | — | avisos | `:17-23` |
| `la_recaida_pos_standard` | `:25` | datos del estándar | `:19-24` |
| `la_recaida_pos_admin` | `:51` | reglas `auditlog` | `:23-25` |
| `la_recaida_base`, `la_recaida_branding`, `la_recaida_catalog`, `la_recaida_cash`, `la_recaida_pos_config` | — | ninguno | — |

Controllers HTTP: solo `la_recaida_kds` y `la_recaida_pos_admin`; rutas y contratos en `rpc.md`.

## 6. Observaciones (estado actual, sin corregir)

1. La cadena de dependencias llega a profundidad 9: cualquier cambio en `base` arrastra la carga de los 12 módulos.
2. `la_recaida_inventory` (dominio de inventario) depende de `la_recaida_pos_ops` y `la_recaida_kds`; `la_recaida_pos_config` (configuración) depende de `la_recaida_cash` y `la_recaida_kds`. Son acoplamientos entre dominios, inventariados como deuda transitoria en `AGENTS.md`.
3. `la_recaida_pos_admin` es el mayor consumidor: depende de 9 módulos propios y de `auditlog`.
4. `la_recaida_audit` y `la_recaida_pos_admin` son los únicos que dependen de `auditlog`.
5. `la_recaida_pos_standard` tiene `application: True` y `auto_install: True`: se instala solo al cumplirse sus dependencias.
6. `la_recaida_branding` aporta 18 entradas al bundle POS (`:22-39`), más que cualquier otro módulo, aunque su concern declarado sea identidad visual.
7. `la_recaida_base` es el único módulo propio sin `data/` ni assets de backend propios fuera de tokens/utilidades.
8. Las versiones de los módulos van de `20.0.1.0.0` (`catalog`) a `20.0.6.0.0` (`pos_admin`); no están alineadas.
