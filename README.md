# Claude Harness

[![CI](https://github.com/inando4/claude-harness/actions/workflows/ci.yml/badge.svg)](https://github.com/inando4/claude-harness/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Un flujo reutilizable para implementar specs con **Claude Code**, comprobar el resultado y revisarlo antes de publicarlo. Un controlador Python coordina worktrees Git, pruebas, entornos locales, agentes de implementación/QA/documentación y aprobaciones humanas.

**Borrador → autorización de la spec → implementación → tests → QA en navegador → revisión humana → documentación.** Si habilitas publicación: **PR → CI → tu merge → limpieza del entorno temporal**.

Se instala dentro de tu proyecto. Admite un único repositorio o backend/frontend con Git separados; cada trabajo tiene sus propios worktrees y servicios. PostgreSQL usa un clon local a partir de un backup autorizado. También admite proyectos sin base de datos.

## Requisitos

- **Linux**, Python **3.10+** y Git. La gestión de procesos usa `/proc` y `fcntl`; Windows nativo y macOS no están soportados.
- [Claude Code](https://code.claude.com/docs/en/overview) instalado y autenticado. El harness utiliza tu sesión y sus permisos; no incluye una suscripción ni acceso a modelos.
- [Graphify](https://github.com/Graphify-Labs/graphify) en el `PATH`, con los comandos `graphify . --code-only` y `graphify query`. El paquete Python se llama `graphifyy`; sigue la instalación de su repositorio.
- Node.js/npm (`npx`), Google Chrome y un escritorio gráfico para QA visual. El lanzador usa una versión fijada de Playwright MCP.
- Las herramientas y dependencias de tu stack. Docker si el proyecto usa PostgreSQL; [GitHub CLI](https://cli.github.com/) autenticado si habilitas PR/CI.

El adaptador genérico ejecuta los comandos de tu proyecto y lee informes JUnit. Las plantillas requieren configuración asistida: no garantizan compatibilidad automática con todos los frameworks. Otros motores de base de datos necesitan un adaptador.

## Instalar

Clona el paquete completo y ejecútalo desde su raíz:

```bash
git clone https://github.com/inando4/claude-harness.git
cd claude-harness
python3 harness/install.py /ruta/a/tu-proyecto --dry-run
python3 harness/install.py /ruta/a/tu-proyecto
```

El destino debe ser un repositorio Git existente; necesitará al menos un commit antes de iniciar trabajos. Sustituye `/ruta/a/tu-proyecto` por su ruta real. Si backend y frontend tienen repositorios separados, instala solo en el backend: setup incorpora el frontend al mismo controlador.

El instalador incorpora `harness/`, la skill `/harness`, tres agentes, sus reglas en `.claude/rules/harness.md`, la guía, la plantilla de spec y el hook local de autorización. No escribe en tu `CLAUDE.md` y conserva los permisos ajenos al harness; ante archivos incompatibles se detiene antes de escribir. No copies únicamente `install.py`: necesita el resto del repositorio.

Abre **una sesión nueva de Claude Code en el proyecto destino** y escribe:

```text
/harness setup
```

Claude revisa el stack y configura comandos de tests, builds, servicios, informes y conexión local. Si usa PostgreSQL, necesitará la ruta de un backup autorizado y anonimizado, además de una cuenta sintética para QA. El harness no extrae datos de producción. La validación de setup no sustituye las pruebas y el QA de cada funcionalidad.

Setup también te propone un **mapa de documentación**: «si cambia esto, se actualiza este documento». Si ya tienes documentos, aprende cómo los usas y se adapta, sin reorganizarlos ni reescribirlos; si no tienes, te ofrece una base con su `CLAUDE.md`. Después, cada trabajo sabe qué documentos tocan y ninguno se queda sin revisar. Es opcional.

## Implementar una spec

1. Crea `specs/Draft/mi-feature.md` desde `specs/plantilla-spec.md` y completa sus criterios. Empieza en **borrador**.
2. Escribe `/harness ready specs/Draft/mi-feature.md`. Revisa el alcance y responde `lista`, o `lista y empieza` para que el trabajo arranque ahí mismo. El controlador la mueve a `Ready`.
3. Si respondiste solo `lista`, inicia el trabajo cuando quieras con `/harness specs/Ready/mi-feature.md`.
4. Revisa el resultado en la URL local que recibas después de tests y QA. Entrega feedback o responde `apruebo`.

La autorización corresponde a una versión concreta: editar el contenido invalida el permiso. Escribir a mano «lista para implementar» o mover el archivo a `Ready` no la autoriza. La aprobación de la spec y la aprobación de la entrega son independientes.

Las carpetas representan el ciclo **`Draft` → `Ready` → `Done`**: borradores o pendientes de autorización, versiones autorizadas, y trabajos terminados. Para specs con adjuntos usa `specs/Draft/mi-feature/spec.md`; el controlador mueve la carpeta completa, conserva sus recursos y ajusta los enlaces Markdown. Antes de editar una spec autorizada sin trabajo abierto, usa `python3 harness/harness.py spec-draft specs/Ready/mi-feature.md`: vuelve a `Draft` y revoca el permiso.

Usa una conversación por spec. El límite predeterminado es dos trabajos simultáneos y quince ciclos de corrección por trabajo. Los agentes heredan el modelo elegido en tu sesión. Con publicación habilitada, el controlador abre los PR y espera CI y **tu merge** antes de limpiar; no fusiona automáticamente. Si el CI falla o un análisis externo marca algo, el harness intenta arreglarlo solo en el mismo PR si es algo pequeño y sin riesgo; lo autorizas al aprobar y se apaga con `publication.autoFix: false`. Lo demás se corrige ahí mismo contigo: Claude te muestra el contenido exacto y solo se sube cuando respondes `sí`.

## Cambios pequeños

Para un ajuste pequeño no hace falta escribir una spec. En una sesión nueva:

```text
/harness fast En la lista de clientes, el botón Guardar no se ve en el celular
```

Ese mensaje es la autorización. El controlador, no Claude, decide con el cambio real si basta el **carril rápido**: toca la interfaz, el backend o los dos, hasta 150 líneas de producto en total, sin migraciones, sin zonas sensibles como sesión, pagos, mensajes automáticos, consultas masivas o dependencias, y sin quitar ni cambiar nada de la API que ya existe. En ese carril el QA se limita a lo que cambió: las pantallas, en escritorio y teléfono, o llamadas reales a la API si solo cambió el backend. Si hay dos PR, el resumen te dice cuál fusionar primero. Si algo no cumple, el trabajo sigue por el carril completo, sin empezar de nuevo. Tu revisión, el CI y tu merge no cambian. Los documentos que toque el cambio también se actualizan antes del PR. Tus palabras quedan en tu equipo: al PR solo llega un título corto.

`/harness full specs/Ready/mi-feature.md` pide el carril completo desde el inicio.

## Actualizar una instalación

Cuando no haya trabajos activos en el proyecto destino, desde tu copia de este paquete:

```bash
git pull --ff-only
python3 harness/install.py /ruta/a/tu-proyecto --update --dry-run
python3 harness/install.py /ruta/a/tu-proyecto --update
```

El instalador bloquea actualizaciones con trabajos abiertos, respalda los archivos reemplazados y conserva configuración, permisos y estado local. Aplica únicamente migraciones de configuración reconocidas. Abre otra sesión de Claude Code para cargar los cambios; repite `/harness setup` si el controlador pide revalidar la configuración o el entorno.

Para organizar specs anteriores, ejecuta desde el proyecto destino, sin trabajos abiertos:

```bash
python3 harness/harness.py spec-organize
python3 harness/harness.py spec-organize --apply
```

El primer comando muestra el plan. El segundo mueve los archivos con respaldo en `.harness/spec-moves/`, preserva las autorizaciones vigentes y ajusta enlaces. Solo pasan a `Ready` las specs con recibo válido; las marcadas `TERMINADO` pasan a `Done`. Las demás quedan en `Draft`. Las specs ya archivadas en `Done` permanecen allí; la plantilla se conserva en la raíz. Una colisión detiene el plan antes de mover archivos. Actualizar el instalador por sí solo crea las carpetas, sin reclasificar specs.

## Documentación y límites

- [Guía completa y referencia de configuración](docs/harness-claude-spec.md)
- [Plantilla de spec](specs/plantilla-spec.md)
- [Limitaciones y pendientes conocidos](docs/harness-pendientes.md)
- [Cómo contribuir y ejecutar pruebas](CONTRIBUTING.md)

Este repositorio distribuye código, plantillas y pruebas. `harness/config.json` se genera en cada proyecto mediante el instalador; el paquete fuente no es una aplicación donde debas ejecutar `/harness setup`. Los estados `.harness/`, backups, credenciales y conversaciones permanecen locales.

El harness ejecuta procesos con los permisos de tu usuario. Sus controles de flujo y las aprobaciones de Claude no constituyen un sandbox contra código malicioso. Usa proyectos confiables y datos sintéticos o anonimizados para las pruebas. No incluyas secretos ni datos de usuarios al abrir un issue.

## Licencia

[MIT](LICENSE). Puedes utilizar, modificar y redistribuir el código conservando el aviso de licencia. Proyecto independiente, sin afiliación oficial con Anthropic; Claude Code y las demás herramientas conservan sus propias condiciones.
