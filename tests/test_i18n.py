import ast
import json
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

from meetintune import i18n

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / 'meetintune'
PANEL = PACKAGE / 'panel'
VALUES = re.compile(r'\{(\w+)\}')
# A translatable text in JavaScript is always a literal inside `t(...)`, so this finds every one of them.
CALL = re.compile(r"""(?<![\w.])t\(\s*(?:'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\$]|\\.)*)`)""")


def server_messages():
    found = set()
    for path in PACKAGE.glob('*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Call) and getattr(node.func, 'id', getattr(node.func, 'attr', '')) in ('t', 'N_'):
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    found.add(node.args[0].value)
    return found


class Marked(HTMLParser):
    """Collects the texts and attributes the page marks with `data-i18n` and `data-i18n-attr`."""

    def __init__(self):
        super().__init__()
        self.found, self.open, self.text = set(), None, ''

    def handle_starttag(self, tag, attributes):
        values = dict(attributes)
        assert self.open is None, f'<{self.open}> marked with data-i18n holds another element: <{tag}>'
        for name in (values.get('data-i18n-attr') or '').split():
            self.found.add(values[name])
        if 'data-i18n' in values:
            self.open, self.text = tag, ''

    def handle_data(self, data):
        if self.open:
            self.text += data

    def handle_endtag(self, tag):
        if self.open == tag:
            self.found.add(self.text.strip())
            self.open = None


def panel_messages():
    page = Marked()
    page.feed((PANEL / 'index.html').read_text(encoding='utf-8'))
    found = set(page.found)
    title = re.search(r'<title>(.*?)</title>', (PANEL / 'index.html').read_text(encoding='utf-8'))
    found.add(title.group(1))
    for path in PANEL.glob('*.js'):
        for match in CALL.finditer(path.read_text(encoding='utf-8')):
            text = next(group for group in match.groups() if group is not None)
            found.add(re.sub(r'\\(.)', lambda escaped: {'n': '\n'}.get(escaped.group(1), escaped.group(1)), text))
    return found


class TranslationTest(unittest.TestCase):
    def tearDown(self):
        i18n.use('en')

    def complete(self, messages, path):
        catalog = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(sorted(messages - set(catalog)), [], f'Without a translation in {path.name}')
        self.assertEqual(sorted(set(catalog) - messages), [], f'Translations nobody uses in {path.name}')
        for message, translation in catalog.items():
            self.assertTrue(translation.strip(), message)
            self.assertEqual(sorted(VALUES.findall(message)), sorted(VALUES.findall(translation)), message)

    def test_every_server_message_has_a_spanish_translation(self):
        self.complete(server_messages(), PACKAGE / 'locales' / 'es.json')

    def test_every_panel_text_has_a_spanish_translation(self):
        self.complete(panel_messages(), PANEL / 'locales' / 'es.json')

    def test_messages_follow_the_language_in_use(self):
        i18n.catalogs['es'] = {'Stop listening to change {what}.': 'Detén la escucha para cambiar {what}.'}
        try:
            self.assertEqual(i18n.t('Stop listening to change {what}.', what='x'), 'Stop listening to change x.')
            i18n.use('es')
            self.assertEqual(i18n.t('Stop listening to change {what}.', what='x'), 'Detén la escucha para cambiar x.')
            self.assertEqual(i18n.t('Not translated'), 'Not translated')
            self.assertEqual(i18n.use('fr'), 'es')
        finally:
            del i18n.catalogs['es']

    def test_the_terminal_language_comes_from_the_system(self):
        from unittest.mock import patch
        with patch.dict('os.environ', {'LANG': 'es_CO.UTF-8'}, clear=True):
            self.assertEqual(i18n.system_language(), 'es')
        with patch.dict('os.environ', {'LANG': 'de_DE.UTF-8'}, clear=True):
            self.assertEqual(i18n.system_language(), 'en')


if __name__ == '__main__':
    unittest.main()
