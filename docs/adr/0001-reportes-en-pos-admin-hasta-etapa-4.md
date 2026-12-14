# ADR 0001 — Los reportes permanecen en `la_recaida_pos_admin` durante Etapa 2

- **Fecha:** 2026-12-14
- **Estado:** Aceptado
- **Ámbito:** Etapa 2 del refactor modular (`refactor/etapa-2-*`)

## Contexto

Los RPC de reportes de la consola (`_lr_reports_bounds`, `lr_reports_data`,
`lr_session_z`, `lr_reports_csv`, `lr_reports_pdf`) viven en
`la_recaida_pos_admin`. El plan los asigna a `la_recaida_audit`, dueño del dominio de
reportes de excepción y evidencia.

El grafo actual tiene `la_recaida_audit → la_recaida_pos_admin`
(`extra-addons/la_recaida_audit/__manifest__.py`) y también
`la_recaida_inventory → la_recaida_pos_admin`. Añadir `pos_admin → audit` antes de
romper esas aristas produce un ciclo de módulos Odoo y un orden de instalación/upgrade
impredecible.

## Decisión

En Etapa 2 los reportes se quedan en `la_recaida_pos_admin` junto con su
implementación y su UI. No se crea una dependencia `pos_admin → audit`.

El movimiento de reportes a `la_recaida_audit` se hará en Etapa 4, después de:

1. romper `inventory → pos_admin` y `audit → pos_admin`;
2. invertir la dependencia para que `pos_admin` pueda depender de `audit` (o extraer
   la parte compartida a `la_recaida_base`);
3. migrar los xmlid/vistas/menús de reportes con script idempotente en
   `odoo_pos_refactor`.

## Consecuencias

- Etapa 2 conserva los nombres de RPC y el contrato de la consola sin cambios.
- La deuda queda visible en este ADR y en `docs/arquitectura-actual.md`.
- No se mueven vistas ni datos de reportes en esta etapa.
