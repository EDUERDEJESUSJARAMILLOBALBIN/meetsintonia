# Seguridad

## Reportar una vulnerabilidad

No abras un issue público. Usa **Security → Report a vulnerability** en este repositorio de GitHub para enviar un reporte privado. Incluye los pasos para reproducirla y la versión de macOS, Chrome y del agente (Claude Code o Codex).

## Qué protege Meet Sintonía

- **Solo escucha en tu equipo.** El panel abre el puerto en `127.0.0.1`, no en la red.
- **Rechaza otros sitios.** Cada solicitud debe llegar con el `Host` del panel y cada acción (`POST`) con su `Origin`, así una página web abierta en el mismo navegador no puede dar órdenes al panel ni alcanzarlo por DNS rebinding.
- **No se puede incrustar ni cargar código ajeno.** Las respuestas llevan una política de contenido (`Content-Security-Policy`) que solo permite los archivos del propio panel y prohíbe mostrarlo dentro de otra página.
- **El audio no sale del equipo.** Whisper transcribe en local y cada archivo temporal de audio se borra después de transcribirlo.
- **El agente responde en solo lectura.** Claude Code recibe únicamente las herramientas `Read`, `Glob` y `Grep` sin pedir permisos; Codex corre con `sandbox_mode="read-only"`. Una conversación vinculada se consulta sobre una copia.
- **Las sesiones se guardan solo para tu usuario**, en `~/Library/Application Support/Sintonia/sessions.json`.

## Qué debes tener en cuenta

- **Lo que se dice en la reunión llega al agente.** Cualquier participante puede formular una pregunta que el agente responderá leyendo la carpeta de contexto. Elige como contexto una carpeta que no tenga secretos (claves, `.env`, datos de clientes) y no compartas la pantalla del panel si las respuestas pueden citar código privado.
- **Las preguntas detectadas se envían al proveedor del agente** (Anthropic u OpenAI) junto con lo que el agente lea de la carpeta. El audio y el resto de la transcripción no se envían.
- **Profundizar abre el agente con todas sus herramientas.** El primer mensaje contiene texto transcrito de la reunión; léelo antes de aprobar acciones del agente en esa conversación.
- **El resumen en Markdown y `sessions.json` contienen las preguntas y respuestas** en texto plano. Trátalos como notas de la reunión.
