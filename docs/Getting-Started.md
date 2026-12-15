# Getting started

1. Download `kaman-ai-translator-<version>-setup.exe` from the [latest release](https://github.com/Mohammad-Hasan-Kaman/kaman-ai-translator/releases/latest) and run it. No Python is required. Installing over a previous version keeps your settings, keys and saved translations.
2. Windows SmartScreen may warn about an unrecognized app because the installer is not code-signed. Only continue if you downloaded it from this repository's releases page.
3. Pick your interface language (Persian, English or Arabic) and theme in **Settings**, then choose the engine (Gemini, Anthropic Claude, or OpenAI-compatible), paste your API key, optionally set a model name, then press **Test connection**.
4. Open a PDF or EPUB book, then translate a single page, a page range, or the whole book. Maximum-quality mode (draft plus review) is the default; fast mode uses one request per section.
5. Every finished page is saved at once. Pause, resume or cancel at any time; saved pages are kept. Export as TXT, Markdown, or a complete HTML book.

## Local servers

With Ollama (`http://localhost:11434/v1`) or LM Studio (`http://localhost:1234/v1`) translation stays fully on your own machine. Raise the context window for long book sections (for example `OLLAMA_CONTEXT_LENGTH=16384`).
