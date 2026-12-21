"""The commands of the setup guides in the panel, as each system shows them.

The panel holds every command for every system and hides, with CSS, the ones that are not for the computer it runs on
(`panel.css`: an element is shown when each ancestor with `data-os` lists the system and each ancestor with `data-arch`
lists the architecture). This module reads `index.html` and applies the same rule, so the tests and the guide check run
exactly what a person would copy.

Not named `test_*`: it is a helper, not a test module.
"""
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import NamedTuple

PANEL = Path(__file__).resolve().parent.parent / 'meetintune' / 'panel' / 'index.html'
PLATFORMS = (('macos', 'arm64'), ('macos', 'x64'), ('linux', 'x64'), ('linux', 'arm64'), ('windows', 'x64'))
URL = re.compile(r'https://[^\s"\';|]+')
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source', 'track', 'wbr'}


class Command(NamedTuple):
    kind: str       # 'engine' or 'agent'
    key: str        # data-engine or data-agent of the guide
    step: str       # data-needs of the step ('program', 'modelFile') or its position ('1', '2')
    systems: tuple  # each ancestor's data-os, split
    archs: tuple    # each ancestor's data-arch, split
    text: str

    def shown(self, system, arch):
        return all(system in names for names in self.systems) and all(arch in names for names in self.archs)


class Reader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.found, self.code = [], [], None

    def handle_starttag(self, tag, attributes):
        values = dict(attributes)
        if tag == 'li':
            # A step without data-needs is named by its position in the list: '1' installs, '2' signs in.
            listing = next((v for t, v in reversed(self.stack) if t == 'ol'), {})
            listing['position'] = listing.get('position', 0) + 1
            values.setdefault('data-needs', str(listing['position']))
        if tag not in VOID:
            self.stack.append((tag, values))
        if tag == 'code' and any(t == 'span' and 'command' in (v.get('class') or '').split() for t, v in self.stack):
            self.code = ''

    def handle_endtag(self, tag):
        if tag == 'code' and self.code is not None:
            self.record(self.code)
            self.code = None
        while self.stack:
            if self.stack.pop()[0] == tag:
                break

    def handle_data(self, data):
        if self.code is not None:
            self.code += data

    def record(self, text):
        guide = next(((v.get('data-engine') and 'engine' or 'agent', v.get('data-engine') or v.get('data-agent'))
                      for t, v in reversed(self.stack)
                      if t == 'details' and (v.get('data-engine') or v.get('data-agent'))), None)
        if not guide:
            return
        step = next((v['data-needs'] for t, v in reversed(self.stack) if t == 'li'), '')
        self.found.append(Command(*guide, step,
                                  tuple(tuple(v['data-os'].split()) for _t, v in self.stack if 'data-os' in v),
                                  tuple(tuple(v['data-arch'].split()) for _t, v in self.stack if 'data-arch' in v),
                                  text.strip()))


def all_commands(path=PANEL):
    reader = Reader()
    reader.feed(Path(path).read_text(encoding='utf-8'))
    return reader.found


def commands(system, arch, path=PANEL):
    """{(kind, key, step): [command, …]} with the commands a person sees on that system and architecture."""
    found = {}
    for command in all_commands(path):
        if command.shown(system, arch):
            found.setdefault((command.kind, command.key, command.step), []).append(command.text)
    return found
