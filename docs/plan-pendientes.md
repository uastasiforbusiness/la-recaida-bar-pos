# Plan de pendientes — POS La Recaída

Fecha: 2026-12-07
Estado: fases 0–9 implementadas y desplegadas en producción.
Objetivo: cerrar riesgos operativos y dejar el POS listo para uso diario, sin volver al backend de Odoo.

---

## P0 — Antes de operar con clientes reales (1–2 días)

> **Estado 2026-12-07:** 1–4 hechos (master password rotada, `list_db=False`, 8069 solo localhost, cron de respaldo instalado). 5–6 dependen de conteo físico de stock y de la IP de la impresora; la pantalla para capturarlos ya existe.

| # | Pendiente | Acción | Aceptación |
|---|---|---|---|
| 1 | Contraseña maestra débil | Cambiar `admin_passwd = admin` en `config/odoo.conf` por un secreto fuerte; regenerar con `setup.sh` o editar `.env` | `/web/database/manager` no acepta `admin` |
| 2 | Gestor de bases expuesto | `list_db = False` en producción; dejar `True` solo en staging | No se listan ni crean bases desde el navegador |
| 3 | HTTP plano expuesto en LAN | Publicar `8069` solo en `127.0.0.1` si se usa el proxy HTTPS 8443; firewall LAN solo 8443 | POS entra por HTTPS; 8069 no responde desde tablets |
| 4 | Respaldo no programado | Instalar cron de `scripts/backup_odoo.sh`; copia externa/NAS; prueba de restauración | Respaldo diario y restauración de una copia en staging |
| 5 | Stock real vacío | Cargar existencias de los 23 productos, definir mínimos y activar 86 automático | Inventario coincide con barra; agotados se marcan solos |
| 6 | Impresora física no verificada | Configurar IP/puerto, probar ticket y comanda en barra/cocina | Ticket y comanda salen sin recortes |

### Cron sugerido

```cron
0 3 * * * /home/recaida/Desktop/UASTASI/scripts/backup_odoo.sh >> /home/recaida/backups/backup.log 2>&1
```

---

## P1 — Estabilización (1–2 semanas)

> **Estado 2026-12-07:** 7, 8, 11 y 13 hechos. Pendientes: 9 (aviso auditlog), 10 (IVA histórico) y 12 (tests automatizados).

| # | Pendiente | Detalle | Prioridad |
|---|---|---|---|
| 7 | Productos archivados | No hay vista/reactivación en Carta; hoy se archiva y desaparece. Añadir filtro “Archivados” y botón Reactivar | Alta |
| 8 | Etiquetas en inglés | `Daily`, `At closing`, `Tax-Included Price` vienen de Odoo; mapear a español en la consola | Media |
| 9 | Aviso auditlog | `Model auditlog.log.line.view has no table` al arrancar; revisar versión OCA o silenciar el modelo | Media |
| 10 | IVA histórico | Ventas anteriores al ajuste tienen impuesto $0; decidir si se corrigen/reportan aparte. No tocar documentos históricos sin contador | Media |
| 11 | 86 inmediato al vender | Hoy se recalcula al ajustar y por cron cada 5 min; evaluar hook al pagar la orden | Media |
| 12 | Pruebas automatizadas | Añadir `TransactionCase` de permisos/servicios y E2E Playwright de venta, KDS, inventario y configuración | Alta |
| 13 | Prueba de restauración | Restaurar el `.dump` más reciente en una base temporal y validar login/POS | Alta |

---

## P2 — Roadmap funcional (no bloqueante)

| # | Pendiente | Nota |
|---|---|---|
| 14 | CFDI / timbrado SAT | `l10n_mx` no timbra; requiere PAC o proveedor externo. Proyecto separado |
| 15 | Autopedido QR / pago online | `pos_self_order` está instalado pero apagado; definir alcance y flujo |
| 16 | Reportes exportables | CSV/PDF de ventas y Z; hoy solo consulta e impresión |
| 17 | Multi-terminal y roles finos | Validar tablets, supervisores y límites por caja |
| 18 | Pantalla cliente | Tema ya aplicado; falta flujo y contenido |
| 19 | KDS con tiempos/reportes | Hoy muestra tiempos en tooltip; faltan métricas de preparación |

---

## Seguridad y operación

- `.env`, `config/odoo.conf` y `config/nginx/certs/` no están versionados; mantenerlos fuera de git.
- PIN de staging `1111` y credenciales `admin/admin` son solo de staging; no replicar en producción.
- Revisar periódicamente usuarios con `group_pos_manager` y grupos de configuración.
- El POS no ejecuta respaldos; solo muestra el último registrado.
- HTTPS 8443 es necesario para el service worker/offline en tablets; HTTP 8069 solo para diagnóstico local.

---

## Orden recomendado

1. P0 1–6 (seguridad, respaldo, stock e impresora).
2. P1 12–13 (tests y restauración).
3. P1 7–11 (UX y datos).
4. P2 según negocio.

## Estimación

- P0: 1–2 días.
- P1: 8–12 días.
- P2: por definir con el negocio.
