# Seguridad

## Reportar una vulnerabilidad

No abras un issue público. Usa **Security → Report a vulnerability** en este repositorio de GitHub para enviar un reporte privado. Incluye los pasos para reproducirla y el sistema operativo y su versión, la de Chrome y del agente que uses.

## Qué protege Meet Sintonía

- **Solo escucha en tu equipo.** El panel abre el puerto en `127.0.0.1`, no en la red.
- **Rechaza otros sitios.** Cada solicitud debe llegar con el `Host` del panel y cada acción (`POST`) con su `Origin`, así una página web abierta en el mismo navegador no puede dar órdenes al panel ni alcanzarlo por DNS rebinding.
- **No se puede incrustar ni cargar código ajeno.** Las respuestas llevan una política de contenido (`Content-Security-Policy`) que solo permite los archivos del propio panel y prohíbe mostrarlo dentro de otra página.
- **Los secretos no se muestran, salvo que lo permitas.** Por defecto hay tres barreras: (1) las instrucciones prohíben al agente escribir el valor de una clave, token o contraseña; (2) Claude Code tiene negado abrir y buscar dentro de archivos de secretos de la carpeta (`.env`, `.env.*`, `*.pem`, `*.key`, `credentials*`, `secrets*`, llaves SSH, `.aws/`, `.netrc`, `.npmrc`, `.pypirc`, almacenes de claves); (3) antes de mostrar o guardar una respuesta, el panel tacha como `[oculto]` lo que tenga formato de credencial. La barrera 2 hoy solo existe en Claude Code; en los demás agentes dependen de la 1 y la 3, que son heurísticas.
- **Codex solo lee la carpeta de contexto.** Su modo de solo lectura impide escribir pero deja leer todo el disco, así que cada consulta usa un perfil de permisos propio: niega tu carpeta personal, las carpetas temporales, otros discos y lo compartido entre cuentas, salvo la de contexto, y sin el permiso de la sesión, los archivos de secretos. El resto del sistema (`/etc`, programas) sigue legible: Codex lo necesita para buscar. La consulta ignora tu `~/.codex/config.toml` (un `sandbox_mode` ahí anularía el perfil, y sus servidores MCP piden aprobaciones que nadie puede dar); el modelo se elige con `--codex-model`.
- **Los enlaces simbólicos no sacan al agente de la carpeta.** Claude Code, Copilot y Antigravity no los siguen hacia fuera. OpenCode sí lo haría, así que antes de cada consulta el panel revisa la carpeta y, si hay un enlace que apunta fuera, no consulta y avisa.
- **Tu carpeta personal completa, el disco y las carpetas de ajustes y llaves** (`~/.ssh`, `~/Library`, `/etc`…) **no se aceptan como contexto** sin permiso expreso.
- **Los permisos se conceden por sesión, no se imponen.** Las tres restricciones anteriores se pueden levantar en «Permisos de la sesión» (Archivos de secretos, Enlaces que salen de la carpeta, Carpeta amplia). Están apagados por defecto, se guardan con la sesión y, cuando una consulta choca con uno, el panel dice cuál activar. Actívalos solo si sabes quién ve tu pantalla y qué hay en la carpeta.
- **Otras páginas no pueden leer ni descargar datos del panel.** Además de `Host` y `Origin`, las lecturas de `/api/` se rechazan cuando el navegador declara que vienen de otro sitio (`Sec-Fetch-Site`). El panel envía también `Permissions-Policy` (solo micrófono y captura de pestaña), `Cross-Origin-Opener-Policy` y `object-src 'none'`, también en sus páginas de error.
- **Otros programas del equipo tampoco.** Cada llamada a `/api/` lleva una clave de acceso que el panel crea la primera vez y guarda solo para tu usuario (`access-key`, en la carpeta de datos). El enlace que muestra el panel al arrancar no lleva la clave, sino un código de un solo uso que el navegador cambia por ella; así, en el historial solo queda un código gastado. El navegador conserva la clave: después basta la dirección sola. El resumen de una sesión se descarga con la clave en una cabecera, no en la dirección. Sin ella, un programa de otra cuenta del equipo no puede leer las sesiones ni dar órdenes al panel. Si la clave se filtra, borra ese archivo y reinicia el panel.
- **Sin dependencias de terceros.** El servidor usa solo la biblioteca estándar de Python y el panel no carga nada de internet: fuentes y logos se sirven desde el propio proyecto.
- **La web es opcional y está apagada por defecto.** Solo cuando la sesión elige «Carpeta y web» o «Solo web», Claude Code recibe además su buscador (`WebSearch`). Nunca recibe `WebFetch`: no puede abrir una dirección armada con contenido de la carpeta, que es la vía habitual para sacar datos con una página maliciosa. Las instrucciones le prohíben copiar contenido de los archivos en las búsquedas, pero eso es una instrucción y no una barrera técnica: para un proyecto confidencial usa «Solo carpeta». En «Solo web» el agente no tiene herramientas de archivos y trabaja en una carpeta vacía.
- **El audio no sale del equipo.** Whisper y Parakeet transcriben en local y cada archivo temporal de audio se borra después de transcribirlo.
- **El agente responde en solo lectura.** Claude Code recibe únicamente las herramientas `Read`, `Glob` y `Grep` sin pedir permisos; Codex corre con un perfil de solo lectura que niega tu carpeta personal, las temporales y otros discos salvo la carpeta de contexto; Antigravity recibe en cada consulta reglas que niegan escribir, ejecutar comandos, usar MCP y abrir la web, y corre fuera de su modo automático para no leer fuera de la carpeta de contexto; Copilot recibe reglas que niegan la terminal, la escritura, la memoria y la web; OpenCode usa una copia temporal de su configuración con reglas y políticas que niegan editar, ejecutar, abrir la web y leer fuera de la carpeta, y no carga el `opencode.json` ni los complementos de `.opencode/` que traiga la carpeta de contexto: OpenCode los ejecutaría al arrancar. Ninguna de estas reglas cambia la configuración del agente en tu equipo. Una conversación vinculada se consulta sobre una copia.
- **Las sesiones se guardan solo para tu usuario**, en `sessions.json` dentro de la carpeta de datos (`~/Library/Application Support/Sintonia` en macOS, `~/.local/share/Sintonia` en Linux, `%LOCALAPPDATA%\Sintonia` en Windows). En macOS y Linux la carpeta queda con permisos `700`; en Windows la protegen los permisos del perfil de usuario.
- **En Windows solo se ejecutan programas `.exe`.** Un atajo `.cmd` o `.bat` pasa por `cmd.exe`, que volvería a interpretar el texto de la pregunta; por eso el panel no usa agentes instalados con `npm` en Windows.
- **Las uniones de directorio de Windows cuentan como enlaces** que salen de la carpeta, con Python 3.12 o posterior; con versiones anteriores no se detectan.

## Qué debes tener en cuenta

- **Lo que se dice en la reunión llega al agente.** Cualquier participante puede formular una pregunta que el agente responderá leyendo la carpeta de contexto. Elige como contexto una carpeta que no tenga secretos (claves, `.env`, datos de clientes) y no compartas la pantalla del panel si las respuestas pueden citar código privado.
- **Las preguntas detectadas se envían al proveedor del agente** (Anthropic, OpenAI, Google, GitHub o el proveedor que tengas configurado en OpenCode) junto con lo que el agente lea de la carpeta. El audio y el resto de la transcripción no se envían.
- **Profundizar abre el agente con sus herramientas y con tu configuración**, como si lo abrieras tú en esa carpeta: carga también la configuración y los complementos del proyecto. El primer mensaje contiene texto transcrito de la reunión, así que Claude Code se abre pidiendo aprobación para cada acción y Codex en solo lectura y con aprobación, aunque tu configuración diga otra cosa; dentro de la conversación puedes cambiarlo. Antigravity, Copilot y OpenCode se abren con el modo que tengas configurado: léelo antes de aprobar nada, y no uses Profundizar con ellos en modo automático si no confías en la reunión.
- **El resumen en Markdown y `sessions.json` contienen las preguntas y respuestas** en texto plano. Trátalos como notas de la reunión.

## Verifica lo que descargas

Las guías del panel descargan modelos y un programa desde Hugging Face y GitHub. Comprueba su huella con `shasum -a 256 <archivo>` antes de usarlos. Estas son las de los archivos con los que se probó esta versión:

| Archivo | SHA-256 |
|---|---|
| `ggml-small.bin` | `1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b` |
| `ggml-large-v3-turbo-q5_0.bin` | `394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2` |
| `ggml-silero-v5.1.2.bin` | `29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf` |
| Parakeet v3 `encoder.int8.onnx` | `269c3819b33395c9a85b68afa6378d76cb52ccb2f38cb9e657285c23e0a1ebe8` |
| Parakeet v3 `decoder.int8.onnx` | `0222a86147299d4dee90edf95b6d13827edb42ad8b7c9cf0b2582f030937c0b5` |
| Parakeet v3 `joiner.int8.onnx` | `cbd02f3696e9944970111fb439d9c3fd365a80374565f13f2b9c7007d253fc98` |
| sherpa-onnx 2.0.4 `bin/sherpa-onnx-offline` (macOS arm64) | `2a7b3d23f79fb27260150afdaac03b8ed0675c3e49943fdcc9ab9e82efc2dc2e` |

Instala los agentes solo desde sus fuentes oficiales (las que enlaza cada guía) y mantenlos actualizados: el modo de solo lectura depende de opciones de cada CLI, que pueden cambiar entre versiones.

## Límites conocidos

- Las protecciones se probaron con agentes reales en macOS. En Linux y Windows corren las pruebas automáticas, pero el perfil de permisos de Codex, la configuración aislada de OpenCode y las reglas de cada agente no se han probado con los agentes reales de esos sistemas.
- Las reglas de solo lectura y de secretos se probaron con Claude Code 2.1, Codex CLI 0.177, Copilot CLI 1.0, OpenCode 2.5 y Antigravity CLI 1.5. Otra versión puede comportarse distinto.
- Codex a veces responde «sin evidencia» sin buscar: en las pruebas contestó bien 3 de 4 preguntas con respuesta en la carpeta.
- Antigravity fue el menos constante: en una misma pregunta con respuesta en la carpeta contestó 3 de 7 veces y tardó entre 22 y 63 s. Su cuota gratuita se agota pronto; cuando pasa, la tarjeta lo dice.
- El tachado de secretos reconoce formatos comunes; una contraseña sin dígitos dicha en una frase, un valor tras un nombre genérico como `key` o un formato propio pueden pasar. En Antigravity, Copilot y OpenCode es la única barrera técnica: Claude Code y Codex además tienen negados los archivos de secretos.
- El panel no cifra `sessions.json`: lo protege el permiso de archivo de tu usuario y el cifrado de disco del sistema (FileVault, LUKS o BitLocker).
- La clave de acceso frena a otras cuentas del equipo, no a un programa que corra con tu usuario: ese puede leer el archivo de la clave igual que `sessions.json`.
- El enlace de entrada aparece en la terminal y vale hasta que alguien lo usa: no compartas esa ventana en pantalla. En Linux, `--open` pasa el enlace al navegador como argumento, que otras cuentas del equipo pueden ver durante un instante.
- Codex no lee tu carpeta personal, las carpetas temporales, otros discos ni lo compartido entre cuentas, salvo la carpeta de contexto. Sí puede leer el resto del sistema (`/etc`, programas instalados): lo necesita para buscar.
- Con `--auto-capture`, el panel solo envía la clave de Meeting Transcriber si quien escucha en su puerto es un programa de tu usuario.
- Un enlace duro (no simbólico) a un archivo de fuera no se detecta como enlace que sale de la carpeta. Un repositorio clonado no puede traerlos: solo los crea alguien con acceso a tu equipo y al archivo.
- Antigravity, Copilot y OpenCode reciben la pregunta como argumento del programa: mientras dura la consulta, otra cuenta del equipo puede verla en la lista de procesos.
