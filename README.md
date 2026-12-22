<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="meetintune/panel/brand/logo-on-dark.svg"><img src="meetintune/panel/brand/logo-on-light.svg" alt="Meet in Tune" width="480"></picture></p>

<p align="center"><em>Your AI coding agent, in tune with the meeting.</em></p>

<p align="center"><a href="https://eduer-jb.github.io/meetintune/"><strong>Website</strong></a> · English · <a href="README.es.md">Español</a></p>

<p align="center">
  <a href="https://github.com/eduer-jb/meetintune/actions/workflows/ci.yml"><img src="https://github.com/eduer-jb/meetintune/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-54EAD1" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/macOS%20%C2%B7%20Linux%20%C2%B7%20Windows-103546" alt="macOS, Linux and Windows">
  <img src="https://img.shields.io/badge/dependencies-none-103546" alt="No third-party dependencies">
</p>

# Meet in Tune

A local panel that listens to a meeting, detects the questions and answers them in seconds with the agent you already use: Claude Code, Codex, Antigravity, Copilot or OpenCode. The answer comes from your project folder, from the web or from both, and always cites its source.

<p align="center"><img src="docs/screenshots/panel.png" alt="The Meet in Tune panel with a session, its sources, the chosen agent and the answers" width="900"></p>

- **The audio does not leave your machine.** It is transcribed locally with Whisper or Parakeet; the agent only receives the text of the question.
- **The agents only read.** Each query runs in the agent's read-only mode: it cannot write or change anything. How far each agent can read, and what each one can still do, is in [SECURITY.md](SECURITY.md).
- **Spanish and English.** The meeting language is chosen per session, or detected automatically; the reply language is chosen separately. The panel itself is available in both.
- **Nothing else to install.** It is standard-library Python and HTML, CSS and JavaScript with no build step.

<p align="center"><img src="docs/screenshots/answers.png" alt="Four detected questions: three with their answer, the cited source and the Go deeper and Copy answer buttons, and one with no evidence" width="700"></p>

A meeting in English can be read in Spanish, or the other way round: the card shows the translated question and, below it, the original as it was heard.

<p align="center"><img src="docs/screenshots/reply-language.png" alt="Two questions from a meeting in Spanish, answered in English with the original question below" width="700"></p>

## What leaves your computer

- **The audio and the conversation stay.** The audio is transcribed on your machine and deleted. Phrases that are not questions are discarded there: they are not saved and they are not sent anywhere.
- **Each detected question goes to your agent**, one per query, with the name of the folder and its projects, the vocabulary of the session and fixed instructions. Nothing else from the meeting travels with it; a test (`test_only_the_question_reaches_the_agent_and_never_the_rest_of_the_conversation`) fails if that changes.
- **What the agent reads to answer goes to its provider**, with your own account, exactly as when you use that agent by hand in that folder. Meet in Tune adds no other destination and has no server of its own.
- **Web searches go out only if you choose "Folder and web" or "Web only".**

**Tell the people in the call.** Meet in Tune transcribes what everyone says, even though it keeps only the questions. Depending on where you and they are, the law may require their consent, and your employer or client may have rules about meeting tools and about sending code or questions to an AI provider. Checking this is your responsibility.

How it protects your data and what its limits are is in [SECURITY.md](SECURITY.md).

## Open the panel

Run `python3 assistant.py --profile --open` in a terminal from this folder (on Windows, `python assistant.py --profile --open` in PowerShell). The panel opens at `http://127.0.0.1:8767/`. Use it in any current browser; to share the audio of a tab, in Chrome, Edge or another Chromium-based browser. The terminal shows an entry link: the first time, enter with it (`--open` does it for you) and Chrome stores your machine's access key. The link works only once; when it is used, the terminal shows another one in case you want to enter from another browser.

### Install it as a command

If you prefer not to depend on the folder, install it with [pipx](https://pipx.pypa.io/) or try it with [uv](https://docs.astral.sh/uv/) and you will have the `meetintune` command in any terminal:

```sh
pipx install git+https://github.com/eduer-jb/meetintune.git@v0.5.0
meetintune --profile --open
```

```sh
uvx --from git+https://github.com/eduer-jb/meetintune.git@v0.5.0 meetintune --profile --open
```

From a copy of the repository, `pipx install .` works. The package installs nothing else: Meet in Tune only uses the Python standard library. It is not on PyPI yet.

### Systems

It works on macOS, Linux and Windows with Python 3.9 or later and without installing dependencies. The panel detects the system and shows the install commands of each agent and each transcription engine for that system.

| | macOS | Linux | Windows |
| --- | --- | --- | --- |
| Data folder | `~/Library/Application Support/MeetInTune` | `~/.local/share/MeetInTune` (or `$XDG_DATA_HOME/MeetInTune`) | `%LOCALAPPDATA%\MeetInTune` |
| Choose folder | System picker | `zenity` or `kdialog`; if they are missing, type the path | System picker |
| **Go deeper** opens | Terminal | The installed terminal emulator | A new console with the agent |

On Windows the panel only uses agents installed as an `.exe` program, which is what the installers in the guides leave. An `npm` install leaves a `.cmd` shim that the panel does not use, because it would pass the text of the question through `cmd.exe`.

macOS is the system where the panel is used daily. On Linux and Windows, the tests of every change run there, and every week a workflow follows the setup guides on each system and transcribes a spoken question; if something fails there, open an issue.

Listening requires `whisper.cpp` and a multilingual model in the `models` subfolder of the data folder. In **Transcription**, under the listening buttons, you choose the engine the same way you choose the agent: **Whisper small** (`ggml-small.bin`, about 0.6 s per phrase) or **Whisper turbo** (`ggml-large-v3-turbo-q5_0.bin`, about 1 s per phrase, gets more technical terms right) or **Parakeet v3**, by NVIDIA (about 0.7 s per phrase with [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)). All three run on your machine. Parakeet recognizes on its own whether English or Spanish is being spoken and returns noise as empty, but it does not use the session's **Vocabulary**: the agent corrects misheard proper names afterwards. An engine that is not downloaded appears disabled with its guide, and the choice is remembered when the panel is opened again. To change it, stop listening first. With `--whisper-model` the panel uses only the model you indicate. [Homebrew formula](https://formulae.brew.sh/formula/whisper.cpp), [Whisper models](https://github.com/ggml-org/whisper.cpp/tree/master/models)

Under the listening buttons, the panel says what it transcribes with, which model it uses and whether the voice detector is active. If the program or the model is missing, it says so right there and opens **How to set it up** with the commands; when the installation finishes, it recognizes it on its own.

With the voice detector `ggml-silero-v5.1.2.bin` in that same folder, Whisper returns a fragment of noise as empty instead of making up a phrase. It is downloaded from `https://huggingface.co/ggml-org/whisper-vad` (SHA-256 `29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf`). Without that file, Meet in Tune still transcribes, with more false phrases when there is background noise.

### Why there is no Docker

It is a design decision. Meet in Tune is not a service: it is a panel that uses what is already on your machine.

- **The agents are yours.** Each query launches the CLI you have installed, with your session. A container would force you to install them inside and sign in again, or to mount your credentials in it.
- **It uses system features:** the folder picker, the terminal that **Go deeper** opens and the browser.
- **Transcription takes advantage of your hardware.** On macOS and Windows, Docker runs in a Linux virtual machine without that acceleration.
- **Security depends on the real machine.** The panel only listens on `127.0.0.1` and each agent has its permissions per query; in a container you would have to open the port and mount the context folder, which protects less and appears to protect more.
- **There are no dependencies to package:** it is standard-library Python.

Docker is used where it adds something: `gitleaks` runs from its image in CI.

## Sessions

A session groups a name, a context folder, the answering agent and its history of questions. You can have several, for example one per meeting or per project.

1. Press **New** and type the name. The pencil on each row renames the session and the trash can deletes it with its questions. The arrow downloads a Markdown summary with the session's questions and answers, from first to last, with their source and the cited fragment.
2. Press **Choose folder** or type the path of a repository or of the folder that contains several projects.
3. Choose the agent: **Claude Code**, **Codex**, **Antigravity**, **Copilot** or **OpenCode**. If one is not installed, its option appears disabled and **How to set it up** opens below it, with the install command, the sign-in command and the official guide; when you finish, **Check again** enables it without restarting the panel. To reuse a history, type in **Linked conversation** the name or ID of a session of that agent. In **Vocabulary** type the project's proper names (products, modules, acronyms): Whisper transcribes them better and the agent uses them to correct misheard words. Save the context.

4. In **Where the answer comes from** choose **Folder only** (the default: nothing is searched on the internet), **Folder and web** (the agent answers with the folder and searches the web for what is not there) or **Web only** (no folder: it answers with searches and cites the page). With the web active, the question that was heard goes out to the internet through the agent's search tool. For now only Claude Code can search the web from the panel; with the other agents the option stays disabled.
5. **Session permissions** (off by default): **Secret files** lets the agent read `.env`, keys and credentials and shows the answer unredacted; **Links that leave the folder** lets OpenCode follow symbolic links out of it; **Broad folder** allows using your whole home folder or the disk. If a query needs one, the panel tells you which one to turn on.
6. In **Meeting language** choose **Español**, **English** or **Automatic**. The language sets how Whisper transcribes and which rules detect the questions. In **Reply language** you choose **Same** (the meeting's), **Español** or **English**: this way you can read a meeting in English in Spanish, or the other way round. When they differ, the card shows the translated question and, below it, the original as it was heard; this applies to new questions, what has already been answered does not change. Automatic recognizes the language of each phrase, but fails more often with short phrases or phrases that mix languages: if the meeting is in a single language, choose it.

These two are separate from the panel language, which is the language of the panel's own texts: the panel opens in your browser's language (Spanish if the browser is in Spanish, English otherwise) and **Panel language**, in the footer, switches it. Messages in the terminal follow the system language.

Sessions are saved in `sessions.json`, inside the data folder, and remain available when the panel is opened again. To change session or context, stop listening first.

Each query uses the agent's CLI with your authentication, in read-only mode and from the session's folder. If you linked a conversation, the query works on a temporary copy and does not modify the original. Only Claude Code and Codex copy a conversation; with Antigravity, Copilot and OpenCode that field stays disabled. Antigravity usually takes longer per question than the others. OpenCode answers with the provider and model you have configured; with none, it uses a free model from its own service. If the agent is not authenticated yet, run `claude auth login`, `codex login`, `agy login`, `copilot login` or `opencode auth login` in Terminal.

## Listening

**Listen to meeting** captures the audio of the call and your microphone. **Meeting audio** says where the call comes from:

- **Browser tab** (Chrome, Edge, Brave and other Chromium-based browsers). The browser asks what to share. For Meet, Zoom or Teams in the browser, choose the tab of the call and leave "Also share tab audio" turned on. For a desktop application, choose the entire screen and turn on system audio if the browser offers it. If you do not share audio, Meet in Tune warns you and does not start listening.
- **Audio device** (any browser, Firefox and Safari included, and desktop apps). A virtual audio device receives the sound of the call: BlackHole on macOS, VB-CABLE on Windows, or the monitor of the output on Linux. Choose it in **Meeting audio**; the panel shows the steps for your system under **How to set it up**.

Use headphones so that your microphone does not repeat the voices of the others.

**Listen to microphone** captures only your voice. It is useful for testing or for asking your own questions.

The audio is transcribed on your machine. Meet in Tune discards what is not a question and only sends the questions to the agent. A pause of up to 1.7 s when you start speaking does not cut the question; if the question arrives in two parts, Meet in Tune joins them before sending it.

## Questions and answers

Each question appears in its own card, from the most recent to the oldest, in pages of five. Listening does not wait for the agent: Meet in Tune keeps detecting questions while it queries, processes up to two at a time and leaves the rest queued. When you stop listening, the questions already received keep being processed. The header of a card collapses or expands it and the trash can deletes it.

A filler phrase or a question that names nothing to search for ("Isn't that right?", "What is it being used for?") does not spend a query: it stays as **Not asked**, with an **Ask** button in case you want the answer. A repeated question shows the answer that is already in the session; if there was no evidence, the agent does not receive it again until ten minutes have passed.

**Go deeper** opens the session's agent in a terminal, in the context folder, with the question and its answer as the first message. From there the conversation continues by hand and with all the agent's tools. If the session has a linked conversation, a copy of it is opened and the original does not change. The button also appears on questions without an answer.

Each card shows the tokens its query spent and each session shows its total, which does not go down when a question is deleted. The total adds the new input, the input read from cache and the output; hovering shows the breakdown. A query that times out does not report tokens.

The agent rereads its whole context at every step of every query, so the spend grows with the size of the context and with the number of searches. Link a conversation only if it is about the topic of the meeting: a long conversation is reread in full at every step. Point the session at the folder of the specific project and fill in **Vocabulary** so that the agent finds the answer in fewer searches. A repeated question reuses the answer that is already in the history; to ask it again, delete that card first.

## Meeting Transcriber

macOS only. As an alternative to sharing the audio from the browser, Meet in Tune can read the live transcript of Meeting Transcriber. Start the panel with `--auto-capture`, or with `--transcript /path/to/file_live.jsonl` if the recording is already running, and use **Use Meeting Transcriber**. [Transcript export](https://github.com/pasrom/meeting-transcriber/blob/main/docs/live-transcript.md), [local API](https://github.com/pasrom/meeting-transcriber/blob/main/docs/automation-api.md)

## Code and tests

`assistant.py` starts the application from the folder and `pyproject.toml` declares the `meetintune` command; both call `meetintune/cli.py`. `meetintune/` holds the transcription engines (`transcriber.py`, `whisper.py`, `parakeet.py`), the listening state (`meeting.py`), the saved sessions (`sessions.py`), the Markdown summary (`export.py`), the question detector, Whisper, the adapters of each agent (`claude.py`, `codex.py`, `antigravity.py`, `copilot.py`, `opencode.py`), and the local API. The panel is in `meetintune/panel/`: `microphone.js` captures the audio and groups it into phrases, `history.js` shows the cards and `panel.js` coordinates the panel. The server deletes each temporary audio file after transcribing it.

English is the source language of every text. The Spanish translations live in `meetintune/locales/es.json` (server and terminal messages) and `meetintune/panel/locales/es.json` (panel texts); `meetintune/i18n.py` and `meetintune/panel/i18n.js` apply them. `tests/test_i18n.py` fails if a text has no translation or a translation is unused.

If it stops detecting questions, start the panel with `--log-phrases`: the terminal shows each transcribed phrase, its duration and whether a question was detected.

Run `python3 -B -m unittest discover -s tests` and `node --test tests/microphone.test.cjs` from this folder. The tests use controlled transcriptions and answers.

Every push and every pull request goes through the workflow in [`.github/workflows/ci.yml`](.github/workflows/ci.yml): the tests on Linux, macOS and Windows, `ruff` for Python, the JavaScript syntax and `gitleaks` over the whole history.

To propose a change, see [CONTRIBUTING.md](CONTRIBUTING.md). The changes of each version are in [CHANGELOG.md](CHANGELOG.md).

## Brand and typography

The logos are in `meetintune/panel/brand/` with their usage and color guide (`GUIDE.txt`). The panel uses Red Hat Display, Red Hat Text and Red Hat Mono, served from `meetintune/panel/fonts/` under the SIL Open Font License 1.1 (`OFL.txt`); no third-party font or resource is loaded.

## Third-party trademarks

Claude Code, Codex, Antigravity, Copilot, OpenCode, Whisper, Parakeet, Chrome, Edge, Brave, Firefox, Safari, BlackHole, VB-CABLE and other names mentioned are trademarks of their respective owners. Meet in Tune names them only to indicate which tools it works with: it is not affiliated with those companies nor sponsored or endorsed by them, and it does not include or distribute their logos or their software.
