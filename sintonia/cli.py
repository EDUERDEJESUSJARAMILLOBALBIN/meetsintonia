import argparse
import os
import subprocess
import sys
from pathlib import Path

from . import __version__
from .antigravity import Antigravity
from .claude import Claude
from .codex import Codex
from .context import AGENTS, Context
from .copilot import Copilot
from .meeting import Meeting
from .opencode import OpenCode
from .sessions import Session, SessionStore
from .system import access_key, find_program, open_url
from .server import Entry, serve
from .transcriber import Transcriber


def in_utf8():
    """En Windows, Python lee archivos y programas con la página de códigos regional salvo en modo UTF-8.

    Las sesiones, los modelos y los agentes hablan UTF-8: sin ese modo, «¿Qué?» llegaría roto. El modo solo se
    activa al arrancar, así que el panel se relanza una vez con él.
    """
    if sys.platform != 'win32' or sys.flags.utf8_mode:
        return
    # Se relanza como módulo: sirve igual si se arrancó con `assistant.py` o con la orden instalada `meetsintonia`.
    package = str(Path(__file__).resolve().parent.parent)
    path = os.pathsep.join(filter(None, (package, os.environ.get('PYTHONPATH'))))
    try:
        sys.exit(subprocess.run([sys.executable, '-X', 'utf8', '-m', 'sintonia', *sys.argv[1:]],
                                env={**os.environ, 'PYTHONPATH': path}).returncode)
    except KeyboardInterrupt:
        sys.exit(0)


def main():
    in_utf8()
    parser = argparse.ArgumentParser(prog='meetsintonia', description='Panel local Meet Sintonía')
    parser.add_argument('--version', action='version', version=f'Meet Sintonía {__version__}')
    parser.add_argument('--workspace', type=Path, help='Carpeta de contexto')
    parser.add_argument('--agent', choices=AGENTS, help='Agente que responde')
    parser.add_argument('--session', help='Nombre o ID de una sesión del agente')
    parser.add_argument('--project', help='Nombre visible de la sesión')
    parser.add_argument('--model', help='Modelo de Claude Code')
    parser.add_argument('--codex-model', help='Modelo de Codex')
    parser.add_argument('--antigravity-model', help='Modelo de Antigravity')
    parser.add_argument('--copilot-model', help='Modelo de Copilot')
    parser.add_argument('--opencode-model', help='Modelo de OpenCode, como proveedor/modelo')
    parser.add_argument('--whisper-model', type=Path,
                        help='Modelo de Whisper propio; sin esta opción el panel ofrece los suyos')
    parser.add_argument('--transcript', type=Path, help='Archivo _live.jsonl de una llamada ya iniciada')
    parser.add_argument('--auto-capture', action='store_true', help='Usar la API local de Meeting Transcriber')
    parser.add_argument('--port', type=int, default=8767)
    parser.add_argument('--open', action='store_true', help='Abre el navegador predeterminado')
    parser.add_argument('--profile', action='store_true', help='Carga y guarda las sesiones')
    parser.add_argument('--setup', action='store_true', help='Abre el panel en una sesión nueva')
    parser.add_argument('--log-phrases', action='store_true',
                        help='Escribe en la terminal cada frase transcrita y si se detectó una pregunta')
    options = parser.parse_args()

    store = SessionStore() if options.profile or options.setup else None
    initial_message = ''
    sessions, active = [], None
    try:
        if store:
            sessions, active = store.read()
        if options.workspace:
            context = Context.from_values(options.workspace, options.session, agent=options.agent)
            # Misma carpeta, conversación y agente: el vocabulario, el idioma o los permisos guardados no la hacen otra.
            same = lambda saved: saved and (saved.workspace, saved.session, saved.agent) == (context.workspace, context.session, context.agent)
            session = next((item for item in sessions if same(item.context)), None)
            if not session:
                session = Session.new(options.project or context.name, context)
                sessions.append(session)
            active = session.id
        elif options.session:
            parser.error('Indica --workspace al usar --session.')
        elif options.setup:
            sessions.append(Session.new('Sesión nueva'))
            active = sessions[-1].id
    except (ValueError, OSError) as error:
        initial_message = str(error)

    def detect():
        agents = {}
        for key, program, adapter, model in (('claude', 'claude', Claude, options.model),
                                             ('codex', 'codex', Codex, options.codex_model),
                                             ('antigravity', 'agy', Antigravity, options.antigravity_model),
                                             ('copilot', 'copilot', Copilot, options.copilot_model),
                                             ('opencode', 'opencode', OpenCode, options.opencode_model)):
            executable = find_program(program)
            if executable:
                agents[key] = adapter(executable, model)
        return agents

    try:
        entry = Entry(access_key())
    except OSError as error:
        parser.exit(1, f'No se pudo guardar la clave de acceso en la carpeta de datos de Sintonia. {error}\n')
    transcript = options.transcript.expanduser().resolve() if options.transcript else None
    meeting = Meeting(detect(), sessions, active, store.save if store else None, transcript, options.auto_capture,
                      detect)
    meeting.message = initial_message
    try:
        custom = options.whisper_model.expanduser() if options.whisper_model else None
        with serve(meeting, options.port, Transcriber.local(custom), options.log_phrases, entry.key, entry) as server:
            def link():
                # El código va tras `#`: el navegador no lo envía en la dirección, y sirve una sola vez.
                return f'http://127.0.0.1:{server.server_port}/#entrada={entry.code}'

            entry.announce = lambda: print(f'Enlace para otro navegador: {link()}', flush=True)
            print(f'Meet Sintonía disponible en {link()}\nEl enlace da a tu navegador la clave de acceso de este equipo y '
                  'sirve una sola vez. Pulsa Ctrl+C para cerrar.', flush=True)
            if options.open:
                open_url(link())
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as error:
        parser.exit(1, f'No se pudo abrir el panel en 127.0.0.1:{options.port}. {error}\n')
    finally:
        meeting.close()

