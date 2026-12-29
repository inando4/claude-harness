# Limitaciones y pendientes conocidos

Estado de la distribución pública: 23 de diciembre de 2026. Esta lista registra trabajo pendiente; no implica que las correcciones estén implementadas ni autoriza cambios en instalaciones existentes.

## Compatibilidad

- Linux es la plataforma soportada. La gestión de procesos depende de `/proc`, grupos de procesos y `fcntl`; Windows nativo y macOS necesitan adaptación.
- Se admiten PostgreSQL y proyectos sin base. Otros motores requieren un adaptador. Las plantillas son ejemplos que setup debe adaptar y validar.
- La configuración asistida depende de Claude Code y de las herramientas del proyecto. La suite determinista no acredita que el modelo configure correctamente cualquier stack desconocido.
- QA visual requiere Chrome y escritorio gráfico. No hay un modo cloud completo ni un servicio que reactive por sí solo conversaciones cerradas.

## Fiabilidad que debe mejorarse

1. **Recuperación de volúmenes en modo local.** La creación y validación de etiquetas Docker no es consistente cuando publicación está deshabilitada. `resume-runtime` puede fallar si Docker devuelve `Labels: null`. Hay que etiquetar recursos propios con independencia del modo de publicación y rechazar recursos sin identidad de forma controlada. No adoptar ni borrar un volumen ajeno para resolverlo.
2. **Aislamiento de todas las pruebas de base.** El preflight estático detecta patrones frecuentes, pero no demuestra todos los destinos de conexión. Los comandos del proyecto deben usar el clon del trabajo o una base sintética propia. Una suite con conexiones fijas a una base compartida puede agotar conexiones y comprometer el aislamiento; requiere corregir su configuración antes de usarla.
3. **Preflight y diagnóstico de infraestructura.** Ampliar detección temprana de outputs enlazados, tests omitidos, colisiones de versiones de migración y residuos de compilación. Mejorar la clasificación de fallos de infraestructura durante checks para evitar consumir ciclos como si fueran errores del producto.
4. **Contexto inicial de QA.** La primera captura puede producir un delta de archivos demasiado amplio. Compararla con la base real del trabajo reduciría lecturas sin sustituir la comprobación de evidencia vigente.
5. **Cierre local frente a publicación.** Con `publication.enabled: false`, `completed` indica cierre local y puede conservar el preview. La descripción de autorización todavía debe adaptarse mejor a ese modo; no inferir que existe un PR, que pasó CI o que se limpiaron recursos por ver ese estado.
6. **Correcciones en un PR publicado.** El camino corto cubre un PR abierto cuyo historial solo avanza. Quedan casos sin una salida automática:
   - Un PR fusionado con commits que el trabajo no incorporó antes queda bloqueado. Se conserva todo; se cierra con `cancel` y se limpia a mano.
   - Los commits subidos al PR mientras el trabajo está de nuevo en implementación no se adoptan si la siguiente publicación también cambia ese repositorio. Hay que llevarlos a otra rama y dejar la del PR en el último commit publicado antes de volver a publicar.
   - En una entrega de varios repositorios, si uno ya se fusionó no se puede volver a implementación. Si se fusiona mientras el trabajo está ahí, `sync` lo detiene y solo queda `cancel`.
   - Si la base remota avanza, aunque la corrección sea mínima, `sync` lleva al flujo completo con verify y QA.
   - Los commits del PR que añaden enlaces simbólicos o submódulos, o que eliminan la spec del trabajo, se rechazan hasta que otro commit lo corrija.
   - La vista previa local no se reconstruye con la corrección.
   - Un check obligatorio que quede en rojo después de fusionar impide la limpieza hasta que pase.
7. **Registro de eventos.** Las consultas de CI y PR escriben un evento cada vez, aunque nada cambie. Solo los checks no obligatorios se registran por cambio.
8. **Carril rápido.** El controlador mide rutas, líneas, zonas sensibles y señales en el código, y compara la API antes y después; no entiende el comportamiento. Límites conocidos:
   - En el backend, un cálculo que da otro resultado, un texto o un formato distinto en un campo que ya existe, o una consulta más dentro de un bucle no se detectan si nada los nombra. Lo cubren el QA contra la API real, el CI y tu revisión.
   - Solo compara Java, JavaScript, TypeScript y Python. Un backend en otro lenguaje, o un archivo que no sabe leer, va siempre por el completo.
   - Se prefiere el completo: un controlador nuevo, un cambio dentro de una transacción o una palabra delicada en el código bastan, aunque el cambio sea inocuo.
   - Un backend en la raíz de su repositorio sin carpeta de código (`src`, `app`, `lib`, `server`, `api`, `internal` o `backend`) va por el completo. También un proyecto que solo tiene API, salvo que declare `fastLane.paths`.
   - Las evidencias de la API se revisan en busca de credenciales con patrones conocidos; no sustituye que QA las oculte.
   - Un cambio de pocas líneas en un componente compartido puede afectar a muchas pantallas y seguir en el rápido. Lo cubren el QA independiente, que puede subirlo de carril, el CI y tu revisión.
   - Una palabra sensible en una ruta basta para el completo, aunque el cambio sea inocuo; también en los tests.
   - El texto del PR se escribe al crearlo. Si el trabajo vuelve a implementación con el PR abierto y pasa al completo, el PR conserva el texto anterior; `show` tiene el vigente.
   - Un proyecto que sirve la interfaz desde la raíz de un único repositorio necesita declarar `fastLane.paths`.
   - Un servicio que arranca en frío y nunca llega a escuchar tarda hasta diez minutos en darse por fallido.
   - El tiempo ahorrado está pendiente de medirse en trabajos reales.
9. **Suites al final y QA acotado.** El controlador compara archivos; no entiende el código. Límites conocidos:
   - Una regresión que solo detecta la suite completa aparece después del pase de QA y obliga a otra vuelta con QA. Un proyecto donde pase a menudo puede declarar `defer: false`.
   - `covers` lo declara QA. Si olvida un archivo que nadie más declara, se revisa todo; si otro criterio sí lo declara, el criterio puede conservarse sin deber. Lo cubren los E2E del trabajo, la suite final, el CI y tu revisión.
   - Un archivo nuevo de producto hace revisar todos los criterios, aunque sea ajeno a ellos.
   - Si el clon se detiene entre el pase de QA y la suite final, por ejemplo al reiniciar el equipo, se repite QA.
   - El tiempo ahorrado está pendiente de medirse en trabajos reales.
10. **Mapa de documentación.** Relaciona archivos con documentos; no entiende el contenido. Límites conocidos:
   - Comprueba que un documento cambió o tiene un motivo, no que lo escrito sea correcto ni que el motivo sea bueno. Lo cubre tu revisión del PR.
   - Lo que no se ve en los archivos (se resolvió un pendiente, cambió una cifra del índice) queda a juicio del agente y puede olvidarse.
   - Un mapa recién propuesto suele cubrir solo una parte del código: mientras haya archivos sin regla, el documentalista se sigue llamando para mirarlos. Se reduce añadiendo reglas o `ignore`.
   - Cambiar el mapa exige repetir `setup --validate`, que con PostgreSQL restaura el backup otra vez.
   - Una corrección en un PR publicado no vuelve a aplicar el mapa.
   - El texto del PR se escribe al crearlo: si el trabajo vuelve a implementación, conserva la lista anterior.
   - El objetivo de unos cinco minutos por documentación está pendiente de medirse en trabajos reales.
11. **Respuestas sin código.** Se comprueban con campos de la conversación que Claude Code no documenta. Si una versión nueva los cambia, o la respuesta llega por otra vía (una app remota, `claude -p`), el controlador la rechaza y pide la frase con código.
12. **Arreglo automático del PR.** Prefiere no actuar. Límites conocidos:
   - Reconoce la seguridad por las condiciones y los textos del análisis. Un aviso de seguridad descrito con otras palabras solo lo frenan las zonas sensibles y el criterio de la sesión.
   - Las comprobaciones corren las suites completas del repositorio, no solo las pruebas afectadas, y ocupan el trabajo mientras duran. Si el clon de la base está detenido, el arreglo no se entrega.
   - No añade pruebas: un análisis que pide más cobertura queda para el usuario.
   - No repite QA. Un arreglo pequeño que cambie un comportamiento sin romper pruebas depende del CI y de la revisión del PR.
   - Usa un modelo fijo y necesita Claude Code 2.1.259 o posterior; con una versión anterior avisa y no actúa.
   - Está pendiente de medirse en trabajos reales.

## Validación y evolución

- El pase del controlador, los tests unitarios y los mocks no prueban por sí solos todos los escenarios de negocio. QA debe declarar qué verificó contra el preview real y qué quedó cubierto solo mediante tests aislados.
- Medir ahorro de tiempo, memoria y tokens en trabajos comparables antes de aumentar concurrencia o introducir más agentes. Las pruebas sintéticas de portabilidad no garantizan mejoras de rendimiento para todos los proyectos.
- Al integrar specs, comprobar contratos y migraciones combinados. Dos QA individuales no demuestran la compatibilidad de sus cambios integrados.

Las specs en borrador, la autorización explícita por versión, la invalidación tras editar y el bloqueo de actualizaciones con trabajos activos **sí están implementados**. Consulta su uso en la [guía](harness-claude-spec.md).
