# Contributing to Meet in Tune

Thank you for wanting to improve it. The project is small on purpose: standard-library Python and HTML, CSS and JavaScript with no build step.

## Set up the environment

You need Python 3.9 or later and, for the microphone tests, Node 22. There is nothing to install with `pip` or with `npm`: the panel starts from the folder.

```sh
git clone https://github.com/eduer-jb/meetintune.git
cd meetintune
python3 assistant.py --profile --open
```

## Before opening a pull request

```sh
python3 -B -m unittest discover -s tests
node --test tests/microphone.test.cjs
ruff check .
```

`ruff` is the only external tool (`pip install ruff`), and only to check the style. If you touch `pyproject.toml` or add a file to the panel, also check that the package installs: `pip install .` in a virtual environment and `meetintune --version`. CI repeats these commands on macOS, Linux and Windows and looks for credentials with `gitleaks`.

## Setup guides

The commands in the panel's **How to set it up** guides are code too: a person copies them as they are. `tests/test_guides.py` checks them on every change without running them (one command per step and system, downloads from the expected places, the file names and folders the code reads). The **Setup guides** workflow runs them for real every week on Linux (x64, ARM and fresh Ubuntu and Debian images), Windows and macOS, and transcribes a spoken question with each engine. It also runs when a pull request touches the guides, and you can start it by hand from the **Actions** tab.

## Before a release

1. Run **Setup guides** by hand on the commit to release and check that it is green.
2. What CI cannot try, by hand on a real computer: sharing a tab with audio, a virtual input in **Meeting audio** (BlackHole, VB-CABLE, the Linux monitor), opening the terminal and the folder picker.
3. Update `CHANGELOG.md`, the version in `meetintune/__init__.py` and the `@vX.Y.Z` of the install commands.

## Criteria

- **No dependencies.** No Python or JavaScript packages, and no resources loaded from other sites.
- **The agents only read.** A change that widens what an agent can read, write or run must be off by default, be requested per session and be explained in `SECURITY.md`.
- **The audio does not leave the machine.**
- **Every change in behavior comes with its test.** The tests use simulated agents and transcriptions: they make no real queries.
- **Three systems.** If you touch paths, processes or the terminal, think about macOS, Linux and Windows.
- **No third-party logos.** The agents are named with text.
- Code, comments, docs and commit messages are in English. Every visible text needs its Spanish translation.

## Texts and translations

English is the source language: the code holds the English text and a catalog maps it to its translation.

- **A panel text:** write it in English, with `t('…')` in JavaScript or `data-i18n` on the element in `index.html` (`data-i18n-attr` lists the attributes to translate), and add the Spanish to `meetintune/panel/locales/es.json`.
- **A server or terminal message:** write it in English with `t('…')` from `meetintune/i18n.py` and add the Spanish to `meetintune/locales/es.json`.

`tests/test_i18n.py` fails if a text has no translation or a translation is unused.

To add a language, add its code to `LANGUAGES` in `meetintune/i18n.py` and in `meetintune/panel/i18n.js`, create its two catalogs next to the `es.json` files with every text translated, have the server serve the new panel catalog, add the option to the **Panel language** selector and extend `tests/test_i18n.py` to check it.

## Security bugs

Do not open a public issue: follow what [SECURITY.md](SECURITY.md) says.
