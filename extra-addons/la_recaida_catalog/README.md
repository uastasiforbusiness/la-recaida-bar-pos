# La Recaída Catálogo

Addon de dominio para la carta del POS y la administración de productos que se venden en ella.

## Responsabilidades

- Lectura de productos, categorías, impuestos y precio en la pantalla Carta.
- Alta y edición validada de productos desde el POS.
- Disponibilidad y archivo reversible de productos, sin borrar su historial.
- Campo `product.template.lr_pos_archived` y RPC `pos.config.lr_catalog_*`.
- Pantalla Carta y sus assets propios del POS.

## Límites

- No contiene tema, logo, fuentes ni shell de navegación.
- No eleva ACLs globales de productos; las escrituras elevadas se limitan a los métodos validados del catálogo.
- El precio de venta sigue siendo el precio final de carta; los impuestos se asignan desde la compañía.
- No archiva productos con líneas de órdenes abiertas.
- `la_recaida_pos_admin` consume estas APIs y `la_recaida_branding` monta la navegación; el catálogo no depende de esos módulos.

## Dependencias

`point_of_sale`, `product`, `account` y `la_recaida_base`.

## Verificación

Pruebas Odoo: `la_recaida_catalog/tests/`.

```bash
docker compose exec odoo odoo -d odoo_pos_refactor --test-tags /la_recaida_catalog --stop-after-init
```

Los ensayos de actualización se ejecutan únicamente en `odoo_pos_refactor`; `odoo_pos` no se actualiza como parte de esta migración.
