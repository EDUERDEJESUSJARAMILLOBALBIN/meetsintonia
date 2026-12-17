# Cambios

Las versiones siguen [SemVer](https://semver.org/lang/es/). Mientras sea 0.x, una versión menor puede cambiar el comportamiento.

## 0.2.0 — 2026-12-17

- Se instala con `pipx` o `uvx` y deja la orden `meetsintonia`; `python3 assistant.py` sigue funcionando desde la carpeta.
- El panel (HTML, CSS, JavaScript, tipografías y logos) pasa a `sintonia/panel/` para viajar dentro del paquete.
- `--version` muestra la versión.

## 0.1.0 — 2026-12-17

Primera versión etiquetada.

- Panel local que escucha la reunión o el micrófono desde Chrome, transcribe en el equipo y detecta las preguntas.
- Respuestas con Claude Code, Codex, Antigravity, Copilot u OpenCode, en solo lectura y con la fuente citada.
- Respuesta desde la carpeta, desde la web o desde ambas.
- Transcripción con Whisper small, Whisper turbo o Parakeet v3.
- Español e inglés; el idioma de las respuestas se elige aparte del de la reunión.
- Sesiones con su carpeta, su agente, su historial, su gasto de tokens y un resumen en Markdown.
- Permisos por sesión para archivos de secretos, enlaces que salen de la carpeta y carpetas amplias.
- Clave de acceso para la API local, entregada con un enlace de un solo uso.
- macOS, Linux y Windows.
