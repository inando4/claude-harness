<!-- Lo mantiene el instalador de claude-harness y se reemplaza al actualizar. Tus reglas van en CLAUDE.md. -->

# Harness de Claude

Flujo opcional por trabajo: [guía y configuración](../../docs/harness-claude-spec.md). Empieza con `/harness setup`, autoriza la spec con `/harness ready specs/Draft/mi-feature.md` y luego inicia `/harness specs/Ready/mi-feature.md`. Un cambio pequeño no necesita spec: `/harness fast <pedido>`. No ejecutarlo automáticamente.

## Autorización de specs

Toda spec nueva empieza con `Estado: borrador`, incluida la creada desde una plantilla. Completarla o revisarla no permite marcarla lista. Antes de iniciar un trabajo, solo el controlador puede cambiarla a `Estado: lista para implementar` tras la confirmación del usuario, capturada por el hook: `lista`, `lista y empieza` o `LISTA PARA IMPLEMENTAR <código>`. Usa `/harness ready <ruta-spec>` para solicitar esa revisión; habilitar la spec no inicia su implementación, salvo con `lista y empieza`. Antes de editar una spec autorizada que aún no tiene trabajo, ejecuta `python3 harness/harness.py spec-draft <ruta-spec>`. Cualquier edición posterior invalida la autorización anterior. No invoques el hook ni escribas recibos para simular consentimiento.

## Carpetas de specs

Crea specs en `specs/Draft/`. El controlador las mueve a `specs/Ready/` al autorizar y a `specs/Done/` al terminar. `spec-draft` devuelve la spec a Draft; usa la ruta que devuelve el controlador. La carpeta Ready por sí sola no autoriza. Para organizar specs anteriores, consulta `python3 harness/harness.py spec-organize`; `--apply` aplica el plan con respaldo y sin trabajos activos.
