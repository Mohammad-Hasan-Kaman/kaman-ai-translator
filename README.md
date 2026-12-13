![Kaman AI Translator v3.4.3 – مترجم هوشمند کتاب](assets/translator-banner.jpg)

### 🌐 Telegram: [@mohaka_programmer](https://t.me/mohaka_programmer)

[![Telegram](https://img.shields.io/badge/Telegram-%40mohaka__programmer-2CA5E0?logo=telegram&logoColor=white)](https://t.me/mohaka_programmer)
### 🔗 Website: [mhkaman.com](https://mhkaman.com/en/projects/kaman-ai-translator/) · 📖 Docs: [Project Wiki](https://github.com/Mohammad-Hasan-Kaman/kaman-ai-translator/wiki)

---

<div dir="ltr">

# Kaman AI Translator

**A Persian-first desktop studio that turns PDF & EPUB books into fluent, academic translations between English, Persian and Arabic — one page or an entire book, with a quality pipeline built for real, long documents.**

<p align="center">
  <img src="icon.png" width="128" alt="Kaman AI Translator icon">
</p>

<p align="center">
  <a href="../../releases/latest"><img src="https://img.shields.io/github/v/release/Mohammad-Hasan-Kaman/kaman-ai-translator?label=release&color=blue" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/platform-Windows-0078D6?logo=windows" alt="Windows">
  <img src="https://img.shields.io/badge/python-3.11%2B-orange?logo=python" alt="Python">
  <img src="https://img.shields.io/badge/UI-PyQt6%20·%20FA%2FEN-3b82f6" alt="UI: PyQt6, Persian/English">
  <img src="https://img.shields.io/badge/tests-488%20offline%20checks-brightgreen" alt="488 offline tests">
  <img src="https://img.shields.io/badge/license-GPL--3.0-green" alt="GPL-3.0 License">
</p>

---

## Table of contents

- [Why](#why)
- [Features](#features)
  - [Whole-book automation](#1-whole-book-automation)
  - [Quality engine](#2-quality-engine)
  - [Engines & providers](#3-engines--providers)
  - [Security](#4-security)
  - [Interface](#5-interface)
  - [Save & export](#6-save--export)
- [How it works](#how-it-works)
- [Privacy & data](#privacy--data)
- [Secure connection](#secure-connection)
- [Install](#install)
- [Quick start](#quick-start)
- [Settings reference](#settings-reference)
- [Building the Windows executable](#building-the-windows-executable)
- [Testing](#testing)
- [Project structure](#project-structure)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)

---

## Why

Translating a 300-page book with a chat window does not work: context windows are limited, quality drifts from chapter to chapter, headers get translated as content, and one crash loses everything. **Kaman AI Translator** was built around exactly those failure modes:

| Problem with naive AI translation | What this app does |
|---|---|
| The model truncates or summarizes long input | Paragraph-level smart chunking with a rolling context tail — every chunk is translated **completely** |
| Chapter headers & page numbers become translated garbage | Per-book detection of repeated headers/footers/page numbers — they never reach the model |
| The same label is translated five different ways | A per-book **structure template** (headings + recurring labels) is injected into every prompt |
| One wrong API call loses an hour of work | Every finished page is saved instantly; resume works across restarts and updates |
| You cannot pause, check, or correct anything | Pause/Resume/Cancel, a live view of the page being translated, and a per-page **“Reviewed ✓”** human approval mark |
| The key sits in the source code | In-app settings with the key encrypted by **Windows DPAPI** — never in code, never in plain text |

---

## Features

### 1. Whole-book automation

- **Batch translation** of an entire book or any page range — press once and walk away.
- **Resume vs. restart:** when saved pages exist, the dialog asks whether to continue from the first unfinished page or re-translate the whole book from scratch.
- **Pause / Resume / Cancel** with instant state save; after a quota stop, “Resume” continues from the same page.
- **Live page following:** the app displays the page currently being translated (image or extracted text) while **page navigation stays fully unlocked**; if you browse manually, auto-following steps aside.
- **Settings remain editable while paused** (and after a quota stop) — a new key, model or endpoint applies from the very next page.
- Optional **request delay** between calls for rate-limited providers.
- **Scanned pages** are not skipped: they are translated through image-based OCR.
- **Truly blank pages are skipped for free:** a page left with no text after cleaning (e.g. a chapter separator with only a header or page number) and with no embedded image is never sent as a paid image-translation request.

### 2. Quality engine

- **Smart chunking** splits at paragraph boundaries (never mid-sentence) with a configurable character budget.
- **Rolling context tail:** each chunk carries the end of the previous translation, so terminology and flow stay consistent across a whole chapter.
- **Book-specific structure template:**
  - font hierarchy, chapter headings and **recurring section labels** (“Did you know?”, “Activities”, …) are detected **per book** (free, local analysis),
  - injected into every prompt so each label is translated **the same way on every page**,
  - editable manually in *Settings → Template editor*,
  - optional **AI deep pass** (one extra request that reads the table of contents).
- **High-accuracy reading:**
  - repeated running headers / page numbers are excluded from the model input,
  - hyphen-broken words are rejoined (`exam-` + `ple` → `example`),
  - list numbers and mid-text formulas are protected.
- **Completeness-enforcing prompts:** no omissions, no summaries; paragraph structure, numbers, equations and citation markers (`[12]`) are preserved; one consistent term per concept.
- **Automatic QC review loop** (optional): each translation is compared against the source; meaning drift and omissions are flagged and corrected (doubles API usage).
- **JSON-safety:** raw-JSON model replies are detected, unwrapped and cleaned — you never see JSON garbage in the output.
- **Three languages, every direction:** English, Persian and Arabic in any pairing, with a dedicated language bar; the direction is remembered across sessions.

### 3. Engines & providers

- **Google Gemini** (official SDK), **Anthropic Claude** (native Messages API), or **any OpenAI-compatible endpoint** — Ollama / LM Studio / llama.cpp locally, or cloud aggregators.
- **Per-engine memory:** each engine keeps its own base URL, API key and model — switching engines never leaks one engine's values into the other, and switching back restores yours.
- Built-in **Test connection** with a clear success/failure report; for OpenAI-compatible servers it also verifies structured (JSON) output and warns about small local context windows.
- **Claude cost estimate:** Claude is a paid API, so before a long translation starts with the Anthropic engine the app shows a rough token and USD estimate (from Anthropic's published per-token prices) and asks for confirmation when the estimate reaches $1 or more. Small translations start without the prompt, and the choice is never blocked.
- **Anthropic Base URL:** the Anthropic engine offers a server choice in Settings: "Anthropic (default)" for the direct endpoint, or "Custom Base URL" for an Anthropic-compatible gateway if you do not want to call Anthropic directly. The address field is editable only when Custom is selected.
- Automatic **retry** on transient failures and quota detection with a safe pause.

> **A note on output quality.** This app sends your text to the provider and model **you** configure, and returns what that model produces. Translation quality, completeness and accuracy therefore depend on the provider and model you choose, on their current load, and on your plan's limits: an overloaded, rate-limited or entry-level model can produce weaker, incomplete or occasionally incorrect output, and when the selected model is unavailable a fallback model may answer in its place - the **Test connection** report tells you which model actually responded. If a translation looks off, check the provider and model first, or switch to a stronger model, and always review important translations before relying on them. This is a property of the AI service you connect to, not of the app itself.

### Local servers (Ollama / LM Studio)

The translator also works fully offline against a local OpenAI-compatible server. Start the server first, then use these values in **Settings**:

| Setting | Ollama | LM Studio |
|---|---|---|
| Engine | OpenAI-compatible | OpenAI-compatible |
| Base URL | `http://localhost:11434/v1` | `http://localhost:1234/v1` |
| API Key | `ollama` (placeholder) | `lm-studio` (placeholder) |
| Model | A model you pulled, e.g. `llama3.1`; leave blank to discover the first model advertised by the server | The loaded model's id; leave blank to discover the first model advertised by the server |

- **LM Studio:** load a model, then start the server from the **Developer** tab before connecting.
- **The API key is a placeholder for these two servers.** By default, Ollama and LM Studio do not authenticate local requests, so the key is never checked — it only has to be non-empty, because the OpenAI client requires one.
- **This is not universal.** Some local servers and gateways enforce their own API key when authentication is enabled on them (for example 9Router, or vLLM started with `--api-key`). With those, enter the real key the server issued instead of a placeholder.
- **Raise the context window (Ollama).** Ollama allocates a small context by default (4,096 tokens on machines with less than 24 GiB of VRAM), and long prompts are truncated silently — a book chunk plus its context tail easily overflows it, which surfaces as invalid-JSON translation errors. The OpenAI-compatible API has no context-size field, so raise it on the Ollama side: set `OLLAMA_CONTEXT_LENGTH=16384` before starting the server, or bake it into a custom model with a Modelfile (`FROM <model>` plus `PARAMETER num_ctx 16384`, then `ollama create <name> -f Modelfile`) and use that model name in Settings.

Press **Test connection** after entering the values; a success report means the local model is reachable and ready.

#### Automatic model selection

An explicitly entered **Model** always wins and skips discovery. With Model blank,
the app selects the first catalog entry that explicitly advertises chat support:
`capabilities: {"chat": true}`, `capabilities: ["chat", ...]`, or
`supported_endpoints: ["/v1/chat/completions", ...]` (also accepts
`"/chat/completions"`). `capabilities.chat: false` prevents automatic selection.
These are optional server metadata conventions, not required OpenAI fields.
Entries may use `id` or `name`, in the existing `data` or `models` list.

If the catalog carries capability metadata but has no known chat-capable entry,
or contains only embedding/speech/image models, discovery stops with an actionable
message. Enter the exact chat model ID in **Settings -> Model**, then use
**Test connection**.

If the catalog carries no capability metadata at all — the norm for local servers
such as Ollama and LM Studio — discovery keeps the historical behavior and selects
the first advertised model, so local setups keep working with Model left blank.
The app never guesses capability from a model name and never probes models by
sending translation text. Chat metadata does not guarantee JSON output,
translation quality, or vision support; Test connection still checks the
selected model's structured output separately.

### 4. Security

- The API key is entered once, masked in the UI, and stored **encrypted with Windows DPAPI** (tied to your Windows account).
- The key never appears in the source code, in the repository, in releases, or in logs.
- No telemetry, no update-checkers, no background network activity beyond the provider **you** configured.

### 5. Interface

- **Bilingual UI (Persian / English)** with automatic RTL/LTR layout — every dialog, menu and alignment follows the chosen language.
- Themes: **System / Dark / Light**.
- Clear control states: the **Copy** button is blue when the page is ready and gray otherwise; every action carries a tooltip explaining when to use it.
- Progress percentage follows RTL (fills from the right, number on the right).
- Live statistics: translated pages vs. reviewed pages of the current book.

<p align="center">
  <img src="assets/screenshot-main-dark.png" width="49%" alt="Main window, dark theme (Persian UI)">
  <img src="assets/screenshot-main-light.png" width="49%" alt="Main window, light theme (Persian UI)">
</p>
<p align="center">
  <img src="assets/screenshot-settings.png" width="60%" alt="Settings dialog (Persian UI)">
</p>

### 6. Save & export

- Per-page auto-save to a per-file job store (resume-safe across restarts and app updates).
- Export the current page as **TXT**, the whole book as **Markdown**, or a complete **HTML book with page images** (direction follows the target language) — open it in any browser and use *Print → Save as PDF* for a finished PDF.
- Per-page **“Reviewed ✓”** human-approval checkbox that feeds the statistics and your final quality check.

---

## How it works

```
PDF / EPUB page
   │  extraction — reading order, de-hyphenation, header/footer removal
   ▼
smart chunking (paragraph boundaries, configurable budget)
   │  per chunk: prompt = source text
   │             + rolling context tail      (consistency)
   │             + book structure template   (headings & recurring labels)
   │             + completeness rules        (never omit / never summarize)
   ▼
provider (Gemini, Anthropic Claude, or any OpenAI-compatible server)
   │  JSON-safe parsing with raw-JSON fallback
   ▼
optional QC pass — translation compared against the source & corrected
   │
   ▼
per-page save (resume-safe job store)  →  TXT / Markdown / HTML export
```

The UI runs on `QThread` workers — translation, structure analysis and exports never freeze the window.

---

## Privacy & data

- Everything lives **only on your PC**, under `%APPDATA%\kaman-ai-translator\`:
  - `config.json` — settings + the API key **encrypted with Windows DPAPI**,
  - `jobs\<hash>.json` — your translations and review marks, one file per book (keyed by the file path),
  - `encrypt_fallback.log` — only written if DPAPI is ever unavailable: timestamp plus the error message, **never any secret** (the key then falls back to clearly-labelled base64 storage so the app keeps working).
- The in-app **Settings** dialog shows this exact folder (copyable) and has an **“open folder” button**, so nothing is ever hidden from you.
- The only network traffic is from your computer **to the provider you configured**.
- Nothing personal is embedded in the source code, the releases or the executable — verified before every release.

---

## Secure connection

If your provider (Gemini, Claude, or a custom server) is unreachable from your own connection — for example because it is sanctioned or filtered in your country — the app can reach it through a built-in secure tunnel, with **no VPN and no setup**:

- **Automatic (default):** the app first tries your own connection for the current provider and only opens the tunnel when that provider is blocked or rejected there (for example HTTP 403/429). Local servers (Ollama, LM Studio) always stay direct.
- **Always secure:** every provider call goes through the tunnel.
- **Always direct:** the tunnel stays fully off.
- The tunnel is the open-source **Aether** core (WARP-based) bundled untouched beside the app. Routes are tried as a ladder: your own connection first, then a foreign country exit (GB, via Aether's gool mode) re-tested against the same provider, and only then **Psiphon** if that exit does not work either. The app verifies the tunnel per provider — a route only counts when real traffic to that provider passes through it.
- The status line in the header shows the current route in plain words (Direct / Secure connection / Connecting… / Could not connect securely / Offline), with a retry button when the secure route fails. If the tunnel cannot come up, the app falls back to a direct connection and says so — never silently.
- The tunnel runs entirely on your PC as its own process and is stopped when the app closes. It is fully independent from other apps: even if another program on the same computer runs its own tunnel, each keeps its own route, ports, and identity.
- Your own manual proxy (Settings → Gemini proxy) always wins over the tunnel.
- **Get key button (Settings, under the key field):** opens the provider's key page (Google AI Studio for Gemini, the Anthropic console for Claude, or your own saved page address for a custom server) in your browser through the same secure connection, so the page loads without your own VPN. Chrome and Edge open in a separate window with a dedicated, persistent browser profile — your Google sign-in there is kept for next time and is never cleared when the translator closes (clear it from the advanced section if you want). Firefox cannot take the address itself, so the dialog shows the secure-connection address for manual setup instead. The button never saves your settings; after the page opens, paste the key into the key field yourself.

> **What the button does not do:** it only gets the key page to load. Phone verification, account verification, and payment are still yours. Google may ask for a one-time mobile QR check before creating a key, and Anthropic requires phone verification plus a prepaid balance before a key works. The tunnel changes your network path, not your account, so if a provider asks for your country or phone number, give your own correct details.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the Aether (AGPL-3.0) and Psiphon (GPL-3.0) licenses and source links.

---

## Install

### Option A — Windows executable (recommended)

Download `kaman-ai-translator-3.4.3-setup.exe` (the Windows installer) from the [latest release](../../releases/latest) and run it. No Python required.

### Option B — Run from source

```bash
git clone https://github.com/Mohammad-Hasan-Kaman/kaman-ai-translator.git
cd kaman-ai-translator
pip install -r requirements.txt
python translator_app_v3.py
```

---

## Quick start

1. **⚙️ Settings** → pick the engine (Gemini, Anthropic Claude, or OpenAI-compatible), paste your API key, optionally set the model name (blank uses Gemini's default, Claude's default `claude-sonnet-5-5`, or discovers a server model - see **Automatic model selection**), then press **Test connection**.
2. **📂 Open book (PDF / EPUB)** → open your book.
3. **Single page:** *Translate this page* · **Whole book:** *Translate the whole book* and in the dialog:
   - choose the page range,
   - keep *analyze book structure* on (free & local),
   - enable the *QC review loop* for maximum quality (double API cost),
   - set a delay if your provider rate-limits,
   - decide **continue** or **re-translate from scratch** when saved pages exist.
4. While it runs: **⏸ Pause** pauses (Settings becomes editable), **■ Cancel** cancels safely, and the current page follows along automatically.
5. When a page finishes: read it → tick **✓ Reviewed** if approved → **📋 Copy** or export the whole book.

### Getting a Gemini API key

The Gemini engine needs a free Google AI Studio key - no card required:

1. Open [aistudio.google.com](https://aistudio.google.com) and sign in with a Google account.
2. Choose **Get API key** -> **Create API key**, and copy the key.
3. In the app: **Settings -> Gemini**, paste the key, keep the default model (or set your own), and press **Test connection**.

Google AI Studio is available only in supported regions. If the page does not open or reports that the service is unavailable in your region, connect from a supported region first - the app needs the same route every time it calls the Gemini API.

### Getting an Anthropic API key

The Anthropic engine needs an Anthropic API key (a paid API - see the cost estimate in **Settings** before a long translation):

1. Open [console.anthropic.com](https://console.anthropic.com) and sign in.
2. Choose **API keys** -> **Create key**, and copy the key.
3. In the app: **Settings -> Anthropic Claude**, paste the key, keep the default model `claude-sonnet-5-5` (or set your own), and press **Test connection**.

If you do not want to call Anthropic directly, the Anthropic engine also offers a **Custom Base URL** for an Anthropic-compatible gateway: pick it in Settings and enter the gateway address. Before a long Claude translation starts, the app shows a rough cost estimate and asks for confirmation when it reaches $1 or more.

---

## Settings reference

| Setting | Description |
|---|---|
| Engine | Google Gemini, Anthropic Claude, or any OpenAI-compatible server (local or cloud). |
| Base URL | OpenAI-compatible endpoint, an optional Gemini-native API gateway URL for Gemini, or the Anthropic server choice (Anthropic default / Custom Base URL). |
| Gemini proxy | Optional HTTP(S) network proxy for Gemini (for example `http://127.0.0.1:7890`). If blank, the SDK uses the system `HTTPS_PROXY` setting. |
| Secure connection | One switch ("Automatic secure connection", on by default). Advanced: connection mode (Automatic / Always secure / Always direct), Psiphon for a foreign exit, an optional Psiphon exit country (two-letter code, blank means automatic), the secure-connection address (copyable, for manual browser setup), and clearing the secure browser window's sign-ins. See [Secure connection](#secure-connection). |
| Model | Model name, e.g. `gemini-3.8-flash` or a local model id. Leave blank for Gemini's default, or for automatic discovery from an OpenAI-compatible server (see **Automatic model selection**: capability metadata decides when a server sends it; metadata-less local servers keep the first advertised model). |
| API Key | Stored encrypted with Windows DPAPI; masked in the UI. The "Get key" button under it opens the provider's key page through the secure connection (Chrome/Edge: separate window; Firefox: manual address). For a custom server, save its key page address once and the button opens it. |
| App language | Persian or English; interface text and RTL/LTR layout update immediately after saving. |
| Theme | System / Dark / Light. |
| Auto-analyze structure on file open | Free, fully local detection of headings & recurring labels of the opened book. |
| AI deep structure pass | One extra API request that reads the table of contents and extracts headings, labels and a summary. |

A fresh installation defaults to Persian and follows the Windows system theme.
When Qt cannot report the Windows color scheme, the app checks the Windows
app-theme setting and then falls back to the system palette.

Saved translations are kept separately for each source/target language pair.
Older job files without direction metadata are preserved, then translated again
under the selected direction so an Arabic page cannot appear in a Persian book.
| Show Template editor | Two text areas (headings / recurring labels — one item per line) saved **per open book**; steers term consistency in every prompt. |
| Chunk size / context tail | Advanced parameters of the translation pipeline. |
| Request delay | Pause between API calls (0–30 s). |

---

## Building the Windows executable

```powershell
python scripts/fetch_aether.py
pip install -r requirements.txt pyinstaller
pyinstaller --noconfirm --clean --onefile --windowed `
  --icon icon.ico `
  --add-data "icon.png;." `
  --add-data "THIRD_PARTY_NOTICES.md;." `
  --add-binary "vendor\aether\aether.exe;vendor\aether" `
  --add-data "vendor\aether\pt;vendor\aether\pt" `
  --collect-data google.genai `
  --collect-all pydantic --collect-all pydantic_core `
  --name kaman-ai-translator-3.4.3 `
  translator_app_v3.py
```

> - `python scripts/fetch_aether.py` downloads the Aether core v2.5.0 release, verifies its SHA-256, and places `aether.exe` plus the Psiphon `pt/` folder under `vendor/aether/` (skipped if already verified). The `vendor/` folder is git-ignored; the installer still ships the binaries.
> - `--add-binary "vendor\aether\aether.exe;vendor\aether"` and `--add-data "vendor\aether\pt;vendor\aether\pt"` bundle the tunnel core and Psiphon inside the executable; `--add-data "THIRD_PARTY_NOTICES.md;."` ships the third-party license notices.
> - `--add-data "icon.png;."` bundles the app icon **inside** the executable — without it the window/taskbar icon is missing in packaged builds.
> - `--collect-data google.genai` includes the Gemini SDK's data files while avoiding optional local-tokenizer dependencies.
> - `--collect-all pydantic --collect-all pydantic_core` includes Gemini's validation dependency in the executable.
> - The frozen app registers its bundled Qt DLL directory and preloads the Windows ICU DLLs before importing PyQt6, preventing unrelated Qt/ICU installations on `PATH` from breaking startup.
> - On Linux/macOS use `:` as the `--add-data` separator (e.g. `icon.png:.`).

---

## Testing

The suite is **fully offline** — fake engines, temporary profiles, loopback HTTP fixtures, a fake Aether core, no external network or API key:

```bash
python tests/test_v3.py
# expected: 374 checks pass on Linux (5 Windows-only DPAPI checks fail
# outside Windows — identical on the unmodified code)
python tests/test_model_discovery.py
# focused catalog selection and explicit-model override regressions
python -m pytest tests/test_reported_issues_310.py tests/test_tunnel_340.py tests/test_tunnel_ui_340.py tests/test_browser_key_341.py -q
# reported-issue regressions + tunnel core/UI (incl. the both-apps-open
# coexistence scenario with a fake Aether on each side) + the 3.4.1
# key-page feature (browser through the tunnel, manual fallback,
# per-engine key page address; the two Chrome tests use a local
# logging proxy and skip when google-chrome is not installed)
```

Covered: prompts & JSON parsing, chunking and context rolling, structure detection & template merging, header/footer removal, job store resume/restart, RTL geometry of every screen, the batch UI state machine (pause/cancel/settings-while-paused), exports, the encrypted-config round-trip, the three tunnel modes, proxy injection for all three engines plus custom endpoints, config migration, tunnel independence from other apps, the secure-connection settings UI, and the key page through the secure connection (manual address first, then tunnel; separate browser window; manual fallback; per-engine key page address).

---

## Project structure

```
kaman-ai-translator/
├── translator_app_v3.py   # PyQt6 UI & QThread workers (entry point)
│                           #   batch engine, live view, dialogs, themes
├── kaman_core.py          # Qt-free core: config + DPAPI encryption,
│                           #   prompts, chunking, structure analysis,
│                           #   engines (Gemini / OpenAI-compatible),
│                           #   job store, exporters
├── tests/test_v3.py       # 323-check offline test-suite
├── icon.png / icon.ico
├── requirements.txt
├── LICENSE
└── CONTRIBUTING.md
```

The core is deliberately **Qt-free**, which is what makes the whole pipeline testable headlessly.

---

## Roadmap

Ideas under consideration — feedback and PRs welcome:

- [ ] Linux & macOS support (the core is already portable; DPAPI needs a keyring backend)
- [ ] Glossary export/import (term consistency across several books)
- [ ] Side-by-side source/target view during batch runs
- [ ] Direct PDF output (embedded RTL font rendering)
- [ ] Per-chapter progress history and throughput statistics

---

## Contributing

Issues, bug reports and pull requests are welcome — please read [CONTRIBUTING.md](CONTRIBUTING.md) first (it covers the offline test requirement, the RTL conventions and the security rules).

## License

Distributed under the [GNU General Public License v3.0](LICENSE). Copyright (c) 2026 Mohammad Hasan Kaman.
Free to use, modify and share — even commercially.

---

---

### ⭐ Thanks for the star

If this tool is useful to you, please give it a star — the biggest support for continued development of the project.
