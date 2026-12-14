# Daftar · دفتر

**Daftar** (Persian for *notebook*) is a local voice diary and project-changelog agent. You speak a note in English, Farsi, or both. Daftar transcribes it on your own GPU, cleans it up with a local language model, and files it as a diary entry, a project update, or a command. When a project reaches a new version, it compiles release notes from your voice updates and keeps a `CHANGELOG.md` for you.

Nothing leaves your computer. The audio, transcripts, notes and generated Markdown all stay in a folder you choose.

![Daftar recorder page](docs/screenshots/01-recorder.png)

---

## Contents

1. [What it does](#what-it-does)
2. [How it works](#how-it-works)
3. [Requirements](#requirements)
4. [Installation (Windows 11 + WSL2 + NVIDIA GPU)](#installation-windows-11--wsl2--nvidia-gpu)
5. [First run](#first-run)
6. [Using the web recorder](#using-the-web-recorder)
7. [Command line reference](#command-line-reference)
8. [Projects and release notes](#projects-and-release-notes)
9. [Word (.docx) copies](#word-docx-copies)
10. [Insights and diary summaries](#insights-and-diary-summaries)
11. [Configuration reference](#configuration-reference)
12. [Your data folder](#your-data-folder)
13. [Privacy and network exposure](#privacy-and-network-exposure)
14. [Troubleshooting](#troubleshooting)
15. [Development and tests](#development-and-tests)
16. [Code map](#code-map)
17. [Known limitations](#known-limitations)
18. [License](#license)

---

## What it does

| You do | Daftar does |
|---|---|
| Press **Record**, talk for a minute | Saves the original audio first, then transcribes it with Whisper large-v3 on the GPU. |
| Speak a diary reflection | Cleans the transcript, gives it a title, tags and summary, and appends it to that day's Markdown page. |
| Speak a project update ("Project Alpha, version 2.1, I added a heartbeat and fixed the display…") | Splits it into change-log items (`added`, `changed`, `fixed`, `removed`, `issue`, `test`, `todo`, `decision`, `note`), tags the version and component, and saves it under the project. |
| Speak a command ("prepare the release notes for Project Alpha 2.1") | Runs that task: writes the release notes and updates the changelog. |
| Ask for a release | Collects every voice update for that version (plus unreleased notes), writes `releases/<version>.md`, and rebuilds `CHANGELOG.md`. |
| Ask for a diary summary | Writes a summary of a date range, in English or Farsi. |
| Turn off the LLM for a while | The raw transcript is still saved. Run `daftar reprocess --pending` later to file it. |

Key features:

- **Bilingual.** Whisper re-detects the language for every segment, so you can switch between English and Farsi mid-sentence. The cleaning step keeps each sentence in its own language and never translates. Technical terms stay in Latin script.
- **Farsi-aware output.** Persian text is punctuated correctly, with half-spaces (ZWNJ) kept, and Farsi diary entries are set right-to-left in Markdown and Word.
- **Project aliases.** Short names, spoken variants and local spellings map to one canonical project.
- **Vocabulary hints.** Words such as part numbers, product names and jargon are passed to Whisper so they are spelled correctly.
- **Plain files.** Each note is stored as JSON (the source of truth) and rendered as Markdown you can open in Explorer, VS Code or Obsidian.
- **Accessible web UI.** Labelled controls, keyboard navigation, visible focus, live status messages, and reduced-motion support.

---

## How it works

```
 voice (browser mic / uploaded file / CLI)  or  typed text
                  │
                  ▼
 1. Save the audio to disk             (audio/YYYY/MM/<id>.webm)   ← safe before anything else runs
                  │
                  ▼
 2. Transcribe on the GPU              faster-whisper · large-v3 · CUDA float16 · VAD on
                  │                    (language re-detected per segment; vocabulary hints)
                  ▼
 3. Clean the transcript               local LLM (Ollama or OpenAI-compatible)
                  │                    punctuation, Farsi half-spaces, removes fillers, never translates
                  ▼
 4. Analyse and file                   local LLM returns JSON: kind, project, version,
                  │                    component, title, summary, tags, change items
                  ▼
     ┌────────────┼──────────────────────────┐
     ▼            ▼                          ▼
  diary       project update              command
  (day page)  (note + project log)        (release notes / summary)
     │            │                          │
     └────────────┴──────────────┬───────────┘
                                 ▼
 5. Save entries/YYYY/MM/<id>.json (source of truth) and regenerate the Markdown views
                                 │
                                 ▼
 6. Optional: Word (.docx) copy next to each Markdown file
```

Processing happens in order on one background worker, so a long transcription never runs alongside another GPU job. If a step fails, the entry keeps its status, so nothing is lost:

| Status | Meaning |
|---|---|
| `documented` | Transcribed, cleaned and filed. |
| `transcribed_only` | The LLM was unavailable. The raw transcript is kept and can be filed later with `reprocess`. |
| `stt_failed` | Transcription failed. The audio is still saved. |
| `empty` | No speech was detected. |
| `command_done` / `command_failed` | A command note ran (or failed). |

---

## Requirements

**Hardware and OS**

- An **NVIDIA GPU** with enough VRAM. Roughly **4 GB** for Whisper large-v3 in float16, plus about **17–20 GB** for a 27-billion-parameter model at Q4 quantization. A 32 GB card runs both at once. Smaller models work with less VRAM, with lower quality.
- **Windows 11 with WSL2 (Ubuntu)** is the path this guide covers. Plain Linux works with the same commands.
- Recent NVIDIA driver on Windows. Blackwell cards (RTX 50-series) need CTranslate2 4.5 or newer, which the project installs by default.

**Software**

| Tool | Why | Install |
|---|---|---|
| WSL2 + Ubuntu | Runs the Python app with CUDA | `wsl --install -d Ubuntu` in an admin PowerShell, then restart |
| `uv` | Python and dependency manager | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| `ffmpeg` | Decodes phone recordings (m4a, mp3, webm…) | `sudo apt install -y ffmpeg` |
| Ollama | Runs the local LLM | Install **Ollama for Windows** from ollama.com (the GPU is used automatically) |
| A chat model | Cleans and files your notes | `ollama pull qwen3.6:27b` (or any model you prefer; set it in `config.toml`) |
| Google Chrome or Edge | The recorder page | Any modern browser works for the page. The Playwright tests use Chrome. |

---

## Installation (Windows 11 + WSL2 + NVIDIA GPU)

Follow the steps in order. Each step has a check so you know it worked.

### Step 1: Install the NVIDIA driver and WSL2

1. Install the latest **NVIDIA Game Ready or Studio driver** on Windows.
2. Open **PowerShell as administrator** and run:
   ```powershell
   wsl --install -d Ubuntu
   ```
   Restart when asked, then finish creating your Linux user.
3. **Check:** open the Ubuntu terminal and run `nvidia-smi`. It should show your GPU and driver version. If it does not, update the Windows driver and run `wsl --shutdown` in PowerShell.

### Step 2: Install Ollama and the language model (on Windows)

1. Download and install **Ollama for Windows** from <https://ollama.com>.
2. In PowerShell (or the Ubuntu terminal) pull the model:
   ```powershell
   ollama pull qwen3.6:27b
   ```
   The download is large (about 17 GB). Any other chat model works. Change `model` in `config.toml` to match.
3. **Check:** `ollama list` shows the model.

### Step 3: Install `uv` and `ffmpeg` (in Ubuntu / WSL)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
source ~/.local/bin/env          # or open a new terminal
sudo apt-get update && sudo apt-get install -y ffmpeg
```

**Check:** `uv --version` and `ffmpeg -version` both print a version.

### Step 4: Get the code and install the Python environment

Keep the project on the Linux file system (for example `~/projects`). It is much faster than `/mnt/c`.

```bash
mkdir -p ~/projects && cd ~/projects
git clone https://github.com/emadroshandel/Daftar.git daftar     # replace <owner> with the repository owner
cd daftar
bash scripts/install_wsl.sh
```

`install_wsl.sh` does the following:

1. Installs `ffmpeg` if it is missing.
2. Runs `uv sync --extra gpu --extra dev`, which installs the app with the GPU speech engine and the test tools.
3. Copies `config.example.toml` to `config.toml` (only if you do not already have one).
4. Shows your GPU with `nvidia-smi`.
5. Pulls the LLM with Ollama if Ollama is available inside WSL.
6. Downloads the **Whisper large-v3** model (about 3 GB, first time only) and loads it on the GPU.
7. Runs `daftar check`.

**Check:** the last line says *Done. Start with: uv run daftar serve*.

> No internet inside WSL? You can still run the steps manually: `uv sync --extra gpu --extra dev`, then `cp config.example.toml config.toml`.

### Step 5: Check the setup

```bash
uv run daftar check
```

Expected output, in summary:

- `CUDA device` shows your GPU.
- The Whisper engine reports `faster-whisper` ready.
- `Ollama up. Model 'qwen3.6:27b' found`.

If the LLM line says *NOT found*, run `ollama pull <model>`. If it says *not reachable*, see [Troubleshooting](#troubleshooting).

### Step 6 (optional): Start Daftar with a double-click

Copy `scripts/Daftar.bat` to your Windows desktop and edit the first lines if your distribution or folder name differ:

```bat
set DISTRO=Ubuntu
set PROJECT=~/projects/daftar
```

Double-click it. It starts the server inside WSL, waits 20 seconds, and opens the recorder in your browser.

---

## First run

Start the server:

```bash
cd ~/projects/daftar
bash scripts/run.sh serve --warmup
```

- `run.sh` adds the NVIDIA libraries to the library path (use it instead of `uv run daftar` on WSL).
- `--warmup` loads Whisper into VRAM at start-up, so the first recording is not slow.
- Open **<http://localhost:8765>** in your Windows browser.

The page shows **Connected · large-v3 + qwen3.6:27b** in the top right. Press **Record**, say a short sentence such as *"Diary. Today was a quiet day, I read for an hour."* and press **Stop**. A note card appears with the title, tags and the cleaned text.

![Result of a saved project note](docs/screenshots/02-project-note-result.png)

*The screenshots show sample data and fake speech and LLM engines. They illustrate the interface, not real transcription quality.*

---

## Using the web recorder

![Recorder page](docs/screenshots/01-recorder.png)

**Recording panel**

| Control | What it does |
|---|---|
| **Type** | *Auto* lets the model decide between diary, project and command. *Diary* or *Project* forces the choice. |
| **Language** | *Auto / mixed* detects English, Farsi, or a mix. Choose *English* or *Farsi* to force a language. |
| **Project** (optional) | Forces the project. Type a name or an alias. The field suggests your known projects. |
| **Version** (optional) | Forces the version, for example `2.1` or `Rev B`. |
| **Record** | Press once to start, press again to stop. Space or Enter also work. |
| **Choose File** | Uploads an audio file (m4a, mp3, wav, ogg, webm). Good for phone voice memos. |
| **Type a note** | Type diary text, a project update or a command, then **Save note**. |
| **Also save a Word copy (.docx)** | Creates a `.docx` next to the Markdown file. The choice is remembered. |

**Recent tab**

Lists your latest entries with their type, project and version, so you can check that a note was filed where you expected.

**Example phrases**

- *"Diary. Today the meeting went well; they want a demo in January."* → diary page.
- *"Project Alpha, version 2.1. I added a CAN heartbeat every five hundred milliseconds, fixed the e-paper ghosting on cold start, still need to test at minus twenty."* → project note with `added`, `fixed` and `todo` items, tagged `2.1`.
- *"برای پروژه آلفا، نسخه ۲.۱، تغذیه رو به USB-C تغییر دادم"* → project note. The version is normalised to `2.1`.
- *"Prepare the release notes for Project Alpha 2.1 in English."* → writes `releases/2.1.md` and updates `CHANGELOG.md`.

Mention a project name or alias clearly, and say the version and the change type ("added", "fixed", "still need to test"). Daftar does the rest.

---

## Command line reference

Run commands from the project folder with `uv run daftar …`. Use `bash scripts/run.sh …` instead when you need the GPU libraries on WSL.

| Command | Purpose |
|---|---|
| `daftar serve [--warmup] [--host H] [--port P]` | Start the web recorder (default `http://127.0.0.1:8765`). |
| `daftar add FILE… [--mode auto\|diary\|project] [--project P] [--version V] [--lang en\|fa] [--word]` | Transcribe and file audio files, such as a folder of voice memos. |
| `daftar text "TEXT…" [--mode …] [--project P] [--version V] [--word]` | File a typed note. |
| `daftar release PROJECT [VERSION] [--lang en\|fa] [--dry-run] [--word]` | Compile release notes. `--dry-run` lists the notes that would be used. |
| `daftar summary [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--lang en\|fa] [--word]` | Summarise diary entries (default: the last 7 days). |
| `daftar projects` | List projects, note counts, unreleased notes and releases. |
| `daftar reprocess [IDS…] [--pending]` | Re-run the LLM step for entries, for example after Ollama was offline. `--pending` covers every `transcribed_only` entry. |
| `daftar check` | Show the config file, data folder, GPU and LLM status. |

Global options: `--config PATH` and `-v` for debug logging.

**Examples**

```bash
uv run daftar add ~/voice-memos/*.m4a                          # auto-file a folder of memos
uv run daftar add bench.m4a --mode project --project "Project Alpha" --version 2.2
uv run daftar text "fixed the buck converter layout" --mode project --project PA
uv run daftar release "Project Alpha" 2.1 --dry-run            # preview which notes are used
uv run daftar release "Project Alpha" 2.1 --lang en --word
uv run daftar summary --from 2026-11-01 --to 2026-11-30 --lang fa
uv run daftar projects
uv run daftar reprocess --pending
```

---

## Projects and release notes

Open the **Projects** tab to see each project with its note count, unreleased count, versions and releases.

![Release notes output](docs/screenshots/03-release-notes.png)

**Building release notes** (Projects tab, or `daftar release`):

1. Enter a version, or leave it empty to use all unreleased notes.
2. Choose the language (*Default* uses `release_language` from the config).
3. Click **Build release notes**. The output panel shows the Markdown, with download links for `.md` and, if ticked, `.docx`.

**Which notes are used**

| You ask for | Notes used |
|---|---|
| `release "Project Alpha" 2.1` | Every note tagged `2.1`, plus every untagged note not yet in a release. |
| `release "Project Alpha"` (no version) | Every note not yet released. |

After a release, the notes are marked `released_in: <version>`, so the next release starts clean. The model is told to use only what is in the notes, to group changes under *Added / Changed / Fixed / Removed*, and to keep a later fix in *Fixed* rather than listing a bug twice. It is also told never to invent changes or test results. **Always read the output before you publish it.**

**Versions** are normalised. `v2.1`, `2.1` and `2.1.0` are treated as the same release, and Persian digits are converted to ASCII.

---

## Word (.docx) copies

Tick **Also save a Word copy (.docx)** next to *Save note*, *Build release notes* or *Diary summary*. Daftar writes a `.docx` beside the Markdown file and shows a download link. Farsi paragraphs are set right-to-left. Each checkbox remembers its last setting.

From the command line, add `--word` to `add`, `text`, `release` or `summary`.

---

## Insights and diary summaries

**Insights tab**

- *Notes per day, last 30 days*: diary entries and project updates, per day. Hover over a bar, or focus the chart and use the arrow keys, to read it. *Show as a table* gives the same numbers as a table.
- *Change types for project*: a bar chart of the change types (added, fixed, to do…) recorded for the project you pick.
- A summary line with totals for the period.

![Insights tab](docs/screenshots/04-insights.png)

**Diary summary tab**

Pick a date range and a language, then click **Summarise diary**. The summary is saved to `diary/summaries/<start>_<end>.md`.

---

## Configuration reference

Daftar reads the first file it finds, in this order:

1. The file named in the `DAFTAR_CONFIG` environment variable.
2. `config.toml` in the current folder.
3. `config.toml` next to `pyproject.toml`.
4. `~/.config/daftar/config.toml`.

Copy `config.example.toml` to `config.toml` and edit it. `config.toml` is git-ignored, so your settings and paths stay private. `DAFTAR_DATA_DIR` overrides `data_dir`.

| Section | Key | Default | Meaning |
|---|---|---|---|
| `[paths]` | `data_dir` | `~/daftar-data` | Where audio, entries and Markdown are stored. |
| `[stt]` | `engine` | `faster-whisper` | `faster-whisper` (default) or `transformers` (fallback engine). |
| `[stt]` | `model` | `large-v3` | Whisper model. `large-v3-turbo` is faster but less accurate. |
| `[stt]` | `device` / `compute_type` | `cuda` / `float16` | Use `int8_float16` or `int8` to save VRAM. |
| `[stt]` | `beam_size` | `5` | Decoder beam width. |
| `[stt]` | `vad` | `true` | Voice activity detection. Skips silence and reduces hallucinated text. |
| `[stt]` | `vocabulary` | list | Words Whisper should spell correctly. Add your own product names and jargon. |
| `[llm]` | `backend` | `ollama` | `ollama` or `openai` (llama.cpp server or any OpenAI-compatible endpoint). |
| `[llm]` | `base_url` | `http://localhost:11434` | Ollama default. For llama.cpp use `http://localhost:8080`. |
| `[llm]` | `model` | `qwen3.6:27b` | Model name as your server knows it. |
| `[llm]` | `api_key` | `""` | Only for servers that require a key. |
| `[llm]` | `temperature` | `0.2` | Low values keep the output consistent. |
| `[llm]` | `num_ctx` | `16384` | Context window (Ollama). |
| `[llm]` | `keep_alive` | `15m` | How long Ollama keeps the model in VRAM after a request. Lower it if you run other GPU tools. |
| `[llm]` | `timeout_s` | `600` | Seconds to wait for the LLM. |
| `[output]` | `timezone` | `""` | An IANA zone such as `Europe/London`. Empty uses the system time zone. |
| `[output]` | `release_language` | `en` | Language of release notes: `en` or `fa`. |
| `[output]` | `summary_language` | `same` | `en`, `fa`, or `same` (follow the entries). |
| `[output]` | `diary_translation` | `""` | `en` adds an English translation under Farsi diary entries. |
| `[server]` | `host` / `port` | `127.0.0.1` / `8765` | See [Privacy and network exposure](#privacy-and-network-exposure) before changing `host`. |
| `[[projects]]` | `name`, `aliases` | none | Canonical project names and the spoken or written variants that map to them. |

**Using llama.cpp or another OpenAI-compatible server**

```toml
[llm]
backend = "openai"
base_url = "http://localhost:8080"
model = "your-model-name"
```

**Running on the CPU (untested)** faster-whisper can run without a GPU by setting `device = "cpu"` and `compute_type = "int8"`. Large-v3 will be slow on the CPU. The project is developed and tested on NVIDIA GPUs.

---

## Your data folder

Everything Daftar creates lives under `data_dir`:

```
<data_dir>/
  audio/2026/12/<id>.webm                    ← every original recording (kept for re-processing)
  entries/2026/12/<id>.json                  ← source of truth: raw and clean text, segments, analysis
  diary/2026/12/2026-12-14.md                ← one page per day (Farsi entries are right-to-left)
  diary/summaries/2026-12-07_2026-12-14.md   ← diary summaries
  projects/project-alpha/notes/<id>.md       ← one file per project update, with front matter
  projects/project-alpha/releases/2.1.md     ← compiled release notes
  projects/project-alpha/CHANGELOG.md        ← all releases, newest first (rebuilt on every release)
```

- `entries/` is the source of truth. The Markdown files are generated from it, so edits you make to them are overwritten the next time that entry is re-rendered.
- To keep notes visible in Windows, set `data_dir` to a Windows folder, for example `"/mnt/c/Users/<you>/Documents/Daftar"`. You can then open the Markdown in Explorer, VS Code or Obsidian.
- Back up the whole folder. The `audio/` files are what `reprocess` uses to transcribe again, so keep them.

---

## Privacy and network exposure

- **Local by design.** Speech recognition and the language model both run on your machine. Daftar makes no cloud calls. The only network traffic is between the browser and the server, and between the server and your local Ollama or llama.cpp.
- **No login.** The web interface has no password or accounts. The default `host = "127.0.0.1"` makes it reachable only from the same computer.
- **Do not expose it to a network you do not trust.** If you set `host = "0.0.0.0"` so a phone on your LAN can reach it, anyone on that network can read your notes and record audio. Put it behind a VPN or a private tunnel (for example Tailscale) first.
- **Microphone access.** Browsers allow the microphone only on `localhost` or over HTTPS. From a phone, use **Choose File** to upload a voice memo, or serve the app over HTTPS.
- **Secrets.** `config.toml` can hold an `api_key`. Keep it out of version control; the included `.gitignore` already excludes it.

---

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `nvidia-smi` fails inside WSL | Update the **Windows** NVIDIA driver, then run `wsl --shutdown` in PowerShell and reopen Ubuntu. |
| `no kernel image is available` or a cuDNN error | Your PyTorch or CTranslate2 build does not support the card. Make sure `ctranslate2` is 4.5 or newer (`uv sync --extra gpu` installs it). For the fallback engine, install a CUDA 12.8 build of PyTorch and set `engine = "transformers"`. |
| `Library libcudnn… not found` | Start with `bash scripts/run.sh serve` rather than `uv run daftar serve`. The script adds the NVIDIA libraries. |
| Page says *Daftar server not reachable* | The server is not running, or it is on another port. Start it again and check the address. |
| `LLM not reachable at http://localhost:11434` | Ollama is not running. Start Ollama on Windows (or install and run Ollama inside WSL). If WSL cannot reach the Windows Ollama, set `base_url` to the Windows host address shown by `ip route` (the default gateway). |
| `Model 'qwen3.6:27b' NOT found` | Run `ollama pull qwen3.6:27b`, or change `model` in `config.toml` to a model you have. |
| The note saved as *Unprocessed note* (`transcribed_only`) | The LLM was offline when you recorded. Start Ollama and run `uv run daftar reprocess --pending`. |
| Text is wrong for a part number or name | Add the word to `[stt] vocabulary` and record again, or run `daftar reprocess <id>`. |
| Phrases appear that were never said (for example "Thanks for watching") | Whisper hallucination on silence or noise. Keep `vad = true`, and record closer to the microphone. |
| The recording sounds fine but the transcript is empty | Check the Windows microphone input level and that the browser has microphone permission for `localhost`. |
| First recording takes a long time | The model loads on first use. Start with `--warmup`. |
| Out-of-memory errors | Use `compute_type = "int8_float16"`, a smaller model, or lower `keep_alive` so Ollama releases VRAM. |
| The LLM files a note under the wrong project or type | Set **Type** and **Project** in the recorder, or add an alias to `[[projects]]`. |

Run `uv run daftar -v check` for more detail in the log.

---

## Development and tests

```bash
uv run pytest -q          # pipeline, LLM client and Word export, with fake speech and LLM engines. No GPU needed.
```

The browser test drives the real page with Playwright, a fake microphone and fake engines. It also runs an accessibility audit if you provide `axe.min.js`.

```bash
uv pip install playwright                # browser test only
uv run playwright install chromium       # first time only (or use your installed Chrome)
python tests/e2e_ui.py                   # optional path to axe.min.js as the first argument
```

The tests use sample project names (`Project Alpha`, alias `PA`) and do not need your own data.

---

## Code map

```
daftar/
  cli.py          command line (serve, add, text, release, summary, projects, reprocess, check)
  server.py       FastAPI app: recorder page, JSON API, background job queue, file downloads
  agent.py        the pipeline: intake → transcription → cleaning → analysis → filing → releases
  stt.py          speech-to-text engines (faster-whisper, transformers fallback), GPU checks
  llm.py          client for Ollama or any OpenAI-compatible server (JSON output with retry)
  prompts.py      cleaning, analysis, release, summary and translation prompts and JSON schemas
  store.py        file layout, JSON entries, Markdown rendering, changelog and release files
  export.py       Markdown → Word (.docx) conversion, right-to-left Farsi paragraphs
  config.py       TOML configuration with defaults
  web/            index.html, styles.css, app.js (UI), orb.js (voice orb), charts.js (D3 insights)
  web/vendor/     three.js and D3, stored locally so the page works offline
scripts/
  install_wsl.sh  one-shot setup inside WSL2
  run.sh          starts the server with the NVIDIA libraries on the path
  Daftar.bat      Windows double-click launcher
tests/            pytest suite and the Playwright browser test
```

---

## Known limitations

- **Requires an NVIDIA GPU** for the default setup. The launcher scripts are written for WSL2 on Windows.
- **No authentication.** Keep the server on `127.0.0.1` unless you put it behind a private network or VPN.
- **The model makes mistakes.** It can file a note under the wrong project or type, and it can phrase a change log loosely. Check Markdown and release notes before you publish them. Use the **Type** and **Project** fields to force the outcome when it matters.
- **Transcription is not perfect.** Background noise, overlapping speech and unusual names reduce accuracy. Vocabulary hints help.
- **Release notes come from your notes only.** Daftar does not read your git history, issue tracker or test results. Its prompt forbids inventing them, but you still need to review the output.
- **Single worker.** Jobs run one at a time in the order they were submitted, so a long recording delays the next one.

---

## License

GNU General Public License v3.0 (GPL-3.0). See [LICENSE](LICENSE).

Third-party components: three.js and D3 are included in `daftar/web/vendor/`, with their notices in `daftar/web/vendor/THIRD_PARTY_NOTICES.md`.
