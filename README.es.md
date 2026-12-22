<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="meetintune/panel/brand/logo-on-dark.svg"><img src="meetintune/panel/brand/logo-on-light.svg" alt="Meet in Tune" width="480"></picture></p>

<p align="center"><em>Tu agente de IA, en sintonía con la reunión.</em></p>

<p align="center"><a href="https://eduer-jb.github.io/meetintune/es/"><strong>Sitio web</strong></a> · <a href="README.md">English</a> · Español</p>

<p align="center">
  <a href="https://github.com/eduer-jb/meetintune/actions/workflows/ci.yml"><img src="https://github.com/eduer-jb/meetintune/actions/workflows/ci.yml/badge.svg" alt="Estado del CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licencia-MIT-54EAD1" alt="Licencia MIT"></a>
  <img src="https://img.shields.io/badge/macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-103546" alt="macOS, Linux y Windows">
  <img src="https://img.shields.io/badge/dependencias-ninguna-103546" alt="Sin dependencias de terceros">
</p>

# Meet in Tune

Panel local que escucha una reunión, detecta las preguntas y las responde en segundos con el agente que ya usas: Claude Code, Codex, Antigravity, Copilot u OpenCode. La respuesta sale de la carpeta de tu proyecto, de la web o de ambas, y siempre cita su fuente.

<p align="center"><img src="docs/screenshots/panel.png" alt="El panel de Meet in Tune con una sesión, sus fuentes, el agente elegido y las respuestas" width="900"></p>

- **El audio no sale de tu equipo.** Se transcribe en local con Whisper o Parakeet; al agente solo llega el texto de la pregunta.
- **Los agentes solo leen.** Cada consulta corre en el modo de solo lectura del agente: no puede escribir ni cambiar nada. Hasta dónde puede leer cada agente, y qué puede hacer todavía cada uno, está en [SECURITY.md](SECURITY.md).
- **Español e inglés.** El idioma de la reunión se elige por sesión, o se detecta solo; el de las respuestas se elige aparte.
- **Sin instalar nada más.** Es Python de la biblioteca estándar y HTML, CSS y JavaScript sin compilar.

<p align="center"><img src="docs/screenshots/answers.png" alt="Cuatro preguntas detectadas: tres con su respuesta, la fuente citada y los botones Profundizar y Copiar respuesta, y una sin evidencia" width="700"></p>

Una reunión en inglés se puede leer en español, o al revés: la tarjeta muestra la pregunta traducida y, debajo, la original tal como se oyó.

<p align="center"><img src="docs/screenshots/reply-language.png" alt="Dos preguntas de una reunión en español, respondidas en inglés con la pregunta original debajo" width="700"></p>


## Qué sale de tu equipo

- **El audio y la conversación se quedan.** El audio se transcribe en tu equipo y se borra. Las frases que no son preguntas se descartan ahí: no se guardan ni se envían a ningún sitio.
- **Cada pregunta detectada va a tu agente**, una por consulta, con el nombre de la carpeta y de sus proyectos, el vocabulario de la sesión e instrucciones fijas. Nada más de la reunión viaja con ella; una prueba falla si eso cambia.
- **Lo que el agente lee para responder va a su proveedor**, con tu propia cuenta, igual que cuando usas ese agente a mano en esa carpeta. Meet in Tune no añade ningún otro destino ni tiene servidor propio.
- **Las búsquedas web solo salen si eliges «Carpeta y web» o «Solo web».**

**Avisa a las personas de la llamada.** Meet in Tune transcribe lo que dicen todos, aunque solo guarde las preguntas. Según dónde estén tú y ellas, la ley puede exigir su consentimiento, y tu empresa o tu cliente pueden tener reglas sobre herramientas de reuniones y sobre enviar código o preguntas a un proveedor de IA. Comprobarlo te corresponde.

Cómo protege tus datos y qué límites tiene está en [SECURITY.md](SECURITY.md).

## Abrir el panel

Ejecuta `python3 assistant.py --profile --open` en una terminal desde esta carpeta (en Windows, `python assistant.py --profile --open` en PowerShell). El panel se abre en `http://127.0.0.1:8767/`. Úsalo en cualquier navegador actual; para compartir el audio de una pestaña, en Chrome, Edge u otro navegador basado en Chromium. La terminal muestra un enlace de entrada: la primera vez entra con él (`--open` lo hace por ti) y Chrome guarda la clave de acceso de tu equipo. El enlace sirve una sola vez; al usarlo, la terminal muestra otro por si quieres entrar desde otro navegador.

### Instalarlo como orden

Si prefieres no depender de la carpeta, instálalo con [pipx](https://pipx.pypa.io/) o pruébalo con [uv](https://docs.astral.sh/uv/) y tendrás la orden `meetintune` en cualquier terminal:

```sh
pipx install git+https://github.com/eduer-jb/meetintune.git@v0.5.0
meetintune --profile --open
```

```sh
uvx --from git+https://github.com/eduer-jb/meetintune.git@v0.5.0 meetintune --profile --open
```

Desde una copia del repositorio sirve `pipx install .`. El paquete no instala nada más: Meet in Tune solo usa la biblioteca estándar de Python. Aún no está en PyPI.

### Sistemas

Funciona en macOS, Linux y Windows con Python 3.9 o posterior y sin instalar dependencias. El panel detecta el sistema y muestra las órdenes de instalación de cada agente y de cada motor de transcripción para ese sistema.

| | macOS | Linux | Windows |
| --- | --- | --- | --- |
| Carpeta de datos | `~/Library/Application Support/MeetInTune` | `~/.local/share/MeetInTune` (o `$XDG_DATA_HOME/MeetInTune`) | `%LOCALAPPDATA%\MeetInTune` |
| Elegir carpeta | Selector del sistema | `zenity` o `kdialog`; si faltan, escribe la ruta | Selector del sistema |
| **Profundizar** abre | Terminal | El emulador de terminal instalado | Una consola nueva con el agente |

En Windows el panel solo usa agentes instalados como programa `.exe`, que es lo que dejan los instaladores de las guías. Una instalación con `npm` deja un atajo `.cmd` que el panel no usa, porque pasaría el texto de la pregunta por `cmd.exe`.

macOS es el sistema donde el panel se usa a diario. En Linux y Windows corren las pruebas de cada cambio, y cada semana un flujo sigue las guías de instalación en cada sistema y transcribe una pregunta hablada; si algo falla ahí, abre un issue.

La escucha requiere `whisper.cpp` y un modelo multilingüe en la subcarpeta `models` de la carpeta de datos. En **Transcripción**, bajo los botones de escucha, eliges el motor igual que eliges el agente: **Whisper small** (`ggml-small.bin`, cerca de 0,6 s por frase) o **Whisper turbo** (`ggml-large-v3-turbo-q5_0.bin`, cerca de 1 s por frase, acierta más términos técnicos) o **Parakeet v3**, de NVIDIA (cerca de 0,7 s por frase con [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)). Los tres corren en tu equipo. Parakeet reconoce por sí solo si se habla en inglés o en español y devuelve vacío el ruido, pero no usa el **Vocabulario** de la sesión: los nombres propios mal oídos los corrige después el agente. El que no esté descargado aparece apagado con su guía, y la elección se recuerda al volver a abrir el panel. Para cambiarla, detén primero la escucha. Con `--whisper-model` el panel usa solo el modelo que indiques. [Fórmula de Homebrew](https://formulae.brew.sh/formula/whisper.cpp), [modelos de Whisper](https://github.com/ggml-org/whisper.cpp/tree/master/models)

Debajo de los botones de escucha, el panel dice con qué transcribe, qué modelo usa y si el detector de voz está activo. Si falta el programa o el modelo, lo indica ahí mismo y abre **Cómo activarlo** con los comandos; al terminar la instalación lo reconoce solo.

Con el detector de voz `ggml-silero-v5.1.2.bin` en esa misma carpeta, Whisper devuelve vacío un fragmento de ruido en vez de inventar una frase. Se descarga de `https://huggingface.co/ggml-org/whisper-vad` (SHA-256 `29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf`). Sin ese archivo, Meet in Tune transcribe igual, con más frases falsas cuando hay ruido de fondo.

### Por qué no hay Docker

Es una decisión de diseño. Meet in Tune no es un servicio: es un panel que usa lo que ya hay en tu equipo.

- **Los agentes son los tuyos.** Cada consulta lanza la CLI que tienes instalada, con tu sesión. Un contenedor obligaría a instalarlas dentro y a iniciar sesión de nuevo, o a montar tus credenciales en él.
- **Usa funciones del sistema:** el selector de carpetas, la terminal que abre **Profundizar** y el navegador.
- **La transcripción aprovecha tu hardware.** En macOS y Windows, Docker corre en una máquina virtual Linux sin esa aceleración.
- **La seguridad depende del equipo real.** El panel solo escucha en `127.0.0.1` y cada agente tiene sus permisos por consulta; en un contenedor habría que abrir el puerto y montar la carpeta de contexto, lo que protege menos y aparenta más.
- **No hay dependencias que empaquetar:** es Python de la biblioteca estándar.

Docker se usa donde aporta: `gitleaks` corre desde su imagen en el CI.

## Sesiones

Una sesión reúne un nombre, una carpeta de contexto, el agente que responde y su historial de preguntas. Puedes tener varias, por ejemplo una por reunión o por proyecto.

1. Pulsa **Nueva** y escribe el nombre. El lápiz de cada fila renombra la sesión y la papelera la elimina con sus preguntas. La flecha descarga un resumen en Markdown con las preguntas y respuestas de la sesión, de la primera a la última, con su fuente y el fragmento citado.
2. Pulsa **Elegir carpeta** o escribe la ruta de un repositorio o de la carpeta que contiene varios proyectos.
3. Elige el agente: **Claude Code**, **Codex**, **Antigravity**, **Copilot** u **OpenCode**. Si alguno no está instalado, su opción aparece apagada y debajo se abre **Cómo activarlo**, con el comando de instalación, el de inicio de sesión y la guía oficial; al terminar, **Comprobar de nuevo** lo habilita sin reiniciar el panel. Para reutilizar un historial, escribe en **Conversación vinculada** el nombre o ID de una sesión de ese agente. En **Vocabulario** escribe los nombres propios del proyecto (productos, módulos, siglas): Whisper los transcribe mejor y el agente corrige con ellos las palabras mal oídas. Guarda el contexto.

4. En **De dónde sale la respuesta** elige **Solo carpeta** (por defecto: nada se busca en internet), **Carpeta y web** (el agente responde con la carpeta y busca en la web lo que ahí no esté) o **Solo web** (sin carpeta: responde con búsquedas y cita la página). Con la web activa, la pregunta oída sale a internet a través del buscador del agente. Por ahora solo Claude Code puede buscar en la web desde el panel; con los demás agentes la opción queda apagada.
5. **Permisos de la sesión** (apagados por defecto): **Archivos de secretos** deja al agente leer `.env`, llaves y credenciales y muestra la respuesta sin tachar; **Enlaces que salen de la carpeta** deja que OpenCode siga enlaces simbólicos hacia fuera; **Carpeta amplia** permite usar tu carpeta personal completa o el disco. Si una consulta necesita uno, el panel te dice cuál activar.
6. En **Idioma de la reunión** elige **Español**, **English** o **Automático**. El idioma fija cómo transcribe Whisper y qué reglas detectan las preguntas. En **Idioma de las respuestas** eliges **Igual** (el de la reunión), **Español** o **English**: así puedes leer en español una reunión en inglés, o al revés. Cuando difieren, la tarjeta muestra la pregunta traducida y, debajo, la original tal como se oyó; vale para las preguntas nuevas, lo ya respondido no cambia. Automático reconoce el idioma de cada frase, pero falla más con frases cortas o que mezclan idiomas: si la reunión es en un solo idioma, elígelo.

Esos dos idiomas son aparte del idioma del panel, que es el de sus propios textos: el panel se abre en el idioma del navegador (español si el navegador está en español, inglés si no) e **Idioma del panel**, en el pie, lo cambia. Los mensajes de la terminal siguen el idioma del sistema.

Las sesiones se guardan en `sessions.json`, dentro de la carpeta de datos, y siguen disponibles al volver a abrir el panel. Para cambiar de sesión o de contexto, detén primero la escucha.

Cada consulta usa la CLI del agente con tu autenticación, en modo de solo lectura y desde la carpeta de la sesión. Si vinculaste una conversación, la consulta trabaja sobre una copia temporal y no modifica la original. Solo Claude Code y Codex copian una conversación; con Antigravity, Copilot y OpenCode ese campo queda desactivado. Antigravity suele tardar más por pregunta que los demás. OpenCode responde con el proveedor y el modelo que tengas configurados; sin ninguno usa un modelo gratuito de su propio servicio. Si el agente aún no está autenticado, ejecuta `claude auth login`, `codex login`, `agy login`, `copilot login` u `opencode auth login` en Terminal.

## Escuchar

**Escuchar reunión** capta el audio de la llamada y tu micrófono. **Audio de la reunión** dice de dónde sale la llamada:

- **Pestaña del navegador** (Chrome, Edge, Brave y otros navegadores basados en Chromium). El navegador pide elegir qué compartir. Para Meet, Zoom o Teams en el navegador, elige la pestaña de la llamada y deja activado «Compartir también el audio de la pestaña». Para una aplicación de escritorio, elige la pantalla completa y activa el audio del sistema si el navegador lo ofrece. Si no compartes audio, Meet in Tune avisa y no inicia la escucha.
- **Dispositivo de audio** (cualquier navegador, incluidos Firefox y Safari, y apps de escritorio). Un dispositivo de audio virtual recibe el sonido de la llamada: BlackHole en macOS, VB-CABLE en Windows o el monitor de la salida en Linux. Elígelo en **Audio de la reunión**; el panel muestra los pasos para tu sistema en **Cómo activarlo**.

Usa auriculares para que tu micrófono no repita la voz de los demás.

**Escuchar micrófono** capta solo tu voz. Sirve para probar o para hacer preguntas propias.

El audio se transcribe en tu equipo. Meet in Tune descarta lo que no es una pregunta y solo envía las preguntas al agente. Una pausa de hasta 1,7 s al empezar a hablar no corta la pregunta; si la pregunta llega en dos partes, Meet in Tune las une antes de enviarla.

## Preguntas y respuestas

Cada pregunta aparece en su propia tarjeta, de la más reciente a la más antigua, en páginas de cinco. La escucha no espera al agente: Meet in Tune sigue detectando preguntas mientras consulta, procesa hasta dos a la vez y deja las demás en cola. Al detener la escucha, las preguntas recibidas siguen procesándose. El encabezado de una tarjeta la pliega o la despliega y la papelera la elimina.

Una muletilla o una pregunta que no nombra nada que buscar («¿No es cierto?», «¿Para qué se está usando?») no gasta una consulta: queda como **Sin consultar**, con un botón **Consultar** por si quieres la respuesta. Una pregunta repetida muestra la respuesta que ya está en la sesión; si no hubo evidencia, el agente no vuelve a recibirla hasta pasados diez minutos.

**Profundizar** abre el agente de la sesión en una terminal, en la carpeta de contexto, con la pregunta y su respuesta como primer mensaje. Desde ahí la conversación sigue a mano y con todas las herramientas del agente. Si la sesión tiene una conversación vinculada, se abre una copia de ella y la original no cambia. El botón también aparece en las preguntas sin respuesta.

Cada tarjeta muestra los tokens que gastó su consulta y cada sesión muestra su total, que no baja al eliminar una pregunta. El total suma la entrada nueva, la entrada leída de caché y la salida; al pasar el cursor aparece el desglose. Una consulta que agota el tiempo no informa tokens.

El agente relee su contexto completo en cada paso de cada consulta, así que el gasto crece con el tamaño del contexto y con la cantidad de búsquedas. Vincula una conversación solo si trata el tema de la reunión: una conversación larga se relee entera en cada paso. Apunta la sesión a la carpeta del proyecto concreto y llena **Vocabulario** para que el agente encuentre la respuesta en menos búsquedas. Una pregunta repetida reutiliza la respuesta que ya está en el historial; para consultarla de nuevo, elimina antes esa tarjeta.

## Meeting Transcriber

Solo en macOS. Como alternativa a compartir el audio desde el navegador, Meet in Tune puede leer la transcripción en vivo de Meeting Transcriber. Inicia el panel con `--auto-capture`, o con `--transcript /ruta/al/archivo_live.jsonl` si la grabación ya está en marcha, y usa **Usar Meeting Transcriber**. [Exportación de transcripción](https://github.com/pasrom/meeting-transcriber/blob/main/docs/live-transcript.md), [API local](https://github.com/pasrom/meeting-transcriber/blob/main/docs/automation-api.md)

## Código y pruebas

`assistant.py` inicia la aplicación desde la carpeta y `pyproject.toml` declara la orden `meetintune`; las dos llaman a `meetintune/cli.py`. `meetintune/` reúne los motores de transcripción (`transcriber.py`, `whisper.py`, `parakeet.py`), el estado de escucha (`meeting.py`), las sesiones guardadas (`sessions.py`), el resumen en Markdown (`export.py`), el detector de preguntas, Whisper, los adaptadores de cada agente (`claude.py`, `codex.py`, `antigravity.py`, `copilot.py`, `opencode.py`), y la API local. El panel está en `meetintune/panel/`: `microphone.js` capta el audio y lo agrupa en frases, `history.js` muestra las tarjetas y `panel.js` coordina el panel. El servidor elimina cada archivo temporal de audio después de transcribirlo.

El inglés es el idioma de origen de todos los textos. Las traducciones al español están en `meetintune/locales/es.json` (mensajes del servidor y de la terminal) y `meetintune/panel/locales/es.json` (textos del panel); `meetintune/i18n.py` y `meetintune/panel/i18n.js` las aplican. `tests/test_i18n.py` falla si un texto no tiene traducción o si una traducción no se usa.

Si deja de detectar preguntas, inicia el panel con `--log-phrases`: la terminal muestra cada frase transcrita, su duración y si se detectó una pregunta.

Ejecuta `python3 -B -m unittest discover -s tests` y `node --test tests/microphone.test.cjs` desde esta carpeta. Las pruebas usan transcripciones y respuestas controladas.

Cada push y cada pull request pasan por el flujo de [`.github/workflows/ci.yml`](.github/workflows/ci.yml): las pruebas en Linux, macOS y Windows, `ruff` para Python, la sintaxis del JavaScript y `gitleaks` sobre todo el historial.

Para proponer un cambio, mira [CONTRIBUTING.md](CONTRIBUTING.md). Los cambios de cada versión están en [CHANGELOG.md](CHANGELOG.md).

## Marca y tipografía

Los logos están en `meetintune/panel/brand/` con su guía de uso y colores (`GUIDE.txt`). El panel usa Red Hat Display, Red Hat Text y Red Hat Mono, servidas desde `meetintune/panel/fonts/` bajo la licencia SIL Open Font License 1.1 (`OFL.txt`); no se carga ninguna fuente ni recurso de terceros.

## Marcas de terceros

Claude Code, Codex, Antigravity, Copilot, OpenCode, Whisper, Parakeet, Chrome, Edge, Brave, Firefox, Safari, BlackHole, VB-CABLE y los demás nombres mencionados son marcas de sus respectivos dueños. Meet in Tune los nombra solo para indicar con qué herramientas funciona: no está afiliado a esas empresas ni patrocinado o avalado por ellas, y no incluye ni distribuye sus logos ni su software.
