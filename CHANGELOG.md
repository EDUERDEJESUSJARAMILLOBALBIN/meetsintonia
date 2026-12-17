# Changelog

Versions follow [SemVer](https://semver.org/). While it is 0.x, a minor version may change behavior.

## 0.3.0 — 2026-12-17

- English is now the source language of the code, the docs and the file names. The Spanish README is in `README.es.md`.
- The panel and server texts are translated (English and Spanish). The panel opens in the browser's language and a **Panel language** selector switches it; the terminal follows the system language.
- Files and folders renamed to English: the setup guide is now `docs/setup.md`; the screenshots are in `docs/screenshots/` (`panel.png`, `answers.png`, `reply-language.png`); the macOS launcher is `Open Meet Sintonia.command`; the brand folder holds `GUIDE.txt`, `icon.svg`, `logo-on-light.svg` and `logo-on-dark.svg`.

## 0.2.0 — 2026-12-17

- It installs with `pipx` or `uvx` and provides the `meetsintonia` command; `python3 assistant.py` still works from the folder.
- The panel (HTML, CSS, JavaScript, fonts and logos) moves to `sintonia/panel/` to travel inside the package.
- `--version` shows the version.

## 0.1.0 — 2026-12-17

First tagged version.

- Local panel that listens to the meeting or the microphone from Chrome, transcribes on the machine and detects the questions.
- Answers with Claude Code, Codex, Antigravity, Copilot or OpenCode, in read-only mode and with the source cited.
- Answer from the folder, from the web or from both.
- Transcription with Whisper small, Whisper turbo or Parakeet v3.
- Spanish and English; the reply language is chosen separately from the meeting language.
- Sessions with their folder, their agent, their history, their token spend and a Markdown summary.
- Per-session permissions for secret files, links that leave the folder and broad folders.
- Access key for the local API, delivered with a single-use link.
- macOS, Linux and Windows.
