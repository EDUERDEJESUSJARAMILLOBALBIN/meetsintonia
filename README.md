# Meet Sintonía

Panel local que escucha una reunión, detecta las preguntas sobre tus proyectos y las responde con Claude Code o Codex usando una carpeta de contexto.

## Abrir el panel

Ejecuta `python3 assistant.py --profile --open` en Terminal desde esta carpeta. El panel se abre en `http://127.0.0.1:8767/`. Úsalo en Chrome.

La escucha requiere `whisper.cpp` y un modelo multilingüe en `~/Library/Application Support/Sintonia/models/`. Meet Sintonía usa `ggml-small.bin` si existe y, si no, `ggml-base.bin`. `small` reconoce mejor los términos técnicos en español y tarda cerca de 1 s por frase. Puedes indicar otra ubicación con `--whisper-model`. [Fórmula de Homebrew](https://formulae.brew.sh/formula/whisper.cpp), [modelos de Whisper](https://github.com/ggml-org/whisper.cpp/tree/master/models)

Con el detector de voz `ggml-silero-v5.1.2.bin` en esa misma carpeta, Whisper devuelve vacío un fragmento de ruido en vez de inventar una frase. Se descarga de `https://huggingface.co/ggml-org/whisper-vad` (SHA-256 `29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf`). Sin ese archivo, Meet Sintonía transcribe igual, con más frases falsas cuando hay ruido de fondo.

## Sesiones

Una sesión reúne un nombre, una carpeta de contexto, el agente que responde y su historial de preguntas. Puedes tener varias, por ejemplo una por reunión o por proyecto.

1. Pulsa **Nueva** y escribe el nombre. El lápiz de cada fila renombra la sesión y la papelera la elimina con sus preguntas. La flecha descarga un resumen en Markdown con las preguntas y respuestas de la sesión, de la primera a la última, con su fuente y el fragmento citado.
2. Pulsa **Elegir carpeta** o escribe la ruta de un repositorio o de la carpeta que contiene varios proyectos.
3. Elige **Claude Code** o **Codex**. Para reutilizar un historial, escribe en **Conversación vinculada** el nombre o ID de una sesión de ese agente. En **Vocabulario** escribe los nombres propios del proyecto (productos, módulos, siglas): Whisper los transcribe mejor y el agente corrige con ellos las palabras mal oídas. Guarda el contexto.

Las sesiones se guardan en `~/Library/Application Support/Sintonia/sessions.json` y siguen disponibles al volver a abrir el panel. Para cambiar de sesión o de contexto, detén primero la escucha.

Cada consulta usa la CLI del agente con tu autenticación, en modo de solo lectura y desde la carpeta de la sesión. Si vinculaste una conversación, la consulta trabaja sobre una copia temporal y no modifica la original. Si el agente aún no está autenticado, ejecuta `claude auth login` o `codex login` en Terminal.

## Escuchar

**Escuchar reunión** capta el audio de la llamada y tu micrófono. Chrome pide elegir qué compartir. Para Meet, Zoom o Teams en el navegador, elige la pestaña de la llamada y deja activado «Compartir también el audio de la pestaña». Para una aplicación de escritorio, elige la pantalla completa y activa el audio del sistema si Chrome lo ofrece. Si no compartes audio, Meet Sintonía avisa y no inicia la escucha. Usa auriculares para que tu micrófono no repita la voz de los demás.

**Escuchar micrófono** capta solo tu voz. Sirve para probar o para hacer preguntas propias.

Whisper transcribe el audio en el Mac. Meet Sintonía descarta lo que no es una pregunta y solo envía las preguntas al agente. Una pausa de hasta 1,7 s al empezar a hablar no corta la pregunta; si la pregunta llega en dos partes, Meet Sintonía las une antes de enviarla.

## Preguntas y respuestas

Cada pregunta aparece en su propia tarjeta, de la más reciente a la más antigua, en páginas de cinco. La escucha no espera al agente: Meet Sintonía sigue detectando preguntas mientras consulta, procesa hasta dos a la vez y deja las demás en cola. Al detener la escucha, las preguntas recibidas siguen procesándose. El encabezado de una tarjeta la pliega o la despliega y la papelera la elimina.

**Profundizar** abre el agente de la sesión en Terminal, en la carpeta de contexto, con la pregunta y su respuesta como primer mensaje. Desde ahí la conversación sigue a mano y con todas las herramientas del agente. Si la sesión tiene una conversación vinculada, se abre una copia de ella y la original no cambia. El botón también aparece en las preguntas sin respuesta.

Cada tarjeta muestra los tokens que gastó su consulta y cada sesión muestra su total, que no baja al eliminar una pregunta. El total suma la entrada nueva, la entrada leída de caché y la salida; al pasar el cursor aparece el desglose. Una consulta que agota el tiempo no informa tokens.

El agente relee su contexto completo en cada paso de cada consulta, así que el gasto crece con el tamaño del contexto y con la cantidad de búsquedas. Vincula una conversación solo si trata el tema de la reunión: una conversación larga se relee entera en cada paso. Apunta la sesión a la carpeta del proyecto concreto y llena **Vocabulario** para que el agente encuentre la respuesta en menos búsquedas. Una pregunta repetida reutiliza la respuesta que ya está en el historial; para consultarla de nuevo, elimina antes esa tarjeta.

## Meeting Transcriber

Como alternativa a compartir el audio en Chrome, Meet Sintonía puede leer la transcripción en vivo de Meeting Transcriber. Inicia el panel con `--auto-capture`, o con `--transcript /ruta/al/archivo_live.jsonl` si la grabación ya está en marcha, y usa **Usar Meeting Transcriber**. [Exportación de transcripción](https://github.com/pasrom/meeting-transcriber/blob/main/docs/live-transcript.md), [API local](https://github.com/pasrom/meeting-transcriber/blob/main/docs/automation-api.md)

## Código y pruebas

`assistant.py` inicia la aplicación. `sintonia/` reúne el estado de escucha (`meeting.py`), las sesiones guardadas (`sessions.py`), el resumen en Markdown (`export.py`), el detector de preguntas, Whisper, los adaptadores de Claude Code y Codex, y la API local. En el navegador, `microphone.js` capta el audio y lo agrupa en frases, `history.js` muestra las tarjetas y `panel.js` coordina el panel. El servidor elimina cada archivo temporal de audio después de transcribirlo.

Si deja de detectar preguntas, inicia el panel con `--log-phrases`: la terminal muestra cada frase transcrita, su duración y si se detectó una pregunta.

Ejecuta `python3 -B -m unittest discover -s tests` y `node --test tests/microphone.test.cjs` desde esta carpeta. Las pruebas usan transcripciones y respuestas controladas.
