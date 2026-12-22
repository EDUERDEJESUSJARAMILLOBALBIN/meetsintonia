"""Runs the setup guides of the panel on this computer, the way a person would, and checks the result.

For each engine it runs the commands the panel shows for this system, only for the steps that are still missing, as the
panel does. Then, in a new process, it checks that Meet in Tune finds the engine ready and that it transcribes a spoken
question. For each agent it runs the install command and checks that Meet in Tune finds the program, with no sign-in.

The exit code of a command proves little (`;` in PowerShell and a 404 saved by `curl.exe` do not stop anything), so
what counts is the state afterwards. It writes a table to the job summary and fails if any check failed.

    python .github/scripts/guide_check.py --engines whisper-small,parakeet --head-only whisper-turbo
    python .github/scripts/guide_check.py --agents claude,codex
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

import guides  # noqa: E402
from meetintune import system  # noqa: E402

WAV = ROOT / 'tests' / 'fixtures' / 'question-en.wav'
PROGRAMS = {'claude': 'claude', 'codex': 'codex', 'antigravity': 'agy', 'copilot': 'copilot', 'opencode': 'opencode'}
# What Meet in Tune sees, measured in a new process: the data folder and the engines are read when they are imported.
PROBE = r'''
import json, sys
from pathlib import Path
from meetintune import system, transcriber
from meetintune.questions import extract_questions
engine = transcriber.Transcriber.local(path=None).engines[sys.argv[1]][1]
state = transcriber.missing(engine)
state['executable'] = engine.executable or ''
state['model'] = str(getattr(engine, 'model', ''))
state['inside'] = bool(engine.executable) and Path(engine.executable).resolve().is_relative_to(system.SUPPORT.resolve())
if state['ready'] and len(sys.argv) > 2:
    try:
        text = engine.transcribe(Path(sys.argv[2]).read_bytes(), language='en')
    except RuntimeError as error:
        cause = error.__cause__
        detail = getattr(cause, 'stderr', None) or str(cause)
        detail = detail.decode(errors='replace') if isinstance(detail, bytes) else str(detail)
        kind = f'{type(cause).__name__} {getattr(cause, "returncode", "")}'.strip()
        raise SystemExit(f'{error} [{kind}] {detail.strip()[-400:]}')
    state.update(text=text, questions=list(extract_questions(text, 'en')))
print(json.dumps(state))
'''


def shell(command):
    if system.NAME == 'windows':
        # Windows PowerShell 5.1, the one every Windows has, and not the `pwsh` of the runners.
        return [system.POWERSHELL, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', command]
    return ['bash', '-eo', 'pipefail', '-c', command]


def run(command, log):
    started = time.monotonic()
    # A person opens Windows PowerShell from the Start menu; the runner starts it from PowerShell 7, whose modules
    # would break Expand-Archive and Get-FileHash in 5.1.
    environ = system.powershell_environment() if system.NAME == 'windows' else None
    done = subprocess.run(shell(command), cwd=Path.home(), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          errors='replace', timeout=1200, env=environ)
    log.append(f'$ {command}\n[exit {done.returncode}, {time.monotonic() - started:.0f} s]\n'
               f'{done.stdout[-3000:]}{done.stderr[-3000:]}')
    return done.returncode


def probe(engine, wav=None):
    arguments = [sys.executable, '-B', '-c', PROBE, engine] + ([str(wav)] if wav else [])
    done = subprocess.run(arguments, cwd=ROOT, capture_output=True, text=True, errors='replace', timeout=300)
    if done.returncode:
        return {'ready': False, 'error': ' / '.join(done.stderr.strip().splitlines())[-700:] or 'no output'}
    return json.loads(done.stdout)


def without_gpu(engine):
    state = probe(engine)
    done = subprocess.run([state['executable'], '-m', state['model'], '-f', str(WAV), '-l', 'en', '-nt', '-np', '-ng'],
                          capture_output=True, text=True, errors='replace', timeout=300)
    text = done.stdout.strip()
    sys.path.insert(0, str(ROOT))
    from meetintune.questions import extract_questions
    state.update(text=text, questions=list(extract_questions(text, 'en')), note='without the GPU of the virtual Mac')
    return state


def reachable(url):
    request = urllib.request.Request(url, method='HEAD', headers={'User-Agent': 'meetintune-guide-check'})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status == 200
    except OSError:
        return False


def check_engine(engine, found, head_only, log):
    result = {'check': engine, 'ok': False, 'notes': []}
    state = probe(engine)
    for step in ('program', 'modelFile'):
        [command] = found[('engine', engine, step)]
        if state.get('error'):
            result['notes'].append(f"before: {state['error']}")
        elif state.get(step):
            result['notes'].append(f'{step}: already there')
            continue
        if step == 'modelFile' and head_only:
            # The same program and folder as another engine: checking that the files exist is enough.
            urls = guides.URL.findall(command)
            answering = [url for url in urls if reachable(url)]
            result['ok'] = bool(urls) and answering == urls
            result['notes'].append(f'modelFile: {len(answering)} of {len(urls)} downloads answer')
            return result
        code = run(command, log)
        if code:
            code = run(command, log)  # Once more, as a person would after a dropped download.
        result['notes'].append(f'{step}: exit {code}')
    state = probe(engine, WAV)
    if system.NAME == 'macos' and engine.startswith('whisper') and 'TimeoutExpired' in state.get('error', ''):
        # The Macs of GitHub are virtual machines without a graphics card, and Whisper uses it on a Mac: it does not
        # finish in the 25 s of the panel. Without it, on the processor, it shows that the program and model work.
        state = without_gpu(engine)
    result.update(state=state)
    inside = system.NAME == 'macos' and engine.startswith('whisper') or state.get('inside')
    heard = state.get('questions') and 'fail' in state.get('text', '').lower()
    result['ok'] = bool(state.get('ready') and inside and heard)
    if state.get('note'):
        result['notes'].append(state['note'])
    result['notes'] += [f"ready: {state.get('ready')}", f"program in the data folder: {bool(inside)}",
                        f"heard: {state.get('text', '')!r}", f"questions: {state.get('questions')}"]
    if state.get('error'):
        result['notes'].append(f"error: {state['error']}")
    return result


def check_agent(agent, found, log):
    [command] = found[('agent', agent, '1')]
    if command.startswith('winget install'):
        # Accepting the terms of winget is the person's decision, so the guide does not do it; CI has no one to ask.
        command += ' --accept-source-agreements --accept-package-agreements --disable-interactivity'
    exit_code = run(command, log)
    # A new process with the PATH the job started with: the installer only changed the PATH of new terminals.
    found_at = subprocess.run([sys.executable, '-B', '-c',
                               f'from meetintune import system; print(system.find_program({PROGRAMS[agent]!r}) or "")'],
                              cwd=ROOT, capture_output=True, text=True).stdout.strip()
    result = {'check': agent, 'ok': bool(found_at), 'notes': [f'install: exit {exit_code}', f'found: {found_at or "no"}']}
    if found_at:
        try:
            version = subprocess.run([found_at, '--version'], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                     errors='replace', timeout=120)
            result['notes'].append(f'--version: {(version.stdout or version.stderr).strip()[:80]!r}')
        except (OSError, subprocess.SubprocessError) as error:
            result['notes'].append(f'--version: {error}')
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--engines', default='')
    parser.add_argument('--head-only', default='')
    parser.add_argument('--agents', default='')
    parser.add_argument('--summary', default=os.environ.get('GITHUB_STEP_SUMMARY', ''))
    parser.add_argument('--log', default='guide-check.log')
    options = parser.parse_args()
    found = guides.commands(system.NAME, system.ARCH)
    log, results = [], []
    head_only = set(filter(None, options.head_only.split(',')))
    for engine in filter(None, options.engines.split(',')):
        results.append(check_engine(engine, found, engine in head_only, log))
    for engine in head_only - set(options.engines.split(',')):
        results.append(check_engine(engine, found, True, log))
    for agent in filter(None, options.agents.split(',')):
        results.append(check_agent(agent, found, log))
    title = f'### Guides on {system.NAME} {system.ARCH}\n\n| Check | Result | Details |\n|---|---|---|\n'
    rows = ''.join(f"| {r['check']} | {'✅' if r['ok'] else '❌'} | {'<br>'.join(r['notes']).replace('|', '/')} |\n"
                   for r in results)
    print(title + rows)
    if options.summary:
        with open(options.summary, 'a', encoding='utf-8') as file:
            file.write(title + rows + '\n')
    Path(options.log).write_text('\n'.join(log), encoding='utf-8')
    return 0 if results and all(r['ok'] for r in results) else 1


if __name__ == '__main__':
    sys.exit(main())
