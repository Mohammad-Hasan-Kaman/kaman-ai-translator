# Privacy and security

- No account system, no author server, no telemetry. Your book text goes only to the AI provider you configured.
- API keys stay on your PC, encrypted with Windows DPAPI, and are sent only to your configured provider.
- The app never sees or stores your Google or Anthropic password. Sign-in happens on the provider's official page; see [Providers and your API key](Providers-and-Your-API-Key.md).
- All network paths enforce TLS 1.2 or newer with certificate and hostname verification.
- Download the installer only from this repository's releases page; each release publishes exactly one asset, the Windows installer. It is not code-signed, so Windows SmartScreen may warn.
- Whole-book translation uses many requests. Watch your provider quota and balance; maximum-quality mode uses roughly twice the requests of fast mode, and Claude is a paid API. The app stops on quota errors instead of retrying and shows the live request count.
- Only translate books you have the right to translate, and follow your provider's terms of service and region rules.

## The built-in secure connection

This is a book-translation app, not a VPN. It does not route your whole computer, your browser, or any other program anywhere. The optional secure connection is used only for this app's own requests to the provider you configured (and the "Get key" page window), when that provider is unreachable directly — for example where it is filtered or sanctioned. Your own connection is tried first, local servers stay direct by default (an optional localhost setting, off unless you turn it on, can route a local service's own upstream traffic through the secure connection while the app itself still talks to localhost directly), and the secure connection can be turned fully off. No separate VPN is needed. The header badge always shows the real current route.
