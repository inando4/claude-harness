# Carril rápido

Para cambios pequeños de la interfaz, del backend o de los dos en el mismo trabajo. **El carril lo decide el controlador**, nunca un modelo: cada `verify` lee el cambio real y deja en `brief.lane` el resultado y sus motivos. Antes del primer `verify` está «por decidir».

Exige todo esto: solo cambia la interfaz o código normal del backend, hasta 150 líneas de producto en total entre añadidas y borradas de todos los repositorios, sin migraciones y sin zonas sensibles: sesión, permisos y seguridad, pagos, mensajes automáticos, dependencias, configuración y despliegue, app móvil nativa y, en el backend, consultas o cambios masivos, tablas, transacciones, tareas programadas y colas, servicios externos, inteligencia artificial y datos personales que antes no se usaban ahí. En la API solo se puede añadir algo que nadie esté obligado a usar; quitar, renombrar, cambiar o exigir algo va por el completo. Lo demás, y cualquier duda, va por el completo. No partas ni disimules un cambio para que quepa y no prometas el rápido antes de que lo diga el controlador.

Lo que no aparece aquí funciona como en SKILL.md: worktrees, `verify`, aprobación del usuario, PR, CI, su merge, limpieza y correcciones, también las automáticas.

## Empezar con un pedido

1. El hook ya guardó las palabras exactas del usuario y ese mensaje es la autorización. No pidas otra frase ni crees una spec en `specs/`.
2. Mira solo el código necesario para entender el pedido. Si falta una decisión indispensable, pregúntala antes de empezar. Si claramente no es un cambio pequeño, avisa en una línea de que seguirá por el carril completo; si necesita muchas reglas, propone mejor una spec.
3. Ejecuta el `start --request` de SKILL.md:
   - `--title`: resumen de hasta 80 caracteres. Se publica en la rama y el PR, así que no lleva datos privados, nombres de personas o clientes, ni el pedido copiado.
   - `--clarification "<texto>"`, repetible: cada respuesta del usuario a tus dudas, o la descripción de una imagen o un texto pegado que no quedó en el pedido. Se guarda como escrita por Claude; si contradice el pedido, prevalece el pedido.
4. El controlador crea una spec interna con el pedido literal y dos criterios: `brief.internalSpec` lo indica y `brief.specs` da su ruta, que recibe cada agente. Es privada: su texto no va a repositorios, documentos, commits ni PR.

Repetir la orden recupera el mismo trabajo. Si `start` no encuentra el pedido, muestra su mensaje: solo el usuario puede escribirlo. Otro pedido necesita otra conversación.

## Qué cambia durante el trabajo

- **Esfuerzo:** implementador y QA con `high`, si la herramienta Agent ofrece ese parámetro. Al pasar al carril completo, `xhigh`.
- **Carril:** mira `brief.lane` después de cada `verify`. Si es `full`, dile al usuario el motivo en una línea y sigue SKILL.md entero, con la misma spec y los mismos recursos.
- **QA acotado:** con `fast`, `qa-template` crea un reporte más corto y **harness-qa** revisa solo lo que toca el cambio, en unos cinco minutos. `brief.lane.review` dice cómo: `screen`, si cambió la interfaz, usa las pantallas en Chrome visible contra el backend del trabajo; `api`, si solo cambió el backend, llama a la API real. Sigue siendo otro agente, con los previews reales: no lo sustituyas ni elijas tú la forma.
- **Subir de carril:** `lane <id> full "<motivo>"` si el cambio afecta a más de lo previsto, si QA necesita bastante más tiempo o si lo pide el usuario. No hay vuelta atrás. En `qa`, repite `qa-template <id>` y QA completa el reporte largo; en revisión humana, el trabajo vuelve a `ready_for_qa`. El controlador sube solo ante un hallazgo grave, el segundo rechazo de QA o un cambio que deje de cumplir las condiciones.
- **Dos PR:** si cambian los dos repositorios, el resumen de la revisión y `brief.publication.mergeOrder` dicen cuál se fusiona primero: el que sirve la API. Díselo al usuario tal cual al pedir la aprobación y en tu mensaje final.
- **Documentación:** con mapa, invoca a **harness-documenter** solo si en `brief.documentation.documents` queda alguno `pending`, o si el implementador nombró un documento para algo de `toJudge` o para los archivos sin regla. Para un `pending` que claramente no cambia basta `finish <id> --unchanged "<documento>" "<motivo>"`. Sin mapa, decide el traspaso del implementador: con `ninguno`, `finish <id>` directo; si nombra alguno, o no consta, invócalo solo para esas secciones. Un documento de otro repositorio abre allí otro PR: dilo antes de pedir la aprobación.
