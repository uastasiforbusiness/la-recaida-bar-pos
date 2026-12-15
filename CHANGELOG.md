# Changelog

Este archivo sigue [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed
- 2026-12-15: upgrade aplicado en producción `odoo_pos` (backup
  `odoo_pos_20261215_131815.dump` + filestore). Nuevos `la_recaida_base`
  20.0.3.0.0, `la_recaida_cash` 20.0.3.0.0 y `la_recaida_catalog` 20.0.1.0.0
  instalados; xmlids de gaveta y del cron `cron_lr_auto_86` migrados de
  namespace; `lr_reports_*`/`lr_session_z` sirven desde `la_recaida_audit`;
  sesión abierta 00148 intacta. Evidencia: `docs/historico/etapas-3-6-2026-12-15.md`.

### Added
- Gate 0, documentación de invariantes y diagnóstico de refactor modular (Etapas 1–2).
- Higiene del repositorio: exclusión de `__pycache__` y archivos `.pyc`.
- Empaquetado profesional: `LICENSE` LGPL-3, READMEs por módulo, `CHANGELOG.md`,
  metadatos de manifest (`website`, `application`, `license`) y versiones `20.0.x.y.z`.
- CI: `.github/workflows/ci.yml` (lint + tests Odoo en BD limpia), `.pre-commit-config.yaml`,
  `CONTRIBUTING.md` y badge en el README raíz.
- Etapa 3a: `la_recaida_base` (fechas, permisos, tokens) y helper `_lr_pos_is_viewer` /
  `_lr_pos_require_viewer` compartidos.

### Changed
- Etapa 4: los RPC de reportes (`lr_reports_*`, `lr_session_z`) pasan de
  `la_recaida_pos_admin` a `la_recaida_audit`, dueño del dominio de reportes
  (ADR 0001). La consola ahora depende de auditoría; se rompe la arista
  `audit -> pos_admin`.
- Etapa 4: la pantalla de inventario (JS/XML/SCSS, campo `lr_auto_86`, su cron y el
  hook `pos.order` de recuento 86) se mueve de `la_recaida_pos_admin` a
  `la_recaida_inventory`; template `la_recaida_inventory.LrInventoryScreen`. El cron
  `cron_lr_auto_86` migra de namespace con `upgrades/20.0.3.0.0/pre-migration.py`.
- Etapa 4: el panel de auditoría del POS (UI) se mueve de `la_recaida_audit` a
  `la_recaida_pos_admin` (dueño del shell); el acceso se decide en el servidor con el
  grupo `la_recaida_audit.group_lr_audit_viewer`.
- Versión de manifests: base 20.0.3.0.0, audit 20.0.4.0.0, inventory 20.0.3.0.0,
  pos_admin 20.0.5.0.0.

### Fixed
- Etapa C: contrato de tests verde en `odoo_pos_refactor` (parches de harness en
  kds/audit/employees/inventory y fixes funcionales clasificados por commit).
