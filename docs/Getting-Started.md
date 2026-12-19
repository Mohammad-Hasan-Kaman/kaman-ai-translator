# Getting started

## System requirements

- **Operating system:** Windows 10/11, 64-bit
- **Processor:** Intel Core i3 (4th generation) or equivalent
- **Memory:** 2 GB RAM minimum, 4 GB recommended
- **Disk space:** about 500 MB

1. Download `kaman-ai-translator-<version>-setup.exe` from the [latest release](https://github.com/Mohammad-Hasan-Kaman/kaman-ai-translator/releases/latest) and run it. No Python is required. Installing over a previous version keeps your settings, keys and saved translations.
2. Windows SmartScreen may warn about an unrecognized app because the installer is not code-signed. Only continue if you downloaded it from this repository's releases page.
3. Pick your interface language (Persian, English or Arabic) and theme in **Settings**, then choose the engine (Gemini, Anthropic Claude, or OpenAI-compatible), paste your API key, optionally set a model name, then press **Test connection**.
4. Open a PDF or EPUB book, then translate a single page, a page range, or the whole book. Maximum-quality mode (draft, deterministic checks, and a targeted review only for flagged sections) is the default; fast mode usually uses one request per section, with an extra agreement/pronoun repair request in some directions.
5. Every finished page is saved at once. Pause, resume or cancel at any time; saved pages are kept. Export a page as TXT, or the translated pages as Markdown or a complete HTML book with page images.

## Local servers

With Ollama (`http://localhost:11434/v1`) or LM Studio (`http://localhost:1234/v1`) translation stays fully on your own machine. Raise the context window for long book sections (for example `OLLAMA_CONTEXT_LENGTH=16384`). Scanned-page image reading needs a vision-capable model; a text-only local model cannot read scanned pages.
