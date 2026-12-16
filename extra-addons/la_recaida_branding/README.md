# La Recaída Branding

Identidad visual compartida y experiencia visual del POS: tokens, tema, fuentes, componentes y utilidades de interfaz.

## Dependencias

Requiere `point_of_sale`, `pos_restaurant`, `pos_hr`, `l10n_mx`, `stock` y `hr`.

## Configuración

Activa el tema y configura la apariencia desde los ajustes POS existentes. El shell del POS (rail, `pos_sidebar.js`, `pos_shell.js/xml/css`) y los parches que lo extienden viven en `la_recaida_pos_admin`; este módulo conserva solo identidad visual y utilidades compartidas. No contiene reglas de caja ni CRUD de catálogo; esos dominios pertenecen a sus módulos respectivos.

## Datos y assets

Las vistas backend se cargan desde `views/`; CSS, XML y JavaScript se registran en `assets` del manifest. No requiere datos de negocio iniciales.

Parte del ecosistema La Recaída POS.
