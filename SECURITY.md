# Security

## Reporting a vulnerability

Do not open a public issue. Use **Security → Report a vulnerability** in this GitHub repository to send a private report. Include the steps to reproduce it and the operating system and its version, the version of Chrome and of the agent you use.

## What Meet Sintonía protects

- **It only listens on your machine.** The panel opens the port on `127.0.0.1`, not on the network.
- **It rejects other sites.** Every request must arrive with the panel's `Host` and every action (`POST`) with its `Origin`, so a web page open in the same browser cannot give orders to the panel or reach it through DNS rebinding.
- **It cannot be embedded and cannot load foreign code.** Responses carry a content policy (`Content-Security-Policy`) that only allows the panel's own files and forbids showing it inside another page.
- **Secrets are not shown, unless you allow it.** By default there are three barriers: (1) the instructions forbid the agent from writing the value of a key, token or password; (2) Claude Code is denied opening and searching inside secret files in the folder (`.env`, `.env.*`, `*.pem`, `*.key`, `credentials*`, `secrets*`, SSH keys, `.aws/`, `.netrc`, `.npmrc`, `.pypirc`, key stores); (3) before showing or saving an answer, the panel redacts as `[hidden]` anything with the format of a credential. Barrier 2 exists today only in Claude Code; the other agents depend on 1 and 3, which are heuristics.
- **Codex only reads the context folder.** Its read-only mode prevents writing but lets it read the whole disk, so each query uses its own permissions profile: it denies your home folder, the temporary folders, other disks and what is shared between accounts, except the context folder, and, without the session permission, the secret files. The rest of the system (`/etc`, programs) stays readable: Codex needs it to search. The query ignores your `~/.codex/config.toml` (a `sandbox_mode` there would override the profile, and its MCP servers ask for approvals nobody can give); the model is chosen with `--codex-model`.
- **Symbolic links do not take the agent out of the folder.** Claude Code, Copilot and Antigravity do not follow them outwards. OpenCode would, so before each query the panel checks the folder and, if there is a link that points outside, it does not query and warns you.
- **Your whole home folder, the disk and the settings and key folders** (`~/.ssh`, `~/Library`, `/etc`…) **are not accepted as context** without express permission.
- **Permissions are granted per session, not imposed.** The three previous restrictions can be lifted in "Session permissions" (Secret files, Links that leave the folder, Broad folder). They are off by default, they are saved with the session and, when a query runs into one, the panel says which one to turn on. Turn them on only if you know who sees your screen and what is in the folder.
- **Other pages cannot read or download data from the panel.** In addition to `Host` and `Origin`, reads of `/api/` are rejected when the browser declares that they come from another site (`Sec-Fetch-Site`). The panel also sends `Permissions-Policy` (microphone and tab capture only), `Cross-Origin-Opener-Policy` and `object-src 'none'`, on its error pages too.
- **Neither can other programs on the machine.** Every call to `/api/` carries an access key that the panel creates the first time and saves for your user only (`access-key`, in the data folder). The link the panel shows on startup does not carry the key, but a single-use code that the browser exchanges for it; this way, only a spent code remains in the history. The browser keeps the key: afterwards the address alone is enough. A session's summary is downloaded with the key in a header, not in the address. Without it, a program from another account on the machine cannot read the sessions or give orders to the panel. If the key leaks, delete that file and restart the panel.
- **No third-party dependencies.** The server uses only the Python standard library and the panel loads nothing from the internet: fonts and logos are served from the project itself.
- **The web is optional and off by default.** Only when the session chooses "Folder and web" or "Web only" does Claude Code also receive its search tool (`WebSearch`). It never receives `WebFetch`: it cannot open an address built with content from the folder, which is the usual way to take data out with a malicious page. The instructions forbid it from copying file content into searches, but that is an instruction and not a technical barrier: for a confidential project use "Folder only". In "Web only" the agent has no file tools and works in an empty folder.
- **The audio does not leave the machine.** Whisper and Parakeet transcribe locally and each temporary audio file is deleted after it is transcribed.
- **The agent answers in read-only mode.** Claude Code receives only the `Read`, `Glob` and `Grep` tools without asking for permissions; Codex runs with a read-only profile that denies your home folder, the temporary folders and other disks except the context folder; Antigravity receives on each query rules that deny writing, running commands, using MCP and opening the web, and runs outside its automatic mode so that it does not read outside the context folder; Copilot receives rules that deny the terminal, writing, memory and the web; OpenCode uses a temporary copy of its configuration with rules and policies that deny editing, running, opening the web and reading outside the folder, and does not load the `opencode.json` or the plugins in `.opencode/` that the context folder brings: OpenCode would run them on startup. None of these rules changes the agent's configuration on your machine. A linked conversation is queried on a copy.
- **Sessions are saved for your user only**, in `sessions.json` inside the data folder (`~/Library/Application Support/Sintonia` on macOS, `~/.local/share/Sintonia` on Linux, `%LOCALAPPDATA%\Sintonia` on Windows). On macOS and Linux the folder is left with `700` permissions; on Windows it is protected by the permissions of the user profile.
- **On Windows only `.exe` programs are run.** A `.cmd` or `.bat` shim goes through `cmd.exe`, which would interpret the text of the question again; that is why the panel does not use agents installed with `npm` on Windows.
- **Windows directory junctions count as links** that leave the folder, with Python 3.12 or later; with earlier versions they are not detected.

## What you should keep in mind

- **What is said in the meeting reaches the agent.** Any participant can ask a question that the agent will answer by reading the context folder. Choose as context a folder that has no secrets (keys, `.env`, customer data) and do not share the panel's screen if the answers may cite private code.
- **The detected questions are sent to the agent's provider** (Anthropic, OpenAI, Google, GitHub or the provider you have configured in OpenCode) together with what the agent reads from the folder. The audio and the rest of the transcript are not sent.
- **Go deeper opens the agent with its tools and with your configuration**, as if you opened it yourself in that folder: it also loads the project's configuration and plugins. The first message contains text transcribed from the meeting, so Claude Code opens asking for approval for each action and Codex in read-only mode and with approval, even if your configuration says otherwise; inside the conversation you can change it. Antigravity, Copilot and OpenCode open with the mode you have configured: read it before approving anything, and do not use Go deeper with them in automatic mode if you do not trust the meeting.
- **The Markdown summary and `sessions.json` contain the questions and answers** in plain text. Treat them as meeting notes.

## Verify what you download

The panel's guides download models and a program from Hugging Face and GitHub. Check their hash with `shasum -a 256 <file>` before using them. These are the hashes of the files this version was tested with:

| File | SHA-256 |
|---|---|
| `ggml-small.bin` | `1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b` |
| `ggml-large-v3-turbo-q5_0.bin` | `394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2` |
| `ggml-silero-v5.1.2.bin` | `29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf` |
| Parakeet v3 `encoder.int8.onnx` | `269c3819b33395c9a85b68afa6378d76cb52ccb2f38cb9e657285c23e0a1ebe8` |
| Parakeet v3 `decoder.int8.onnx` | `0222a86147299d4dee90edf95b6d13827edb42ad8b7c9cf0b2582f030937c0b5` |
| Parakeet v3 `joiner.int8.onnx` | `cbd02f3696e9944970111fb439d9c3fd365a80374565f13f2b9c7007d253fc98` |
| sherpa-onnx 2.0.4 `bin/sherpa-onnx-offline` (macOS arm64) | `2a7b3d23f79fb27260150afdaac03b8ed0675c3e49943fdcc9ab9e82efc2dc2e` |

Install the agents only from their official sources (the ones each guide links to) and keep them up to date: the read-only mode depends on options of each CLI, which can change between versions.

## Known limits

- The protections were tested with real agents on macOS. On Linux and Windows the automated tests run, but the Codex permissions profile, the isolated OpenCode configuration and the rules of each agent have not been tested with the real agents of those systems.
- The read-only and secrets rules were tested with Claude Code 2.1, Codex CLI 0.177, Copilot CLI 1.0, OpenCode 2.5 and Antigravity CLI 1.5. Another version may behave differently.
- Codex sometimes answers "no evidence" without searching: in the tests it answered correctly 3 of 4 questions whose answer was in the folder.
- Antigravity was the least consistent: on the same question with its answer in the folder it answered 3 of 7 times and took between 22 and 63 s. Its free quota runs out soon; when that happens, the card says so.
- Secret redaction recognizes common formats; a password without digits said in a sentence, a value after a generic name such as `key` or a custom format can get through. In Antigravity, Copilot and OpenCode it is the only technical barrier: Claude Code and Codex are also denied the secret files.
- The panel does not encrypt `sessions.json`: it is protected by your user's file permission and by the system's disk encryption (FileVault, LUKS or BitLocker).
- The access key stops other accounts on the machine, not a program that runs as your user: that one can read the key file just like `sessions.json`.
- The entry link appears in the terminal and is valid until someone uses it: do not share that window on screen. On Linux, `--open` passes the link to the browser as an argument, which other accounts on the machine can see for an instant.
- Codex does not read your home folder, the temporary folders, other disks or what is shared between accounts, except the context folder. It can read the rest of the system (`/etc`, installed programs): it needs it to search.
- With `--auto-capture`, the panel only sends the Meeting Transcriber key if whoever is listening on its port is a program of your user.
- A hard link (not symbolic) to a file outside is not detected as a link that leaves the folder. A cloned repository cannot bring them: only someone with access to your machine and to the file creates them.
- Antigravity, Copilot and OpenCode receive the question as a program argument: while the query lasts, another account on the machine can see it in the process list.
