# Contributing to Kaman AI Translator

Thanks for investing your time in this project — contributions of any size are welcome and credited.

The interface speaks Persian, English and Arabic with correct right-to-left and left-to-right layout in each. Documentation and communication happen in English; much of the existing code is commented in Persian.

## Ways to help

- Report bugs and rough edges, especially PDF/EPUB layouts that break extraction
- Improve interface wording in Persian, English or Arabic
- Extend the offline test suite
- Improve documentation (see `docs/`)

Never paste an API key, password, or a screenshot showing them into an issue or pull request.

## Development setup

```bash
git clone https://github.com/Mohammad-Hasan-Kaman/kaman-ai-translator.git
cd kaman-ai-translator
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
python translator_app_v3.py
```

Requirements: Windows + Python 3.11+ (key encryption uses Windows DPAPI). No API key is needed to develop or test — the suite runs on fake engines and temporary profiles, and must never read or write a real user profile.

## Architecture at a glance

| Layer | File | Rule |
|---|---|---|
| UI & workers | `translator_app_v3.py` | PyQt6, `QThread` workers with signals — never block the GUI thread |
| Core | `kaman_core.py` | No Qt imports. Config + DPAPI encryption, prompts, chunking, structure analysis, engines, job store, exporters — fully testable headlessly |
| Secure connection | `tunnel.py` | Optional route for this app's own provider requests only; this is a translation app, not a VPN |
| Local services | `local_router.py`, `psiphon_servers.py` | Optional localhost routing (off by default) and the signed Psiphon server list |
| Core updates | `updater.py`, `scripts/fetch_aether.py` | Verified Aether/Psiphon core updates; bundled cores stay unmodified |
| Tests | `tests/` | Offline suite (fake engines, temporary profiles) |

Long operations always run in a worker thread; the UI only reacts to signals.

## Before you open a pull request

1. Run the relevant tests and keep them green.
2. Add tests for whatever you change.
3. Update the docs in the same PR if you change behavior (`README.md`, `docs/`).
4. Keep the Windows installer build working (PyInstaller + Inno Setup, see `kaman-ai-translator.iss`).

## Conventions

- English in identifiers, commit messages and docs. Existing code comments are largely Persian; match the file you are editing.
- No Qt in `kaman_core.py`.
- Errors shown to the user are plain and actionable in the interface language, never raw server text and never containing secrets.
- API keys stay on the user's PC, encrypted with Windows DPAPI, and are sent only to the provider the user configured. See `SECURITY.md`.

## License

Kaman AI Translator is free software under the GNU General Public License v3.0 (GPL-3.0). Releases up to v3.3.0 remain available under the MIT License they were published with. Bundled third-party components keep their own licenses; see `THIRD_PARTY_NOTICES.md`.
