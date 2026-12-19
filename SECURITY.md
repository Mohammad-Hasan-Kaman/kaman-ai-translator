# Security and your API key

Kaman AI Translator has no account system, no author server, and no
telemetry. It cannot receive your API key, your password, or your
books, because there is nowhere for them to be sent except the AI
provider you configure yourself.

## Where your key lives

- You enter your API key in the app's Settings. It is masked on screen
  and stored encrypted with Windows DPAPI, tied to your Windows user
  account, in `%APPDATA%\kaman-ai-translator\config.json`. Settings
  shows this folder and can open it, so you can inspect it yourself.
- The key is sent only to the provider you configured (Gemini,
  Anthropic, or your OpenAI-compatible server), as part of requests
  you start. With a local server such as Ollama or LM Studio, nothing
  leaves your machine.
- If Windows DPAPI itself fails, the app falls back to clearly
  labelled base64 storage and records the failure (without the key)
  in `encrypt_fallback.log` in the config folder; if you ever see
  that log, delete and re-enter the key.
- Your key is never in the source code, a release, or a log. If you
  ever find one in this repository, treat it as a security bug and
  report it privately (below) — and if it is your key, revoke it on
  the provider's site immediately.

## Signing in to Google or Anthropic

- The "Get key" button opens the provider's official key page:
  `aistudio.google.com` (Gemini) or `console.anthropic.com` (Claude).
  Always check the address bar before signing in, as in any browser.
- The app never sees, asks for, or stores your Google or Anthropic
  password. You sign in on the provider's page and paste the created
  key back into Settings yourself.
- When the page opens through the app's secure connection and your
  default browser is Chromium-based (Chrome, Edge, Brave, Opera or
  Vivaldi), it uses a separate window with a dedicated browser
  profile. That
  sign-in persists for next time, stays apart from your everyday
  browsing, and can be cleared at any time in Settings → Advanced.
- Prefer your normal browser? Create the key there and paste it in.
  The app works exactly the same.

## Protect yourself

- Treat an API key like a password: never paste it into chats,
  issues, screenshots, or third-party websites. Anyone holding it can
  spend your quota or balance.
- Download the installer only from this repository's releases page.
  The current release publishes exactly one asset, the Windows installer
  (`kaman-ai-translator-<version>-setup.exe`). The installer is not
  code-signed, so Windows SmartScreen may warn; only proceed for a
  file you downloaded from the official release.
- Watch quota and cost: whole-book translation uses many requests
  (the exact count varies with the book, direction and quality
  checks), and Claude is a paid API.
  The app stops on quota errors instead of retrying, shows the live
  request count, and asks before a long Claude run estimated at about
  $1 or more — but your provider account is still yours to monitor.
- Provider account checks (phone verification, region availability,
  payment) belong to the provider. This app does not bypass them;
  give the provider your own correct details and follow its terms.

## The built-in secure connection

This is a translation app, not a VPN: it never routes your whole
computer or other programs. The optional secure connection carries
only this app's own traffic: requests to your configured provider,
the "Get key" page window, short connectivity/exit checks while the
route is verified, and — only when you press it in Settings →
Advanced — the manual update check/download for the bundled Aether
core and Psiphon server list from their official GitHub/S3 locations,
verified before use. No book text or API key is sent in those checks
or downloads. It is used when that provider is unreachable directly —
for example where it is filtered or sanctioned. It can be set to
Automatic (default), Always secure, or Always direct (fully off).
Local servers stay direct by default; an optional "Tunnel for
localhost" setting, off unless you turn it on, keeps the tunnel up
for a local engine and re-launches the local 9Router service (if
present) through it, while the app itself still talks to localhost
directly. It does not reroute arbitrary local services such as Ollama
or LM Studio. No separate VPN is needed. The route is
provided by the
open-source Aether core with Psiphon as a fallback exit, bundled
unmodified as a separate process; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Remote network
paths enforce TLS 1.2+ with certificate and hostname verification
(a local server you configure over plain `http://localhost` stays
plain HTTP on your own machine), and the
header badge always shows the real current route.

## Reporting a problem

If you find a security issue, please do not post keys, passwords, or
personal data in a public issue. Contact the author through
[mhkaman.com](https://mhkaman.com) or the Telegram channel
[@mohaka_programmer](https://t.me/mohaka_programmer) with a description
of the problem, and allow time for a fix before publishing details.
