# Privacy and security

- No account system, no author server, no telemetry. Your book text goes only to the AI provider you configured.
- API keys stay on your PC, encrypted with Windows DPAPI, and are sent only to your configured provider.
- The app never sees or stores your Google or Anthropic password. Sign-in happens on the provider's official page; see [Providers and your API key](Providers-and-Your-API-Key.md).
- Remote network paths enforce TLS 1.2 or newer with certificate and hostname verification. A local server you configure over plain `http://localhost` stays plain HTTP on your own machine.
- Download the installer only from this repository's releases page; the current release publishes exactly one asset, the Windows installer. It is not code-signed, so Windows SmartScreen may warn.
- Whole-book translation uses many requests; the exact count varies with the book, direction and quality checks. Watch your provider quota and balance; Claude is a paid API. The app stops on quota errors instead of retrying and shows the live request count.
- Only translate books you have the right to translate, and follow your provider's terms of service and region rules.

## The built-in secure connection

This is a book-translation app, not a VPN. It does not route your whole computer, your browser, or any other program anywhere. The optional secure connection is used only for this app's own traffic: requests to the provider you configured, the "Get key" page window, short connectivity/exit checks while the route is verified, and — only when you press it in Settings → Advanced — the manual update check/download for the bundled Aether core and Psiphon server list from their official GitHub/S3 locations, verified before use. No book text or API key is sent in those checks or downloads. It is used when that provider is unreachable directly — for example where it is filtered or sanctioned. Your own connection is tried first; local servers stay direct by default (an optional "Tunnel for localhost" setting, off unless you turn it on, keeps the tunnel up for a local engine and re-launches the local 9Router service, if present, through it, while the app itself still talks to localhost directly; it does not reroute arbitrary local services such as Ollama or LM Studio), and the secure connection can be turned fully off. No separate VPN is needed. The header badge always shows the real current route.
