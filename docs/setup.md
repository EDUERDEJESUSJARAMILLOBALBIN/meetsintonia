# How to run Meet in Tune

Meet in Tune is a local panel that listens to a meeting, detects the questions and answers them with Claude Code, Codex, Antigravity, Copilot or OpenCode using a folder on your machine as context. Everything runs on your machine: the audio is transcribed with local Whisper and only the detected questions are sent to the agent.

## Requirements

- macOS, Linux or Windows, with a current browser. Sharing the audio of a tab needs Chrome, Edge or another Chromium-based browser; in Firefox or Safari, the meeting is heard through a virtual audio device (see **Listen to meeting**, below).
- Python 3.9 or later. On macOS it comes with the Xcode command line tools (`xcode-select --install`). The project uses no pip packages.
- At least one agent installed and signed in: Claude Code, Codex, Antigravity CLI, GitHub Copilot CLI or OpenCode. It was tested with Claude Code 2.1.347, Codex 0.177.4, Antigravity CLI 1.5.31, Copilot CLI 1.0.126 and OpenCode 2.5.1; an older version may not accept the options the panel uses.

## Installation

These steps are the ones for macOS. On Linux and Windows, open the panel and follow **How to set it up**, under **Transcription**: it shows the same commands adapted to your system, ready to copy.

On Debian or Ubuntu, Whisper is the official whisper.cpp build unpacked in the data folder; only its system library needs `sudo` (use `whisper-bin-ubuntu-arm64` on ARM):

```sh
sudo apt install -y libgomp1
mkdir -p "${XDG_DATA_HOME:-$HOME/.local/share}/MeetInTune/whisper" && cd "$_"
curl -fL https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-ubuntu-x64.tar.gz | tar -xz
```

1. Install Whisper with [Homebrew](https://brew.sh):

   ```sh
   brew install whisper-cpp
   ```

2. Download the transcription model (487 MB) and the voice detector (less than 1 MB):

   ```sh
   mkdir -p ~/Library/Application\ Support/MeetInTune/models
   cd ~/Library/Application\ Support/MeetInTune/models
   curl -fL -O https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin
   curl -fL -O https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin
   ```

3. Check that the agent answers in the terminal. If it is not signed in, run `claude auth login`, `codex login`, `agy login`, `copilot login` or `opencode auth login`.

## Open the panel

From the `meetintune` folder:

```sh
cd meetintune
python3 assistant.py --profile --open
```

On Windows, from PowerShell, the command is `python assistant.py --profile --open`.

If you installed it with `pipx` or `uvx` (see the [README](../README.md)), the command is `meetintune --profile --open` from any folder.

The panel is at `http://127.0.0.1:8767/`. The first time, open it with the full link that Terminal shows: it gives your browser your machine's access key. Each link works only once; if it was opened in another browser, copy the new link that Terminal shows below it. To close it, press Ctrl+C in Terminal.

On macOS you can also double-click `Open Meet in Tune.command`. If macOS blocks it because it comes from a downloaded file, use the Terminal command.

## First use

1. In **Sessions**, press **New** and give it a name, for example that of the meeting or the project.
2. Press **Choose folder** and select the repository you will be asked about. A folder with a single repository gives faster and more precise answers than a folder with many projects.
3. Choose the answering agent among the ones you have installed. In **Vocabulary** type the project's proper names (products, modules, acronyms), separated by commas. Choose the **Meeting language** (Spanish, English or automatic). Save the context.
4. Press **Listen to microphone**, accept the browser's permission and ask a question out loud to test. The question appears as a card and the answer arrives when the agent finishes.
5. In a call, press **Listen to meeting**, choose the Meet, Zoom or Teams tab and leave "Also share tab audio" turned on. Use headphones so that your microphone does not repeat the voices of the others.

### Listen to meeting in any browser, or to a desktop app

Firefox and Safari share a tab without its audio, and a desktop Zoom or Teams has no tab to share. In those cases a virtual audio device receives the sound of the call, and the panel reads it like a microphone:

- **macOS:** `brew install --cask blackhole-2ch`. In Audio MIDI Setup, create a Multi-Output Device with your speakers or headphones and BlackHole 2ch, and choose it as the output in System Settings, Sound.
- **Windows:** install [VB-CABLE](https://vb-audio.com/Cable/) and choose CABLE Input as the speaker of the meeting. To keep hearing it, turn on "Listen to this device" in the properties of CABLE Output.
- **Linux:** PipeWire and PulseAudio already offer each output as an input named "Monitor of …".

Then choose **Audio device** in **Meeting audio**, pick that device (BlackHole 2ch, CABLE Output or the monitor) and press **Listen to meeting**.

Each card can be collapsed, copied, deleted or continued in Terminal with **Go deeper**. The arrow on each session downloads a Markdown summary with its questions and answers.

## Token spend

Listening and transcribing spend no tokens. Each detected question, however, is a full query to the agent, of tens of thousands of tokens, even if it is a conversational question that has nothing to do with the project. The total of each session appears in the session list. Stop listening when the meeting is not about the project.

## If something fails

- **The panel says local Whisper is not available yet:** `whisper-cpp` is missing or the file `ggml-small.bin` is not in the `models` subfolder of the data folder (on macOS, `~/Library/Application Support/MeetInTune/models/`). The panel says so under **Transcription**, with the steps for your system.
- **The panel says "Access key needed":** that browser does not have the key yet. It happens in another browser, in a private window and after clearing the site's data. Copy into it the most recent link that Terminal shows: after each use Terminal prints a new one under "Link for another browser". A private window forgets the key when it closes.
- **Port 8767 is in use:** open the panel on another port, for example `python3 assistant.py --profile --open --port 8770`.
- **A query error on every card:** the agent is not signed in or its version is old. Try it in Terminal inside the context folder.
- **It does not detect the questions:** open the panel with `--log-phrases` and look in Terminal at which phrases it is transcribing.

`README.md` explains the rest of the options: the data folder on each system, the linked conversation, Meeting Transcriber and the tests.
