# Cómo correr Meet Sintonía

Meet Sintonía es un panel local que escucha una reunión, detecta las preguntas y las responde con Claude Code, Codex, Antigravity, Copilot u OpenCode usando una carpeta de tu equipo como contexto. Todo corre en tu equipo: el audio se transcribe con Whisper local y solo las preguntas detectadas se envían al agente.

## Requisitos

- macOS, Linux o Windows, con Google Chrome.
- Python 3.9 o superior. En macOS viene con las herramientas de línea de comandos de Xcode (`xcode-select --install`). El proyecto no usa paquetes de pip.
- Al menos un agente instalado y con sesión iniciada: Claude Code, Codex, Antigravity CLI, GitHub Copilot CLI u OpenCode. Se probó con Claude Code 2.1.347, Codex 0.177.4, Antigravity CLI 1.5.31, Copilot CLI 1.0.126 y OpenCode 2.5.1; una versión más antigua puede no aceptar las opciones que usa el panel.

## Instalación

Estos pasos son los de macOS. En Linux y Windows, abre el panel y sigue **Cómo activarlo**, bajo **Transcripción**: muestra las mismas órdenes adaptadas a tu sistema, listas para copiar.

1. Instala Whisper con [Homebrew](https://brew.sh):

   ```sh
   brew install whisper-cpp
   ```

2. Descarga el modelo de transcripción (487 MB) y el detector de voz (menos de 1 MB):

   ```sh
   mkdir -p ~/Library/Application\ Support/Sintonia/models
   cd ~/Library/Application\ Support/Sintonia/models
   curl -L -O https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin
   curl -L -O https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin
   ```

3. Comprueba que el agente responde en la terminal. Si no tiene sesión iniciada, ejecuta `claude auth login`, `codex login`, `agy login`, `copilot login` u `opencode auth login`.

## Abrir el panel

Desde la carpeta `meetsintonia`:

```sh
cd meetsintonia
python3 assistant.py --profile --open
```

En Windows, desde PowerShell, la orden es `python assistant.py --profile --open`.

Si lo instalaste con `pipx` o `uvx` (mira el README), la orden es `meetsintonia --profile --open` desde cualquier carpeta.

El panel queda en `http://127.0.0.1:8767/`. La primera vez ábrelo con el enlace completo que muestra Terminal: da a Chrome la clave de acceso de tu equipo. Cada enlace sirve una sola vez; si se abrió en otro navegador, copia en Chrome el enlace nuevo que Terminal muestra debajo. Para cerrarlo, pulsa Ctrl+C en Terminal.

En macOS también puedes hacer doble clic en `Abrir Meet Sintonía.command`. Si macOS lo bloquea por venir de un archivo descargado, usa el comando de Terminal.

## Primer uso

1. En **Sesiones**, pulsa **Nueva** y ponle nombre, por ejemplo el de la reunión o el proyecto.
2. Pulsa **Elegir carpeta** y selecciona el repositorio sobre el que te van a preguntar. Una carpeta de un solo repositorio da respuestas más rápidas y precisas que una carpeta con muchos proyectos.
3. Elige el agente que responde entre los que tengas instalados. En **Vocabulario** escribe los nombres propios del proyecto (productos, módulos, siglas), separados por comas. Elige el **Idioma de la reunión** (español, inglés o automático). Guarda el contexto.
4. Pulsa **Escuchar micrófono**, acepta el permiso de Chrome y haz una pregunta en voz alta para probar. La pregunta aparece como tarjeta y la respuesta llega cuando el agente termina.
5. En una llamada, pulsa **Escuchar reunión**, elige la pestaña de Meet, Zoom o Teams y deja activado «Compartir también el audio de la pestaña». Usa auriculares para que tu micrófono no repita la voz de los demás.

Cada tarjeta se puede plegar, copiar, eliminar o continuar en Terminal con **Profundizar**. La flecha de cada sesión descarga un resumen en Markdown con sus preguntas y respuestas.

## Gasto de tokens

Escuchar y transcribir no gasta tokens. Cada pregunta detectada sí es una consulta completa al agente, de decenas de miles de tokens, aunque sea una pregunta de conversación que no tiene que ver con el proyecto. El total de cada sesión aparece en la lista de sesiones. Detén la escucha cuando la reunión no trate del proyecto.

## Si algo falla

- **«Whisper local todavía no está disponible»:** falta `whisper-cpp` o el archivo `ggml-small.bin` no está en la subcarpeta `models` de la carpeta de datos (en macOS, `~/Library/Application Support/Sintonia/models/`). El panel lo indica bajo **Transcripción**, con los pasos para tu sistema.
- **El panel pide el enlace de entrada:** ese navegador aún no tiene la clave. Copia en Chrome el enlace más reciente que muestra Terminal; si ya se usó, reinicia el panel para obtener otro.
- **El puerto 8767 está ocupado:** abre el panel con otro puerto, por ejemplo `python3 assistant.py --profile --open --port 8770`.
- **«Error de consulta» en todas las tarjetas:** el agente no tiene sesión iniciada o su versión es antigua. Pruébalo en Terminal dentro de la carpeta de contexto.
- **No detecta las preguntas:** abre el panel con `--log-phrases` y mira en Terminal qué frases está transcribiendo.

`README.md` explica el resto de opciones: la carpeta de datos en cada sistema, la conversación vinculada, Meeting Transcriber y las pruebas.
