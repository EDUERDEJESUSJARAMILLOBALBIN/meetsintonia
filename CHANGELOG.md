# Changelog

Versions follow [SemVer](https://semver.org/). While it is 0.x, a minor version may change behavior.

## 0.5.0 — 2026-12-21

- **Meeting audio** chooses where the call comes from: **Browser tab** (Chrome, Edge, Brave and other Chromium-based browsers), or **Audio device**, a device that carries the call. With a virtual audio device (BlackHole on macOS, VB-CABLE on Windows, the output monitor on Linux) the meeting is heard in any browser, Firefox and Safari included, and from desktop Zoom or Teams. The device list puts the virtual ones first and chooses one on its own; the panel shows the steps for each system.
- In a browser that does not share tab audio, the panel says so before opening the share picker, instead of failing after it.
- The texts no longer ask for Chrome: the panel works in any current browser.
- On Linux, Whisper is now installed from the official whisper.cpp build into the data folder, with `sudo apt install libgomp1` as its only system step. The guide used to ask for Homebrew, which most Linux systems do not have.
- The setup guides are now tested: every change checks their commands, and every week a workflow runs them on Linux, Windows and macOS and transcribes a spoken question with each engine.
- The panel, the README and the site remind you to tell the people in the call that Meet in Tune transcribes what they say. The site footer says that GitHub Pages logs visitors' IP addresses and that the software comes without warranty.
- Without the access key, the panel says where the link is (the last one in the terminal where Meet in Tune runs) and what to do if that terminal was closed.
- The logo of the panel opens the project site, in the language of the panel.
- New logos: the waves symbol in its square and the wordmark, for dark and light backgrounds, with favicon and phone icon. The README shows the version that matches the GitHub theme.

## 0.4.0 — 2026-12-21

The project is now called **Meet in Tune** (it was Meet Sintonía): the name says what it is for, a meeting in tune with the code.

- The repository is `eduer-jb/meetintune`, the command and the package are `meetintune`, and the Python package folder is `meetintune/`. Reinstall with `pipx install git+https://github.com/eduer-jb/meetintune.git@v0.4.0`; `python3 assistant.py` works as before.
- The data folder is now `MeetInTune`. If you already have the `Sintonia` folder, it keeps being used and nothing is moved; to adopt the new name, close the panel and rename the folder.
- Each browser needs the entry link once more: the saved access key and the panel language are stored under the new name.
- New wordmark with the new name, set in Red Hat Display; the icon does not change.
- The project has a site: https://eduer-jb.github.io/meetintune/
- The screenshots show the panel at work, with demo data.

## 0.3.2 — 2026-12-21

- A browser without the access key now says so where you look: "Access key needed" on the main button and the steps in the questions area, instead of an "Open local panel" button that only reloaded the page.
- The setup guide names that message and says where the new link appears.

## 0.3.1 — 2026-12-21

After a security review for the public release.

- New session permission **Hooks and MCP servers**. Without it, Copilot is not queried in a folder that brings hooks or MCP servers (the panel says which file), and OpenCode runs without the MCP servers and plugins of your configuration.
- More files count as secret files: `.envrc`, `.dev.vars`, `.git-credentials`, `id_ecdsa*`, `*.jks`, Terraform state and variables, `kubeconfig` and service-account keys.
- The Markdown summary leaves images in an answer as text.
- The data folder is closed to other accounts from the first start.
- README: new section "What leaves your computer"; the read-only claim no longer says more than each agent enforces. SECURITY: corrected what Codex, Go deeper and the access key do, and listed what secret redaction misses.
- The install command pins the version.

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
