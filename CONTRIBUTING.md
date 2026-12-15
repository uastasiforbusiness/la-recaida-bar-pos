# Contribuir

## Entorno

Consulta la [guía raíz](README.md) para requisitos y servicios. Prepara `.env` desde `.env.example` y levanta el entorno con Docker Compose. No añadas `.env` ni `config/odoo.conf` al repositorio.

## Flujo de trabajo

1. Trabaja en una rama y limita el cambio al módulo dueño del concern. Consulta `docs/arquitectura-actual.md` y `docs/plan-refactor-modular.md` para dependencias.
2. Ejecuta los checks antes de proponer el cambio:

   ```bash
   ruff check extra-addons/la_recaida_* scripts
   ty check extra-addons/la_recaida_* scripts
   oxlint extra-addons/la_recaida_*/static/src/js
   ```

3. Corre tests Odoo solo en una base scratch (`odoo_pos_refactor` o una BD desechable). Nunca actualices módulos ni ejecutes tests en `odoo_pos`.
4. Si cambias una pantalla POS, revisa las invariantes en `docs/pos-invariantes.md` y ejecuta la QA correspondiente. Los detalles del gate y su alcance están en `AGENTS.md`.
5. Los cambios destructivos, reinicios de contenedores y actualizaciones de producción requieren aprobación explícita del dueño.

## Commits y pull requests

Usa `[FIX]` para correcciones y `[IMP]` para mejoras, seguido del módulo o concern; redacta el asunto en español. Describe el efecto observable y las verificaciones ejecutadas. No incluyas secretos, datos de producción ni artefactos temporales.

CI ejecuta lint y una prueba inicial del módulo estándar. La matriz se ampliará al cerrar contratos adicionales. QA Playwright requiere el entorno preparado y se ejecuta localmente conforme a `AGENTS.md`.
