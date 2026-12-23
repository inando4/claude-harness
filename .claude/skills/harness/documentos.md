# Base de documentos para un proyecto sin documentación

Solo para un repositorio que no tiene documentos propios: ninguno, o apenas un README. **Si ya tiene documentos, no uses esta base**: [setup.md](setup.md#mapa-de-documentación) explica cómo adaptarse a los suyos.

Enseña primero la lista de archivos que crearías y para qué sirve cada uno, y créalos solo si el usuario acepta. Puede quitar los que no quiera. Ofrece esto como punto de partida, no como norma.

## Qué crear

Usa el idioma del proyecto, también en los nombres. No sustituyas lo que ya exista: completa el README y el `CLAUDE.md` sin borrar su texto.

| Archivo | Qué contiene | Cuándo |
|---|---|---|
| `CLAUDE.md` | Lo que Claude lee al empezar: mapa y reglas de trabajo | Siempre |
| `README.md` | Qué es y cómo se arranca, en pocos pasos | Siempre |
| `docs/README.md` | Índice: cada documento y qué responde | Con tres o más documentos |
| `docs/QUE-HACE.md` | Qué problema resuelve y el recorrido de quien lo usa, sin palabras técnicas | Siempre |
| `docs/ESTADO.md` | El presente: qué funciona, qué falta y qué está roto | Siempre |
| `docs/REGLAS-DEL-CODIGO.md` | Cómo está organizado, lo que no se negocia y «Qué se actualiza cuando cambia algo» | Siempre |
| `docs/TRABAJAR-EN-LOCAL.md` | Arrancar, configuración necesaria sin secretos, pruebas y a qué base se escribe | Si no cabe en el README |
| `docs/DATOS.md` | Tablas, relaciones y por qué son así | Hay base de datos |
| `docs/API.md` | Cómo se entra y qué hace cada endpoint | Hay API propia |
| `docs/PERMISOS.md` | Quién puede hacer qué | Hay roles |
| `docs/PANTALLAS.md` | Qué ve y qué hace quien lo usa, pantalla por pantalla | Hay interfaz |
| `DESIGN.md` | Colores, tipografía, componentes y sus reglas | Hay un diseño propio en el código |

Con varios repositorios, cada uno documenta lo suyo y enlaza al otro. No repitas la API en el del frontend.

## `CLAUDE.md`

Se carga entero en cada sesión: que quepa en unas 100 líneas. Es un mapa, sin estado ni historial.

1. Qué es el proyecto, en dos frases.
2. **Antes de tocar nada:** solo los avisos que llegarían tarde detrás de un enlace, como un entorno local que escribe en datos reales.
3. **Dónde está cada cosa:** una tabla «si vas a… → lee…» con los documentos creados.
4. **Reglas de trabajo:** las que diga el usuario. Pregúntale una sola vez si quiere alguna, por ejemplo cómo responder o quién hace los commits; si no, omite la sección.
5. **Mantenerlo al día:** borrar lo que dejó de ser cierto.

No copies las reglas del harness: están en `.claude/rules/harness.md` y Claude las carga solo.

## Cómo escribir

- Sácalo del código, de su configuración y de su historial. Lo que no se pueda comprobar se pregunta o se deja fuera; no lo inventes ni lo des por hecho.
- Corto y en lenguaje sencillo. Cada documento se entiende solo y cada dato vive en un solo sitio; los demás lo enlazan.
- Se cita el nombre de una sección, nunca su número.
- El presente se corrige, no se acumula: sin documentos de avance por fecha. Para eso está Git.
- Sin cifras que caducan, como cuántas pruebas, tablas o endpoints hay. Si hace falta una, escribe el comando que la da.
- Sin secretos, datos personales ni direcciones internas.

## Después

Escribe la tabla «Qué se actualiza cuando cambia algo» en `docs/REGLAS-DEL-CODIGO.md`, impórtala al mapa con `importedFrom` y guarda en `writing` las reglas de arriba que apliquen. Vuelve al [paso 3 de setup](setup.md#mapa-de-documentación). Recuerda al usuario guardar los documentos en Git antes del primer trabajo: los trabajos parten de lo que esté guardado ahí.
