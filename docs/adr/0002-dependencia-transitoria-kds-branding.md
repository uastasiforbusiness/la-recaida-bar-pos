# ADR 0002 — Dependencia transitoria `la_recaida_kds → la_recaida_branding`

- **Fecha:** 2026-12-14
- **Estado:** Aceptado con deuda planificada para Etapa 3
- **Ámbito:** Etapa 2 del refactor modular

## Contexto

Los RPC de impresoras (`lr_admin_printer_test`, `lr_admin_printer_save`,
`lr_admin_printer_delete`, `lr_receipt_printer_save`, `lr_admin_set_station`) vivían en
`la_recaida_pos_admin`, pero operan sobre `kds.printer`, `pos.printer` y
`pos.category.kds_station`, dominio de `la_recaida_kds`.

Los métodos necesitaban `_lr_admin_require_manager` y `_lr_admin_config`, definidos en
`la_recaida_pos_admin`. Como `pos_admin` ya depende de `kds`, hacer que `kds` dependa de
`admin` crearía un ciclo. La autoridad real de encargado vive en
`res.users.lr_is_pos_manager` de `la_recaida_branding`, y la validación de compañía de
`pos.config` ya existía en `branding` como `_lr_catalog_config`.

## Decisión

Mover los cinco RPC a `la_recaida_kds` y añadir `la_recaida_branding` a sus `depends`.
`branding` expone dos helpers genéricos de transición:

- `_lr_pos_require_manager()` — misma comprobación y mensaje que
  `_lr_admin_require_manager`;
- `_lr_pos_config(config_id)` — delega en `_lr_catalog_config`, sin duplicar validación.

`la_recaida_kds` usa esos helpers. No se crea un ciclo: `branding` no depende de `kds`.
El `depends` de `kds` cambió y requiere `-u la_recaida_kds` al desplegar en una base ya
instalada.

## Consecuencias

- Los RPC conservan nombres, firmas, validaciones y mensajes.
- `la_recaida_kds` ahora instala `branding`; es una dependencia de transición, no el
  destino arquitectónico.
- Etapa 3 extraerá autoridad de encargado, validación de config y fechas a
  `la_recaida_base`; entonces `kds` dependerá de `base` (o del módulo mínimo) y se
  eliminará esta arista hacia `branding`.
