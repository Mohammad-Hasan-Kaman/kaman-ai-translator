# Troubleshooting

- **Mouse cursor looks wrong** (for example a text cursor where an arrow should be): close the app completely and open it again. If it keeps happening, report it in an issue with your Windows version and what you clicked just before it changed — do not include your API key or screenshots showing it.
- **"Model is busy" message:** the provider is overloaded. Wait a little and try again, or pick another model in Settings. Gemini only: the fallback-model option is on by default, so a busy Gemini model is retried on the fallback Gemini chain automatically and reported to you; turn it off in Settings to use only the model you picked.
- **Quota error:** translation stops on purpose to protect your quota. Check your provider account, then resume — finished pages are kept.
- **Connection test fails:** check the base URL, key and model in Settings, then run **Test connection** again. The test shows which model actually answered and reports plain errors, never raw server text.
- **Provider unreachable:** leave the connection mode on Automatic so the app can open its secure route when the provider is filtered or sanctioned in your region; the badge shows the real route. If your provider is reachable directly, you never need this feature.
- **Slow pages:** maximum-quality mode adds a targeted review request only for sections its checks flag, and fast mode can add an agreement/pronoun repair request in some directions, so request counts vary by book and direction. A busy or small model can also produce weaker output; always review important translations.
