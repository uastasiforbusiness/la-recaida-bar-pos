# ADR 0001 — Los reportes permanecen en `la_recaida_pos_admin` durante Etapa 2

- **Fecha:** 2026-12-14
- **Estado:** Cumplido (Etapa 4, 2026-12-15)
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

## Ejecución en Etapa 4 (2026-12-15)

- Se rompieron `inventory -> pos_admin` y `audit -> pos_admin`; `pos_admin` ahora depende
  de `audit`. Los RPC `lr_reports_*`/`lr_session_z` viven en `la_recaida_audit`
  (`models/pos_config_reports.py`) y se guardan con `_lr_pos_require_viewer` /
  `_lr_pos_config` de `la_recaida_base`.
- La UI del panel de auditoría (js/xml/css) quedó en `la_recaida_pos_admin` por ser
  extensión del shell de consola (regla 5 de `AGENTS.md`); el dominio auditor sigue
  decidiendo el acceso en el servidor vía `la_recaida_audit.group_lr_audit_viewer`.
- Registro completo: `docs/historico/etapas-3-6-2026-12-15.md`.
