# Contribuir a Meet Sintonía

Gracias por querer mejorarlo. El proyecto es pequeño a propósito: Python de la biblioteca estándar y HTML, CSS y JavaScript sin compilar.

## Preparar el entorno

Necesitas Python 3.9 o posterior y, para las pruebas del micrófono, Node 22. No hay nada que instalar con `pip` ni con `npm`: el panel arranca desde la carpeta.

```sh
git clone https://github.com/EDUERDEJESUSJARAMILLOBALBIN/meetsintonia.git
cd meetsintonia
python3 assistant.py --profile --open
```

## Antes de abrir un pull request

```sh
python3 -B -m unittest discover -s tests
node --test tests/microphone.test.cjs
ruff check .
```

`ruff` es lo único externo (`pip install ruff`), y solo para revisar el estilo. Si tocas `pyproject.toml` o añades un archivo al panel, comprueba también que el paquete se instala: `pip install .` en un entorno virtual y `meetsintonia --version`. El CI repite estas órdenes en macOS, Linux y Windows y busca credenciales con `gitleaks`.

## Criterios

- **Sin dependencias.** Ni paquetes de Python ni de JavaScript, ni recursos cargados desde otros sitios.
- **Los agentes solo leen.** Un cambio que amplíe lo que un agente puede leer, escribir o ejecutar debe quedar apagado por defecto, pedirse por sesión y explicarse en `SECURITY.md`.
- **El audio no sale del equipo.**
- **Cada cambio de comportamiento lleva su prueba.** Las pruebas usan agentes y transcripciones simulados: no hacen consultas reales.
- **Tres sistemas.** Si tocas rutas, procesos o la terminal, piensa en macOS, Linux y Windows.
- **Sin logos de terceros.** Los agentes se nombran con texto.
- El panel, los comentarios y los mensajes de commit están en español.

## Fallos de seguridad

No abras un issue público: sigue lo que indica [SECURITY.md](SECURITY.md).
