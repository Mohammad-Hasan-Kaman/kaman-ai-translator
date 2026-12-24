![Kaman AI Translator](assets/translator-banner.jpg)

<h2 align="center">Telegram channel: <a href="https://t.me/mohaka_programmer">@mohaka_programmer</a></h2>

<p align="center"><strong>Video tutorial (Persian):</strong> <a href="https://youtu.be/7-6mN4oFBtQ">Watch on YouTube</a> · <strong>Persian tutorial on Telegram:</strong> <a href="https://t.me/mohaka_programmer/358">channel post</a></p>

# Kaman AI Translator

**Translate a whole PDF or EPUB book — one page or the entire book — between Persian, English, Arabic and French, using the AI provider you choose.**

Works with Gemini, Anthropic Claude, or any OpenAI-compatible server.
The interface is available in Persian, English and Arabic.

**No separate VPN is needed.** If your provider is filtered or
sanctioned on your connection, the app's optional built-in secure
connection reaches it for you — used only for this app's own provider
requests. If your provider is reachable directly, it stays off.

Kaman AI Translator is a Windows desktop app for long documents. A chat
window loses context, drifts in terminology from chapter to chapter, and
loses everything when it crashes. This app is built around those failure
modes: it extracts the book's structure, translates section by section
with a book-wide glossary, checks its own output, and saves every
finished page immediately so you can pause, resume, or recover after a
quota stop without losing work.

- Website: [mhkaman.com](https://mhkaman.com)
- Download: the Windows installer attached to the
  [latest release](../../releases/latest) — the installer is the only
  file you need; current releases publish only that installer.

> **Please read before you start:** this app has no account system and
> no server of its own. You bring your own API key from Gemini,
> Anthropic, or your own OpenAI-compatible server, and your book text
> goes from your computer to that provider — nowhere else. Your key is
> stored encrypted on your own PC (see
> [Your API key and your sign-in](#your-api-key-and-your-sign-in)).
> Translation quality depends on the provider and model you choose, so
> review important translations before relying on them.

## What it does

### Whole-book translation

- Translate a single page, a page range, or the whole book.
- Every finished page is saved at once. Pause, resume, or cancel at any
  time; cancelling takes effect immediately and saved pages are kept.
- If saved pages already exist, choose whether to continue from the
  first unfinished page or re-translate from scratch.
- Whole-book translation finishes each page completely — translated,
  saved and shown — before the next page starts, for every provider.
  Sections within a page may translate in parallel (up to 3 requests
  at once); a deliberate delay between requests switches that back to
  one-by-one behaviour. If the secure connection drops mid-book, it
  rebuilds itself and the same page continues instead of the run
  failing.
- Scanned or corrupted PDF pages fall back to image reading (the
  chosen model must be able to read images). For EPUB books the
  rendered text is used, with the book's native XHTML text as a
  fallback when the rendered extraction is poor. Truly blank pages
  are never sent, so they never cost a request.

### Quality pipeline

- **Maximum-quality mode (default):** a draft pass, then deterministic
  checks; only sections those checks flag get a targeted review pass
  with the same model, so a clean section costs no second request.
  **Fast mode** usually uses one request per section, but some
  directions (Arabic/French targets and a few measured-weak ones) add
  a targeted agreement/pronoun repair request. Request counts
  therefore vary by book and direction; maximum-quality mode is not
  simply twice fast mode.
- With structure analysis on: a book-wide glossary and name
  consistency and a per-book structure template (headings and
  recurring labels). Omission/addition checks,
  and footnote-marker and negation preservation in every direction.
- Clean final text: no raw Markdown markers, footnotes separated,
  sorted and placed at the end of the page, headings kept at the
  section start, two-column reading order preserved, digits unified,
  and Latin fragments kept in the right order inside Persian or Arabic
  text.
- Twelve translation directions between Persian, English, Arabic and
  French, with per-target-language agreement and pronoun checks.

### Providers

- **Google Gemini**, **Anthropic Claude**, or **any
  OpenAI-compatible server** — including a local one such as Ollama or
  LM Studio, which keeps translation fully on your own machine.
- Each engine keeps its own base URL, API key and model. Switching
  engines never mixes one engine's values into another.
- A built-in **Test connection** normally sends one request (a busy
  Gemini model may be retried on the fallback chain below, and a
  blank OpenAI-compatible model field first asks the server for its
  model list), shows a live
  elapsed counter, can be cancelled, and reports plainly which model
  actually answered. Server errors are shown as short, clear messages
  in your interface language — never as raw server text.
- If the provider reports a quota error, translation stops immediately
  instead of retrying and burning more quota, and the real request
  count for the page is shown live. If Gemini times out on a large
  section, the app splits the section and continues; finished pages
  are kept.
- Claude is a paid API: before a long Anthropic translation the app
  shows a rough cost estimate and asks for confirmation when it
  reaches about $1 or more.

### Interface and export

- Interface in Persian, English and Arabic, with correct right-to-left
  and left-to-right layout in each. Themes: System / Dark / Light.
- Settings in four tabs; resetting settings to defaults keeps your
  keys.
- Export a page as TXT, the translated pages as Markdown, or a
  complete HTML book of the translated pages with page images (open
  it in a browser and print to PDF).
- A per-page "Reviewed" mark, so you can track your own quality check.

## Your API key and your sign-in

This section exists so you never have to wonder where your key or your
Google/Anthropic sign-in goes.

- **Your key stays on your computer.** You paste it into the app's
  Settings, where it is masked on screen and stored encrypted with
  Windows DPAPI, tied to your Windows user account, in
  `%APPDATA%\kaman-ai-translator\`. Settings shows that exact folder
  and can open it for you. The key is never in the source code, never
  in a release, and never sent to the author — there is no author
  server to send it to, and the app contains no telemetry. (If
  Windows DPAPI itself fails, the app falls back to clearly labelled
  base64 storage and logs the failure in `encrypt_fallback.log` in
  that folder; delete and re-enter the key if you ever see that log.)
- **The key is sent only to the provider you configured**, as part of
  the translation requests you start. If you use a local server
  (Ollama / LM Studio), requests — and the placeholder key those
  servers expect — never leave your machine.
- **Treat your key like a password.** Never paste it into a chat, an
  issue, a screenshot, or a website other than the provider's own key
  page. Anyone who has your key can spend your quota. If you think a
  key leaked, delete it on the provider's site and create a new one.
- **Getting a key:** the "Get key" button in Settings opens the
  provider's official key page — Google AI Studio
  (`aistudio.google.com`) for Gemini, the Anthropic console
  (`console.anthropic.com`) for Claude, or the address you saved for a
  custom server. Check the address bar before signing in, exactly as
  you would in your normal browser. The app never sees or stores your
  Google or Anthropic password; you sign in on the provider's page,
  and the app only receives the key you paste back into Settings.
- **The separate browser window:** when the key page is opened through
  the app's secure connection (below) and your default browser is
  Chromium-based (Chrome, Edge, Brave, Opera or Vivaldi), it uses a
  separate window with a dedicated browser profile, so that sign-in is kept
  apart from your everyday browsing and is still there next time. You
  can clear those sign-ins at any time from Settings → Advanced. You
  can also skip this entirely: create the key in your normal browser
  and paste it into Settings.
- **Account checks are the provider's, not the app's.** Phone
  verification, region availability, and payment are between you and
  the provider. The app cannot bypass them, and no honest tool can
  promise otherwise. Always give the provider your own correct
  details.

## Reaching your provider from a filtered or sanctioned region

This is a book-translation app, not a VPN. It does not route your
whole computer, your browser, or any other program anywhere.

Some users cannot reach Gemini or Claude directly from their own
connection because the provider is filtered or sanctioned in their
country. For that case the app includes an optional built-in secure
connection, used **only for this app's own traffic**: requests to the
provider you configured, the "Get key" page window described above,
short connectivity/exit checks while the route is being verified, and
— only when you press it in Settings → Advanced — the manual update
check/download for the bundled Aether core and Psiphon server list
(from their official GitHub/S3 locations, verified before use). No
book text or API key is sent in those checks or downloads:

- **Automatic (default):** your own connection is tried first; the
  secure route opens only when the provider is actually unreachable.
  Local servers stay direct by default. An optional "Tunnel for
  localhost" setting, off unless you turn it on, keeps the tunnel up
  for a local engine and re-launches the local 9Router service (if
  present) through it so 9Router's own upstream traffic uses the
  secure connection, while the app itself still talks to localhost
  directly; it does not reroute arbitrary local services such as
  Ollama or LM Studio.
- **Always secure / Always direct:** you can force either behaviour.
  With "Always direct" the secure connection stays fully off.
- The header badge always shows the real current route in plain words
  (Direct / Secure connection / Connecting… / Secure connection
  failed / Offline). If the secure
  route cannot come up, the app falls back to a direct connection and
  says so — never silently.
- The secure route is provided by the open-source **Aether** core
  (with **Psiphon** as a fallback exit when needed), bundled unmodified
  beside the app as a separate process, started and stopped with the
  app, and fully independent of any other program on your computer.
  See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for licenses
  and source links.
- Remote network paths enforce TLS 1.2 or newer with certificate and
  hostname verification. A local server you point the app at over
  plain `http://localhost` stays plain HTTP on your own machine, as
  those servers expect.

If your provider is reachable directly, you never need this feature,
and you can leave it off.

## System requirements

- **Operating system:** 64-bit Windows 10 or Windows 11
- **Processor:** dual-core, Intel Core i3 (4th generation) or equivalent
- **Memory:** 2 GB RAM minimum, 4 GB recommended
- **Disk space:** about 500 MB free for installation (the installer
  itself is about 165 MB)
- **Internet:** required for requests to your AI provider

Translation runs on your provider's servers, not on your computer, so
the app itself is light and runs comfortably on modest hardware. (With
a local server such as Ollama or LM Studio, the requirements depend on
that server and its model.) No separate VPN is needed, and the
interface is available in Persian, English and Arabic.

## Install

1. Download `kaman-ai-translator-<version>-setup.exe` from the
   [latest release](../../releases/latest). The installer is the only
   asset published with the current release; do not download executables
   claiming to be this app from anywhere else.
2. Run it. No Python is required. Installing over a previous version
   keeps your settings, keys and saved translations.
3. Windows SmartScreen may warn about an unrecognized app because the
   installer is not code-signed. Only continue if you downloaded it
   from this repository's releases page.

## Quick start

1. **Settings** → choose the engine (Gemini, Anthropic Claude, or
   OpenAI-compatible), paste your API key, optionally set a model
   name, then press **Test connection**.
2. **Open book (PDF / EPUB)** and pick your book.
3. Translate a single page, or the whole book: choose the page range,
   keep structure analysis on, and pick maximum-quality or fast mode.
4. Read each finished page, tick **Reviewed** when you approve it, and
   export as TXT, Markdown, or HTML.

### Local servers (Ollama / LM Studio)

Start your local server first, then in Settings choose the
OpenAI-compatible engine with base URL `http://localhost:11434/v1`
(Ollama) or `http://localhost:1234/v1` (LM Studio). The API key field
can hold any non-empty placeholder for these two servers, because by
default they do not check it locally; servers that enforce their own
key need the real key they issued. Leave the model blank and the app
asks the server for its model list: it picks the first explicitly
chat-capable model when the server reports capabilities, otherwise
the first advertised model. Or enter an exact model id. Scanned-page
image reading needs a vision-capable model; a text-only local model
cannot read scanned pages.
For Ollama, raise the context window (for example
`OLLAMA_CONTEXT_LENGTH=16384`) so long book sections are not silently
truncated.

## Honest limits

- Output quality, speed and cost depend on the provider, model, plan
  and current load you connect to. A busy, rate-limited or small model
  can produce weaker or incomplete output. Gemini only: if the chosen
  Gemini model is busy, the app may continue on a fallback Gemini
  model — that option is **on by default** in Settings (turn it off
  to use only the model you picked) and is always reported to you,
  including in the connection test. Always review important
  translations.
- Whole-book translation of a long book uses many requests. Watch your
  provider quota and balance; the exact count varies with the book,
  the direction and how many sections the quality checks flag (the
  live per-page request count is shown while translating).
- Only translate books you have the right to translate, and follow
  your provider's terms of service and region rules.
- Windows only. The interface languages are Persian, English and
  Arabic; translation directions cover Persian, English, Arabic and
  French.

## Troubleshooting

- **Mouse cursor looks wrong** (for example a text cursor where an
  arrow should be): close the app completely and open it again. If it
  keeps happening, report it in an issue with your Windows version and
  what you clicked just before it changed — do not include your API
  key or screenshots showing it.
- **"Model is busy" message:** the provider is overloaded. Wait a
  little and try again, or pick another model in Settings.
- **Quota error:** translation stops on purpose to protect your quota.
  Check your provider account, then resume — finished pages are kept.

## Building from source

On Windows with Python 3.11 or newer:

```bash
git clone https://github.com/Mohammad-Hasan-Kaman/kaman-ai-translator.git
cd kaman-ai-translator
pip install -r requirements.txt
python scripts/fetch_aether.py
python translator_app_v3.py
```

`fetch_aether.py` downloads the official Aether core (with Psiphon)
into `vendor/` and verifies its SHA-256; without it the app still
runs, but the built-in secure connection has no core to start. The
published Windows installer is built from this source with PyInstaller
and Inno Setup (`kaman-ai-translator.iss`); the PyInstaller packaging
step itself is not scripted in this repository, so building the exact
published installer from a fresh clone takes some manual setup. The
bundled Aether/Psiphon binaries are the official, unmodified releases
of those projects (see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).

## License

Kaman AI Translator is free software under the
[GNU General Public License v3.0](LICENSE) (GPL-3.0).
Copyright (C) 2026 Mohammad Hasan Kaman.

Releases up to v3.3.0 were published under the MIT License and remain
available under those terms; this and later releases are GPL-3.0.

Bundled third-party components keep their own licenses, all
unmodified: Aether under AGPL-3.0 and the Psiphon tunnel core under
GPL-3.0, each run as a separate process, plus the bundled Python
libraries (PyQt6/Qt 6, PyMuPDF/MuPDF, Pillow, the Google Gen AI SDK
and Pydantic) and the Python runtime. Full texts and source links
are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and ship in
the installer.
