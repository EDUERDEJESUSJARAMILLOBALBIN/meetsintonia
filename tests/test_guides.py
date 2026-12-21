"""The setup guides of the panel, checked without running them: one command per step and system, pointing where the code
looks. `.github/scripts/guide_check.py` runs them for real on each system, every week."""
import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

import guides
from meetintune import parakeet, transcriber, whisper

ROOT = Path(__file__).resolve().parent.parent
ENGINES = ('whisper-small', 'whisper-turbo', 'parakeet')
AGENTS = {'claude': 'claude', 'codex': 'codex', 'antigravity': 'agy', 'copilot': 'copilot', 'opencode': 'opencode'}
URL = guides.URL
# Where a guide may download from. A command that points anywhere else, by mistake or on purpose, fails here.
ALLOWED = (('github.com', '/ggml-org/whisper.cpp/releases/download/'),
           ('github.com', '/k2-fsa/sherpa-onnx/releases/download/'),
           ('huggingface.co', '/ggerganov/whisper.cpp/resolve/main/'),
           ('huggingface.co', '/ggml-org/whisper-vad/resolve/main/'),
           ('claude.ai', '/install.'), ('chatgpt.com', '/codex/install.'), ('antigravity.google', '/cli/install.'),
           ('gh.io', '/copilot-install'), ('opencode.ai', '/'))
# The data folder each guide writes to, as the shell of each system spells it (see `system.support_folder`).
DATA = {'macos': r'~/Library/Application\ Support/MeetInTune/',
        'linux': '"${XDG_DATA_HOME:-$HOME/.local/share}/MeetInTune/',
        'windows': '"$env:LOCALAPPDATA\\MeetInTune\\'}


def every_url():
    return [url for command in guides.all_commands() for url in URL.findall(command.text)]


class GuideTests(unittest.TestCase):
    def test_each_system_sees_one_command_per_step(self):
        for system, arch in guides.PLATFORMS:
            found = guides.commands(system, arch)
            for engine in ENGINES:
                for step in ('program', 'modelFile'):
                    with self.subTest(system=system, arch=arch, engine=engine, step=step):
                        self.assertEqual(len(found.get(('engine', engine, step), [])), 1)
            for agent, program in AGENTS.items():
                with self.subTest(system=system, arch=arch, agent=agent):
                    self.assertEqual(len(found.get(('agent', agent, '1'), [])), 1)
                    [login] = found[('agent', agent, '2')]
                    self.assertTrue(login.startswith(f'{program} ') and login.endswith('login'), login)

    def test_homebrew_only_on_macos(self):
        for command in guides.all_commands():
            if 'brew ' in command.text:
                with self.subTest(command=command.text):
                    self.assertEqual(command.systems, (('macos',),))

    def test_windows_commands_work_in_windows_powershell(self):
        # PowerShell 5.1, the one every Windows has: `&&` does not exist there and `curl` is Invoke-WebRequest.
        for (_kind, _key, _step), texts in guides.commands('windows', 'x64').items():
            for text in texts:
                with self.subTest(command=text):
                    self.assertNotIn('&&', text)
                    self.assertIsNone(re.search(r'(?<![\w.])curl(?!\.exe)\b', text))

    def test_sudo_only_installs_a_system_package(self):
        for command in guides.all_commands():
            for use in re.findall(r'sudo [^&;|]*', command.text):
                with self.subTest(command=command.text):
                    self.assertRegex(use, r'^sudo (apt|dnf) install (-y )?[\w.+-]+ ?$')

    def test_downloads_come_from_the_expected_places(self):
        for url in every_url():
            parts = urlsplit(url)
            with self.subTest(url=url):
                self.assertTrue(any(parts.netloc == host and parts.path.startswith(path) for host, path in ALLOWED))

    def test_every_system_uses_the_same_pinned_release(self):
        for project in ('ggml-org/whisper.cpp', 'k2-fsa/sherpa-onnx'):
            tags = {re.search(rf'{project}/releases/download/([^/]+)/', url).group(1)
                    for url in every_url() if f'/{project}/releases/download/' in url}
            tags.discard('asr-models')  # sherpa-onnx keeps the models under a release of their own.
            with self.subTest(project=project):
                self.assertEqual(len(tags), 1, tags)

    def test_files_have_the_names_the_code_looks_for(self):
        models = dict((key, file) for key, _name, file in transcriber.LOCAL)
        for system, arch in guides.PLATFORMS:
            found = guides.commands(system, arch)
            for engine, file in models.items():
                [text] = found[('engine', engine, 'modelFile')]
                with self.subTest(system=system, engine=engine):
                    self.assertIn(f'/{file}', text)
                    self.assertIn(f'/{whisper.VAD.name}', text)
            [text] = found[('engine', 'parakeet', 'modelFile')]
            with self.subTest(system=system, engine='parakeet'):
                self.assertIn(f'/{parakeet.MODEL.name}.tar.bz2', text)

    def test_files_go_to_the_folders_the_code_reads(self):
        folders = {'program': {'whisper-small': 'whisper', 'whisper-turbo': 'whisper', 'parakeet': parakeet.SHERPA.name},
                   'modelFile': {'whisper-small': whisper.MODELS.name, 'whisper-turbo': whisper.MODELS.name,
                                 'parakeet': parakeet.SHERPA.name}}
        for system, arch in guides.PLATFORMS:
            for (kind, engine, step), [text] in guides.commands(system, arch).items():
                if kind != 'engine' or text == 'brew install whisper-cpp':
                    continue
                with self.subTest(system=system, arch=arch, engine=engine, step=step):
                    self.assertIn(DATA[system] + folders[step][engine], text)

    def test_the_written_guide_points_to_the_same_downloads(self):
        written = URL.findall((ROOT / 'docs' / 'setup.md').read_text(encoding='utf-8'))
        shown = set(every_url())
        for url in written:
            if '/releases/download/' in url or '/resolve/main/' in url:
                with self.subTest(url=url):
                    self.assertIn(url.rstrip('.)`'), shown)


if __name__ == '__main__':
    unittest.main()
