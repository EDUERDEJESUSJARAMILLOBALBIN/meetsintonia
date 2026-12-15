import argparse
import shutil
import subprocess
from pathlib import Path

from sintonia.claude import Claude
from sintonia.codex import Codex
from sintonia.context import AGENTS, Context
from sintonia.meeting import Meeting
from sintonia.sessions import Session, SessionStore
from sintonia.server import serve
from sintonia.whisper import MODEL, Whisper


def find_cli(name):
    local = Path.home() / '.local/bin' / name
    return shutil.which(name) or (str(local) if local.is_file() else None)


def main():
    parser = argparse.ArgumentParser(description='Panel local Meet Sintonía')
    parser.add_argument('--workspace', type=Path, help='Carpeta de contexto')
    parser.add_argument('--agent', choices=AGENTS, help='Agente que responde: Claude Code o Codex')
    parser.add_argument('--session', help='Nombre o ID de una sesión del agente')
    parser.add_argument('--project', help='Nombre visible de la sesión')
    parser.add_argument('--model', help='Modelo de Claude Code')
    parser.add_argument('--codex-model', help='Modelo de Codex')
    parser.add_argument('--whisper-model', type=Path, default=MODEL, help='Modelo multilingüe local de Whisper')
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
            session = next((item for item in sessions if item.context == context), None)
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

    agents = {}
    for key, adapter, model in (('claude', Claude, options.model), ('codex', Codex, options.codex_model)):
        executable = find_cli(key)
        if executable:
            agents[key] = adapter(executable, model)
    transcript = options.transcript.expanduser().resolve() if options.transcript else None
    meeting = Meeting(agents, sessions, active, store.save if store else None, transcript, options.auto_capture)
    meeting.message = initial_message
    try:
        with serve(meeting, options.port, Whisper(options.whisper_model.expanduser()), options.log_phrases) as server:
            url = f'http://127.0.0.1:{server.server_port}'
            print(f'Meet Sintonía disponible en {url}. Pulsa Ctrl+C para cerrar.', flush=True)
            if options.open:
                subprocess.run(['/usr/bin/open', url], check=False, timeout=5)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as error:
        parser.exit(1, f'No se pudo abrir el panel en 127.0.0.1:{options.port}. {error}\n')
    finally:
        meeting.close()


if __name__ == '__main__':
    main()
