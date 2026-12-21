"""Translations of the messages the server and the terminal show.

English is the source language: the code holds the English message and `locales/<language>.json` maps it to its
translation. A message without a translation is shown in English.
"""
import json
import locale
import os
from pathlib import Path


LANGUAGES = ('en', 'es')
LOCALES = Path(__file__).resolve().parent / 'locales'
catalogs = {}
# One person uses the panel, so one language for the whole process is enough: the panel sends its own on every request.
selected = 'en'


def use(language):
    global selected
    if language in LANGUAGES:
        selected = language
    return selected


def current():
    return selected


def catalog(language):
    if language not in catalogs:
        path = LOCALES / f'{language}.json'
        catalogs[language] = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    return catalogs[language]


def t(message, **values):
    """Translates `message` to the language in use and fills in its `{name}` values."""
    text = message if selected == 'en' else catalog(selected).get(message, message)
    return text.format(**values) if values else text


def N_(message):
    """Marks a message kept in a constant, so the tests find it; `t()` translates it when it is shown."""
    return message


def system_language():
    """The language of the terminal: the one the messages use until the panel says its own."""
    for name in ('LC_ALL', 'LC_MESSAGES', 'LANG'):
        value = os.environ.get(name)
        if value:
            break
    else:
        try:
            value = locale.getlocale()[0]
        except ValueError:
            value = None
    return 'es' if (value or '').lower().startswith(('es', 'spanish')) else 'en'
