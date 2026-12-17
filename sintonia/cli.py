import argparse
import os
import subprocess
import sys
from pathlib import Path

from . import __version__, i18n
from .antigravity import Antigravity
from .claude import Claude
from .codex import Codex
from .context import AGENTS, Context
from .copilot import Copilot
from .i18n import t
from .meeting import Meeting
from .opencode import OpenCode
from .sessions import Session, SessionStore
from .system import access_key, find_program, open_url
from .server import Entry, serve
from .transcriber import Transcriber


def in_utf8():
    """On Windows, Python reads files and programs with the regional code page unless it runs in UTF-8 mode.

    Sessions, models and agents speak UTF-8: without that mode, "¿Qué?" would arrive broken. The mode is only
    turned on at start, so the panel relaunches itself once with it.
    """
    if sys.platform != 'win32' or sys.flags.utf8_mode:
        return
    # It relaunches as a module: that works whether it started with `assistant.py` or the installed `meetsintonia` command.
    package = str(Path(__file__).resolve().parent.parent)
    path = os.pathsep.join(filter(None, (package, os.environ.get('PYTHONPATH'))))
    try:
        sys.exit(subprocess.run([sys.executable, '-X', 'utf8', '-m', 'sintonia', *sys.argv[1:]],
                                env={**os.environ, 'PYTHONPATH': path}).returncode)
    except KeyboardInterrupt:
        sys.exit(0)


def main():
    in_utf8()
    # The terminal speaks the language of the system; the panel says its own on every request.
    i18n.use(i18n.system_language())
    parser = argparse.ArgumentParser(prog='meetsintonia', description=t('Local Meet Sintonía panel'))
    parser.add_argument('--version', action='version', version=f'Meet Sintonía {__version__}')
    parser.add_argument('--workspace', type=Path, help=t('Context folder'))
    parser.add_argument('--agent', choices=AGENTS, help=t('Answering agent'))
    parser.add_argument('--session', help=t('Name or ID of an agent session'))
    parser.add_argument('--project', help=t('Visible name of the session'))
    parser.add_argument('--model', help=t('Claude Code model'))
    parser.add_argument('--codex-model', help=t('Codex model'))
    parser.add_argument('--antigravity-model', help=t('Antigravity model'))
    parser.add_argument('--copilot-model', help=t('Copilot model'))
    parser.add_argument('--opencode-model', help=t('OpenCode model, as provider/model'))
    parser.add_argument('--whisper-model', type=Path,
                        help=t('Your own Whisper model; without this option the panel offers its own'))
    parser.add_argument('--transcript', type=Path, help=t('The _live.jsonl file of a call already in progress'))
    parser.add_argument('--auto-capture', action='store_true', help=t('Use the local Meeting Transcriber API'))
    parser.add_argument('--port', type=int, default=8767)
    parser.add_argument('--open', action='store_true', help=t('Open the default browser'))
    parser.add_argument('--profile', action='store_true', help=t('Load and save the sessions'))
    parser.add_argument('--setup', action='store_true', help=t('Open the panel in a new session'))
    parser.add_argument('--log-phrases', action='store_true',
                        help=t('Print each transcribed phrase to the terminal and whether a question was detected'))
    options = parser.parse_args()

    store = SessionStore() if options.profile or options.setup else None
    initial_message = ''
    sessions, active = [], None
    try:
        if store:
            sessions, active = store.read()
        if options.workspace:
            context = Context.from_values(options.workspace, options.session, agent=options.agent)
            # Same folder, conversation and agent: the saved vocabulary, language or permissions do not make it another one.
            same = lambda saved: saved and (saved.workspace, saved.session, saved.agent) == (context.workspace, context.session, context.agent)
            session = next((item for item in sessions if same(item.context)), None)
            if not session:
                session = Session.new(options.project or context.name, context)
                sessions.append(session)
            active = session.id
        elif options.session:
            parser.error(t('Pass --workspace when using --session.'))
        elif options.setup:
            sessions.append(Session.new(t('New session')))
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
        parser.exit(1, t('The access key could not be saved in the Sintonia data folder. {error}', error=error) + '\n')
    transcript = options.transcript.expanduser().resolve() if options.transcript else None
    meeting = Meeting(detect(), sessions, active, store.save if store else None, transcript, options.auto_capture,
                      detect)
    meeting.message = initial_message
    try:
        custom = options.whisper_model.expanduser() if options.whisper_model else None
        with serve(meeting, options.port, Transcriber.local(custom), options.log_phrases, entry.key, entry) as server:
            def link():
                # The code goes after `#`: the browser does not send it in the address, and it works only once.
                # `entry` is the name the panel reads it by.
                return f'http://127.0.0.1:{server.server_port}/#entry={entry.code}'

            entry.announce = lambda: print(t('Link for another browser: {link}', link=link()), flush=True)
            print(t('Meet Sintonía is available at {link}\nThe link gives your browser the access key of this computer and '
                    'works only once. Press Ctrl+C to close.', link=link()), flush=True)
            if options.open:
                open_url(link())
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as error:
        parser.exit(1, t('The panel could not be opened on 127.0.0.1:{port}. {error}', port=options.port, error=error) + '\n')
    finally:
        meeting.close()

