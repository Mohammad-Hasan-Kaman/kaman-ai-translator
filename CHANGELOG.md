# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## 3.6.18 (2026-12-15)

- Three owner reports fixed together. (1) Mouse cursor wrong again after saving settings: the settings dialog closes under a stationary mouse that is usually over a text panel, and the cursor refresh pushed and popped Arrow, leaving the visible OS cursor as Arrow even over the translation box - the one place the I-beam belongs - until the mouse crossed a widget boundary; the stored shapes were right, the visible one was wrong, exactly after a save. The refresh now pushes the shape that belongs under the mouse, the cursor contract (I-beam only in the translation box, arrow everywhere else) is re-asserted on settings save/close and on theme re-apply, and if it still does not hold the app tells the user to close and reopen it instead of continuing with a broken cursor. (2) Whole-book translation went to the next page before finishing the current one, for OpenAI, Claude and Gemini alike (parallel pages since 3.5.21: page 95 could be seen while 93/94 were still translating). Pages now translate strictly one at a time in order for every provider: a page is fully translated, saved and delivered before the next page starts, and the context tail chains from the previous page. (3) The tunnel dropping mid-book killed the translation. It now rebuilds itself - even when the using-tunnel flag was stale and the helper process dead, which the old forced-ensure mistook for "already up" - and the same page continues with a fresh engine on the correct route (a local engine stays direct to localhost with the tunnel only for the local service's upstream, on the same fixed port; other providers go through the new tunnel proxy), bounded to three recoveries per page so quota is never burned by an endless retry. The periodic monitor also no longer kills the tunnel under an in-flight request when its probe fails; if the tunnel is really dead the translation watchdog sees it and the rebuild-and-continue path handles it. No option was removed and settings/keys are untouched.

## 3.6.17 (2026-12-15)

- Saved API key, Base URL and model no longer disappear. Live cause: they were not failing to save - a settings-save test run earlier the same day overwrote the real config.json with its synthetic config (empty keys, a local test address, the default model), so the owner's stored values were gone at the next open. The test isolated APPDATA with os.environ.setdefault(...), which does nothing on Windows because APPDATA is always set. Every test now forces its own isolated APPDATA, and the app itself refuses to touch the real per-user config folder under a test runner (KAMAN_TEST_MODE / pytest / unittest): if APPDATA still points at the real Roaming folder there, the config is redirected to a throwaway temp folder. Saving also never drops a stored engine profile the incoming config does not carry, so one engine's saved key, Base URL and model survive saves made from a defaults-shaped config; a field the user deliberately clears is still cleared. Settings save, close/reopen and provider switching were re-proven end to end for all three engines with a test key in an isolated profile. No option was removed; the 3.6.16 cursor contract, 3.6.14 crash guard, 3.6.13 layout repair, 3.6.12 connection pill and 3.6.11 tunnel job guard are unchanged.

## 3.6.16 (2026-12-15)

- Mouse cursor fixed at the root, with the owner's contract kept: I-beam only inside the translation box, the normal arrow everywhere else, and settings text inputs keep their own I-beam. The running instance was proven to be 3.6.15, so the GitHub logic restored there really was what he saw: Qt puts an I-beam on every QTextEdit viewport at construction, so both read-only panels showed the typing cursor. The shape is now declared once at construction on each panel's viewport only (source arrow, translation I-beam) - never on the widget itself, so scrollbars and frames inherit the arrow - with no subclass, timer, whole-window sweep or event filter. Probes on this Qt build show Qt does not re-assert the viewport shape on enter/hover/move/press/drag/focus, theme/language change, show/hide, or settings open/close/save, so the earlier layered repairs were fighting a re-assertion that does not happen and only added flicker and inherited I-beams on scrollbars/containers. Selectable settings labels keep the arrow. Closing the settings dialog or returning from the file dialog now also forces Qt to recompute the OS cursor for the widget under a stationary mouse, so a stale shape from the closed dialog cannot linger. Selection/copy, the 3.6.14 crash guard, the 3.6.13 layout repair and every option are unchanged.

## 3.6.15 (2026-12-15)

- Mouse-cursor logic reverted, at the owner's order, to exactly the last GitHub release (3.4.15): both text panels are plain QTextEdit again and the app sets no widget cursor anywhere; the only cursor code left is the wait-cursor override during long operations, as in 3.4.15. Every later cursor repair is discarded (3.5.12 arrow on read-only panels, 3.5.13 hover re-assert, 3.5.14 post-settings enforcement, 3.5.22 whole-window sweep, 3.5.23 fixed-cursor subclass, 3.6.14 whole-window contract). Everything else is unchanged, including the 3.6.14 crash guard and the 3.6.13 layout repair.

## 3.6.14 (2026-12-15)

- Crash guard: the app had no error guard, so an unhandled exception in a
  Qt slot killed the whole program (the same crash signature had occurred
  six times that day across 3.6.2–3.6.9). Slot and thread errors are now
  logged to `crash.log` in the config folder and the app stays alive.
  Closing is also safer: running workers are detached cleanly instead of
  being dropped with the window.
- Mouse-cursor contract enforced across the whole main window (I-beam only
  in the translation box, arrow everywhere else, including scrollbars and
  containers). This approach was replaced again in 3.6.15/3.6.16; the crash
  guard remains.

## 3.6.13 (2026-12-15)

- Layout only; translation behaviour, options and interface unchanged. On the real book page the names in one sentence came out fragmented, each piece in guillemets on its own line, and the continuation of a quotation was moved to the end of the page with its footnote number in front of it. Live cause in extraction: PyMuPDF returned one visual line as single-word lines at the same height (linked words in the EPUB; 28 pages and 219 fragments in this book, horizontal gaps up to 88 in justified lines), and each fragment's large x made it an indented block quote. Same-height, same-size fragments are now rejoined into one line before classification, never across a two-column gutter. The first line of a quote paragraph also carried an NBSP span at body size, so the line's size was taken from that span and the line became body while its continuation stayed a quote; a line's size is now the dominant span size by text length, and indentation is measured from the first meaningful span. Finally, output cleanup treated a plain block quotation ending in its marker ("> continuation.78") as a footnote definition and moved it to the page end; the trailing-number form is a footnote only when italic-wrapped, as in the observed "*text.*2" form. Adjacent same-level emphasis also merges for real ("*a* *b*" -> "*a b*", not "*a**b*"). Whole-book extraction before/after: identical word count and word-sequence hash (56,570 words), single-word quote blocks 222 -> 3.

## 3.6.12 (2026-12-15)

- After saving settings the connection pill flipped back to "direct" and stayed there. Live cause: the provider was a local server with the local-tunnel option on and the tunnel up; the save switched the provider to Gemini, and the route re-evaluation probed the Gemini root directly with no geo guard - from a blocked country the root answers 404 while the API itself is blocked, so the probe counted as "direct works", the tunnel was torn down, and the monitor's direct-ok memory was poisoned so it never rebuilt the tunnel. The strict-geo guard that the ladder's first step already had now covers every direct decision (provider change, monitor, connection test). Every pill path was audited together so the label only ever shows the real final state with no flicker: settings save (same provider, provider change, direct/tunnel mode, local-tunnel toggle), connection test, theme and language change, the periodic monitor (including a failed direct-network probe while the tunnel is up, which no longer flashes "offline"), tunnel rebuild (a healthy tunnel is kept instead of rebuilt, and a rebuild kills the previous helper first), and a settings save or retry pressed during a connection test, which now waits for the test and then resolves the new route instead of being lost as a probe.

## 3.6.11 (2026-12-15)

- Root prevention for the orphaned tunnel helpers fixed up after the fact in 3.6.10: Aether was an independent process whose only way to die was the app's own stop path, so a crash, a killed process, an installer closing the app, or a normal close that hit its 1.5-second cap before the helper actually died all left Aether (and its Psiphon child) alive holding the tunnel ports. Every Aether now runs inside a Windows Job Object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE whose handle only the app holds: the helper is created suspended, bound to the job, then resumed, so there is no window where it lives unbound, and its Psiphon child joins the job automatically. However the app process ends - normal close, crash, or kill - the OS closes the job handle and the helpers die with it, freeing their ports. Closing the job is also the final step of a full tunnel stop. The 3.6.10 stale-helper reaping stays as a backstop, and if the job guard cannot be created or bound the tunnel still comes up exactly as before.

## 3.6.10 (2026-12-15)

- The secure connection would not come up: live proof showed six orphaned Aether helpers from earlier runs of the app (every parent dead) still alive and holding all thirteen tunnel ports (1832-1844), so every ladder attempt died with "the http proxy listener cannot use 127.0.0.1:1832" and the pill never reached secure connection. Closing or reinstalling an earlier instance had left its tunnel helper behind, and only the Psiphon child was ever cleaned up. The app now reaps its own orphaned tunnel helpers (exact binary path of this app only, never Kamand's or PattN's, and never while a live translator parent owns them) before allocating ports, and if the fixed port range is ever full it takes a free port from the OS instead of retrying a busy one.

## 3.6.9 (2026-12-15)

- The fallback-model option was on, yet the busy message still appeared: live proof showed the primary model (gemini-4-hydrogen) returning 503 and the single fallback (gemini-3.8-flash) also busy (504 after 89 seconds), while gemini-3.6-flash answered. The fallback is now a chain (3.8-flash, then 3.6-flash) tried only when the user's option is on — off means the primary model only — and in the connection test each model gets a 25-second soft deadline so a busy model cannot eat the whole test budget. The busy message appears only when every model in the chain is really busy.

## 3.6.8 (2026-12-15)

- Closing the window always works and is fast (about three seconds at most): cleanup waits no longer stack up, and the settings dialog no longer refuses to close while a background worker runs.

## 3.6.7 (2026-12-15)

- Engine errors are never shown raw: a Gemini 503 in the connection test printed the full English UNAVAILABLE payload, because test mode's single attempt exhausted the retry loop and fell through to the raw final error. Server-busy errors (500/502/503/504) now show a simple localized message — the model is busy, try again in a little while — in Persian, English and Arabic, and every other engine error (Gemini, OpenAI-compatible, Anthropic, model listing, connection and key errors) shows a simple localized message with no raw server body or exception text.
- The Gemini fallback-model option is honored in the connection test again: on 503 the fallback model is tried immediately in both the test and translation, with no sleep or same-model retries, so the test stays fast; the simple busy message appears only if the fallback also fails.

## 3.6.6 (2026-12-15)

- The connection test gave no answer: it sent two generate requests (a one-word test, then a JSON test), each with up to four attempts and backoff sleeps, and route resolution and the test each got the full 120-second budget, so on a slow local server the test ran to the cap with no result and the pill hold froze the monitor for minutes. The test now sends a single request in a dedicated test mode — no retries, no fallback model, short stream/post caps — each phase gets only the remaining budget, and a fresh engine from the location retry inherits cancel and test mode. The 120-second cap, cancel, live elapsed counting and the fixed pill during the test are unchanged.

## 3.6.5 (2026-12-15)

- The connection pill still flipped to direct during the connection test in 3.6.4 and then back to secure connection: resolving the test route could tear the tunnel down and publish a direct final state, and the monitor then rebuilt the tunnel. A connection test is now only a probe — it does not tear the tunnel down, does not take over route ownership and does not publish intermediate states; the pill stays completely fixed during the test and only the real final state is shown once. Statuses without a sequence number are also held back during a test, and a status emitted before the test but delivered after it started is held instead of shown.

## 3.6.4 (2026-12-15)

- The connection pill still oscillated during the connection test in 3.6.3: the status hold was only taken when the test thread started, monitor ticks rebuilt the tunnel around the test, and stale statuses queued in Qt could land mid-test. The hold is now taken the moment the test button is pressed, every status carries a sequence number so stale deliveries are dropped, the monitor does not rebuild the tunnel during a test, and a dead-proxy rebuild collapses into its single final state. Only the real final state reaches the pill, once.
- Every network path now enforces TLS 1.2 or newer with certificate and hostname verification (urllib probes, engine requests, the Gemini httpx client, core downloads and the build-time Aether fetch), after Windows Program Compatibility Assistant warned that the app connected with insecure TLS versions.

## 3.6.3 (2026-12-15)

- The connection pill no longer oscillates during the connection test (checking, direct, checking again, secure connection). Intermediate route decisions and monitor ticks during the test are held back, and only the real final state is shown once the test finishes. The per-provider pill contract is unchanged: secure connection only when the current provider is not directly reachable.

## 3.6.2 (2026-12-15)

- Targeted agreement and pronoun-gender repair pass for Arabic/French directions and the three directions measured just under the quality bar (fa2ar, fa2fr, ar2fr): a second pass fixes only pronoun reference, gender/number agreement and tense, with a strict acceptance gate (numbers, footnote markers and paragraph count must not change). Two different people never merge, and gender-neutral Persian او keeps one consistent gender. Healthy directions get no extra request.
- Maximum-quality review can no longer renumber footnote markers or change numbers; such corrections are rejected and the draft is kept, and review output now goes through the same deterministic cleanup as drafts.
- Deterministic gender check against the source for the never-said referent (Arabic لم يقله/لم تقلها), a second repair iteration only when a known defect pattern or a verification issue remains, and cleanup of measured errors across all 12 directions.

## 3.6.1 (2026-12-15)

- All 12 translation directions measured on the same sample and hardened to the same quality bar: shared prompt rules for verb strength (show is not prove), tense, singular/plural, rebuild-vs-recall distinctions, quote integrity and a final native-editor proofread, plus target-language specifics for Persian, Arabic, French and English.
- Deterministic output cleanup: citation markers stay attached in one consistent form, and measured Persian errors (measured wording errors and stray diacritics) are fixed in post-processing.

## 3.6.0 (2026-12-15)

- French added as a translation language: French to/from Persian, English and Arabic (12 directions in total), selectable in the source/target language menus.
- Translation quality hardening for every direction: footnote and citation markers must be reproduced exactly once in the same form and position (never dropped, superscripted or rewritten as [^94]); raw [^n] and superscript markers are cleaned from the output. Arabic output re-checks verb meaning and pronouns against the source; Persian output from Arabic avoids Arabic loanword forms when a Persian word exists.

## 3.5.24 (2026-12-15)

- Connection test can no longer hang the program: it has a hard 120-second cap, shows elapsed seconds while running, and the test button becomes a cancel button. Waiting for the tunnel ladder and the ladder itself are bounded for the test, so a stuck route ends with a clear message instead of a frozen-looking Settings dialog. Translation routes keep their full budgets.

## 3.5.23 (2026-12-15)

- Mouse cursor, root fix: the typing cursor is now enforced inside the text panels themselves, synchronously on every mouse move, instead of by after-the-event repair timers that made the real cursor flicker while moving. I-beam only in the translation box, arrow in the source panel, settings inputs keep theirs.
- Whole-book parallel translation now delivers pages to the output strictly in page order. A page that finishes early (e.g. 95 while 93/94 are still translating) is saved immediately but shown only after the earlier pages, and progress counts delivered pages, so the numbers never claim a page that has not arrived yet. No page is lost: on error/cancel/quota every saved page is still delivered in order.

## 3.5.22 (2026-12-14)

- Fixed the typing cursor returning in the main window again: the cursor guard now sweeps the whole main window on every relevant event and on a light timer, so a reset after Settings closes, a theme/language change, or opening a file cannot survive even with a stationary mouse. I-beam stays only in the translation box; settings inputs keep theirs.

## 3.5.21 (2026-12-14)

- Parallel translation: sections of a page, and whole-book pages, now
  translate in parallel with a global cap of 3 simultaneous model requests
  in all three engines — same total request count and quality, much less
  waiting (a dense max-quality page about half the time, a whole book up
  to about 3x faster). A user-set request delay keeps the old sequential
  spacing exactly. Note: whole-book page order was tightened again in
  3.6.18, where pages went back to strictly one at a time in order.

## 3.5.20 (2026-12-14)

- Instant cancel: cancelling a translation no longer waits for the
  in-flight request, the review pass or retry sleeps. The in-flight
  request is abandoned, saved pages stay untouched, and single-page
  translation got a cancel button too.

## 3.5.19 (2026-12-14)

- Output layout: fixed reading order on two-column pages (full-width
  headings and footnotes no longer land mid-text), footnotes are separated
  from the body instead of mixing into it, section headings no longer glue
  to footnote numbers, and mixed Latin/Persian digits and quote boundaries
  render correctly.

## 3.5.18 (2026-12-14)

- Quota guard: a quota error (429) now stops immediately in all three
  engines — no retry and no fallback model on the same exhausted account —
  with a simple localized message and saved pages kept for resume. Each
  section has a hard 8-minute cap, retries are spaced wider, and the real
  request count for the current page is shown live.
- Arabic interface language added (278 UI strings and 48 core messages),
  with right-to-left layout alongside Persian; English stays left-to-right.

## 3.5.17 (2026-12-14)

- Transient server errors (Gemini 500/502/503/504) no longer dead-end a
  page: fewer attempts on the same large request, a large section is
  split smaller and continued, and the raw English server detail is
  replaced by a simple localized message.

## 3.5.16 (2026-12-14)

- Output formatting: raw Markdown markers from model replies are converted
  to final plain text in every direction, footnote definitions move to the
  end of the page numbered like their markers, Latin titles and names
  inside Persian text are direction-isolated so word order and punctuation
  render correctly, and Persian punctuation is normalized.

## 3.5.15 (2026-12-14)

- Connection name order: the secure connection now tries `chatgpt.com`
  first, then `grok.com`, then `scopus.com`, on every path, so a filtered
  first name falls through to the next instead of failing.

## 3.5.14 (2026-12-13)

- Fixed the typing cursor returning in the main window after uploading a file and opening/closing Settings: the arrow is now re-asserted after Qt's own mouse handling, and no I-beam is allowed anywhere in the main window.

## 3.5.13 (2026-12-13)

- Arrow cursor on the read-only source/output panels is now re-asserted on every mouse enter/move/hover; Qt's text control could bring the I-beam back after a while on Windows (3.5.12 set it only once). Text selection and copy unchanged.

## 3.5.12 (2026-12-13)

- The mouse cursor over the read-only source and translation panels no
  longer turns into the typing (I-beam) cursor; it stays the normal
  arrow. The typing cursor appears only over real text inputs in
  Settings. Selecting and copying the output still works.

## 3.5.11 (2026-12-13)

- Key page: the secure browser now disables QUIC (UDP bypassed the
  HTTP proxy and could reach Google with the direct IP), detects a
  still-open key-page window running with a stale connection and asks
  to close it instead of silently reusing it, and verifies the tunnel
  exit country before opening the page (blocked exit forces the route
  ladder once, otherwise a clear message).

## 3.5.10 (2026-12-13)

- "Secure connection could not be established" no longer drags the
  route ladder when the secure-connection identity files are owned by
  Administrators and a normal user cannot even move them: every attempt
  (gool, h3, h2 and the rest) now goes to a user-owned identity
  subfolder inside the same aether folder, where Aether creates a fresh
  identity; the choice is recorded so the next run continues with the
  same warm identity, and the locked original files are left untouched.
- The app is now single-instance: a second launch — even another
  version with a different exe name — does not create a second instance
  with a second tunnel; the existing window comes to the front, or the
  second launch closes with a clear message. The named mutex is
  independent of the exe name and version.

## 3.5.9 (2026-12-13)

- Secure-connection attempts can no longer hang on an interactive question
  from the bundled core: the transport is pinned on every attempt
  (including MASQUE over HTTP/3), IPv4 is pinned, and the helper's input is
  closed so no question can wait forever.

## 3.5.8 (2026-12-13)

- Fixed the stuck "Checking" state and connection test: if the
  secure-connection identity files are left owned by Administrators
  from an earlier elevated run, they are set aside before the ladder so
  Aether creates a fresh user-owned identity (the cause of "Access is
  denied"). The route ladder has an overall cap and, after two
  consecutive deaths with the same local error, ends with a clear error
  instead of after eight and a half minutes.

## 3.5.7 (2026-12-13)

- A "Reset to default settings" option was added to Settings, matching
  Kamand: after a clear confirmation, every option returns to its
  default (theme and language too), but API keys, server addresses and
  engine profiles are kept, and the Gemini model is set to
  gemini-4-hydrogen. The result is written to disk immediately and
  shown in the same window.

## 3.5.6 (2026-12-13)

- Gemini model migration completed: an existing profile left on any
  known old model (including a manually chosen gemini-3.6-flash) is
  upgraded to gemini-4-hydrogen on startup and recorded on disk; an
  unknown custom model is left untouched.

## 3.5.5 (2026-12-13)

- Opening Settings no longer builds the dialog from scratch every
  time: a ready instance is pre-built in the background after startup
  and kept; clicking "Settings" only shows it, and closing hides it.
  Option states are refreshed from the current settings on every show,
  and a fresh instance is built when the theme or language changes.
- Bundled cores are installed at the latest official version: Aether
  2.5.0 (binary hash identical to the official release) and the Psiphon
  server list published 2026-12-13 with 422 entries and a verified
  signature. Installing never downgrades a newer core the user updated
  inside the app.

## 3.5.4 (2026-12-13)

- The Settings-opening stutter is fixed: the window content is fully
  painted before it is shown and the Windows open animation is off for
  this window, so no small empty window appears before Settings; the
  window opens once, at its final size and place.
- The core updater shows live, staged install progress (check,
  download, file verification, install, health test) and the state
  survives switching tabs; after a successful install it immediately
  shows "Up to date" and the new version, with no manual re-check
  needed.

## 3.5.3 (2026-12-13)

- The black border around the Settings window in the light theme is
  fixed: the window background now comes from the theme palette and the
  native Windows frame (title bar and border) matches the app theme;
  in both themes the window edge is exactly the background colour.
- Settings no longer opens at a corner of the screen and then jumps:
  the final window position is set before showing, and the window
  opens once, centred on the main window.
- The connection badge (Direct / Secure connection) updates in place
  when the theme and language change; before, the pill colour and text
  kept the previous colour and language.

## 3.5.2 (2026-12-13)

- The Advanced settings tab was redesigned: each group is its own
  frame with a full-width header; the arrow and title are separate
  parts of one row, so in right-to-left layout the arrow no longer
  overlaps the text and points the right way (left when closed, down
  when open). Each group body sits indented from the start side under
  its title. No option was removed.
- Opening Settings became one smooth step: tabs are styled in both
  light and dark themes (before, the tab page showed white in the dark
  theme and looked like a second window); layout and the native window
  are finalised before showing, and deferred work (core status and the
  secure-connection address) starts after the first paint so the window
  does not open in two stages.

## 3.5.1 (2026-12-13)

- The Settings page was reorganised without removing any option: tabs
  in most-used order "Translation, Key, Connection, Advanced"; engine
  and model, quality and book structure grouped in the Translation
  tab; API key and service address side by side in the Key tab; and in
  the Advanced tab the less-used options (app appearance, advanced
  connection, connected cores and update, app data) sit in collapsed
  groups that open only when needed.
- Opening Settings no longer stutters: connected-core status (running
  `aether --version` and reading the Psiphon list) moved out of the
  dialog constructor and the UI thread and runs in a separate thread
  after the window shows; system-theme detection is cached too.
  Dialog build+show time in the probe fell from 0.223 to 0.092 seconds,
  and warm from 0.067 to 0.039 seconds.

## 3.5.0 (2026-12-12)

- Structured extraction: page text is no longer flat — paragraph
  boundaries, unified headings (##), block quotes (>), lists, figure
  captions, italic/bold and explicit footnote markers [^n] are
  recovered from font spans and coordinates; repeated headers/footers
  and "Back to text" navigation links are removed, glued words
  (antiSemitism), ligatures and spaced ellipses are fixed, and
  two-column reading order is respected. For EPUB the native XHTML
  structure is read (headings, quotes, italics, markers and linked
  note text, TOC) and matched to the page. For PDF the text layer's
  health is measured (broken encoding, missing glyphs, ligatures,
  missing spaces): a healthy layer is used as text, a broken one in
  maximum-quality mode as a text+image hybrid reconciled in favour of
  the image, and scans are translated from the image; bookmarks/TOC
  and tables are read too. The image prompt became layout-aware
  (columns, headings, footnotes, headers/footers, tables, formulas,
  captions, lists, quotes, rejoining broken words and attaching
  footnote markers).
- The book-structure block is cleaned: endnote fragments and wrong
  TOC-like headings are no longer injected into every page's prompt;
  structure analysis uses the TOC/bookmarks and native EPUB headings.
- "Maximum quality" mode (the new default, switchable to "Fast" in
  Settings; with the user's current model, no pricier model): the
  second pass is economical and targeted — first a deterministic/cheap
  paragraph-by-paragraph verification, a clean page gets no second
  request and only suspect paragraphs are reviewed with a compact
  prompt (impossible alignment or a mostly-suspect page: full review
  of that chunk); a book-wide glossary of terms and proper names
  (deterministic candidates + an AI structure pass) is applied on
  every page; deterministic omission/addition verification (numbers,
  footnote markers, headings, paragraphs, length) keeps the better
  version; richer context (current chapter + glossary + names +
  previous page tail) and broader deterministic Persian writing polish
  (soft-hyphen removal, ZWJ/ZWNJ fixes and measured glued compounds).
  The glossary and book structure are built once and cached in the job,
  not rebuilt per page. Fast mode is the previous single-pass path.
- Gemini model fallback is no longer silent: when the fallback model
  is used it is reported in the app status at once, and it can be
  turned off in Settings.
- The Aether core was updated to v2.5.0 (same 3.5.0 set, no version
  number change): the official release binary was verified against its
  published SHA-256, both the vendor copy beside the exe and the copy
  inside the package were refreshed, and the core updater reports the
  new version as "up to date". Aether's new capabilities (h3 foreign
  exit with a Psiphon handshake and gool exit-country selection) were
  measured for real: gool with NAT64 gave all four countries
  GB/NL/FI/US exactly (warm establishment 3.7 to 4.7 seconds, response
  0.58 to 0.95 seconds), and h3 with a German handshake was slower and
  Psiphon-dependent.
- Route ladder (same 3.5.0 set): first the normal route (the user's
  own internet) is tried for that provider; if it is blocked/refused
  (403/451/429/outage), the gool-GB country-exit step comes up with the
  translator's own Aether and the same provider is retried from the GB
  exit; if that also fails, the previous WARP attempts and finally the
  Psiphon chain. The tunnel comes up only when needed and no tunnel
  stays on without reason in the normal state; the "Secure connection"
  pill still belongs to the current provider and shows the exit
  country (GB) on the country step. Cold gool identity registration is
  one-time, with its own time cap and a foreign-exit preparation
  message; a previous successful attempt's recipe no longer comes
  before the country step.

## 3.4.19 (2026-12-12)

- Translation timeouts: the OpenAI-compatible engine now receives the
  response as a stream and shows live progress; upstream silence ends
  with first-content/stall caps and a clear error, and a timeout is not
  retried, so a fruitless 600-second request is not repeated. The
  tunnel-manager lock for the local route has a cap and IP detection
  happens outside the lock. In localhost-tunnel mode, fixed port 1844
  belongs to the Psiphon HTTP listener and the main WARP proxy does not
  sit on the same port, so Aether does not die from a port conflict;
  direct mode also no longer waits behind a running tunnel ladder.
- The default Gemini model became `gemini-4-hydrogen`; profiles on the
  previous default migrate, and a manual user choice is left untouched.
- Extraction and translation quality: prompts and QC state the
  half-space, footnote, ellipsis, in-text heading and book-title rules
  explicitly; extraction separates glued footnotes; deterministic
  Persian writing polish fixes real output defects; the page image is
  read at higher resolution; AI structure and a larger context tail
  became defaults; in-text headings stay in place in the output and
  HTML.
- Connected-core updates: a new Settings section for the Aether core
  and the Psiphon server list; upstream version check, download through
  the app's own tunnel or directly, Aether SHA-256 and Psiphon-list RSA
  signature verification, backup before replacement, health test after
  replacement, and on failure recovery of the previous version plus a
  clear message to download and install the latest app version. The
  signed Psiphon list is bundled with the app so the first Psiphon
  connection does not depend on downloading the list; the update target
  is the vendor folder beside the installed exe, not PyInstaller's temp
  folder; closing the tunnel to swap a core keeps the manager
  restartable so the health test and the next connection come up.

## 3.4.18 (2026-12-11)

- The six open 3.4.17 items: (1) Sidecar task removal from session 1:
  Aether migration killed the sidecar, but `schtasks /delete` from
  session 1 got "Access denied" and the `9router-tunnel` task (23:59
  trigger) stayed and revived the sidecar; `_delete_task()` now tries
  four methods in order (direct, `Unregister-ScheduledTask` via
  PowerShell, a one-shot interactive `kaman-del-sidecar` task, a helper
  task with the highest privileges `/rl HIGHEST`) and checks each
  method's result, and `migrate_sidecar()` deletes the task even when
  the sidecar Aether is not currently alive, with `ok` true only when
  the ports are free and the task is deleted. Live probes showed an
  interactive helper task also gets "Access denied" and only
  `/rl HIGHEST` deletes, while creating an elevated task from session 1
  is itself denied and disable is denied too; so if the task remains,
  migration renames the sidecar launchers (`9router-with-tunnel.cmd`
  and `9router-tunnel-aether.cmd`) to `.disabled` (not deleted) so the
  23:59 task has nothing to run; deleting the task itself needs an
  elevated token — the user manually, or running the app as
  administrator. (2) Tunnel down: a translation hung on a dead tunnel
  for 9.5+ minutes with no error, the pill stayed on "Secure
  connection" for about 13 minutes and "last checked" froze, because
  the monitor tick only probed the live proxy when the system IP had
  changed and `_emit` only stamped the time on ensure/teardown paths;
  now `_emit` stamps "last checked" on every publish and stores
  `last_status`, the monitor probes the proxy live on every tick, a
  dead proxy is killed and errored at once (pill "Secure connection
  failed" + a "Retry" button) and rebuilt once (success: the pill
  returns; failure: the error stays and a 120-second pause prevents a
  rebuild loop; a silent fallback to direct never happens); the
  translation watchdog (`_run_with_tunnel_watch`) runs the request in a
  daemon thread and, if the monitor declares the tunnel dead
  mid-request, ends at once with a clear "tunnel dropped" error instead
  of after the 600-second socket cap. The watchdog also probes tunnel
  liveness directly (the Aether process + the proxy port), so a stale
  monitor status cannot hide a dead tunnel; the monitor tick has a
  staleness guard (a last publish older than ~100 seconds with a
  "Secure connection"/"Direct" status moves the pill to error with the
  Retry button, while "Checking" is left alone because a ladder may be
  coming up); monitor-thread start/end/error and lock contention are
  logged to tunnel-monitor.log instead of being swallowed; and ticks,
  retries and re-evaluations spawn fresh threads even if a previous
  thread is stuck (a finished thread's reference is released only after
  isRunning()==False; concurrent access is controlled with a
  non-blocking lock). Root cause of the stuck thread, proven live with
  tunnel-monitor.log: an orphaned Psiphon child stays alive after
  Aether dies, listening on the proxy port but never answering — a
  black hole urllib's socket timeout does not stop — and later, the
  Psiphon child inheriting Aether's stdout pipe made the drain thread
  stick in readline() holding the BufferedReader lock, so
  proc.stdout.close() in `_kill_proc` deadlocked before the error emit
  and before reaping Psiphon. Fixes: `verify_proxy` uses
  `_http_get_bounded` (daemon thread, waits at most timeout+2 seconds);
  the dead-proxy branch reaps the orphaned Psiphon with the tunnel; and
  in `_kill_proc` Psiphon is killed first so the pipe gets EOF and the
  drain thread ends, and stdout is no longer closed explicitly.
  (3) PyInstaller launcher lingering after close (5.8+ minutes; the old
  build 1-2 seconds): the child had died at once but the bootloader's
  "Failed to remove temporary directory" Warning dialog stayed open and
  the launcher waited for a user click; fresh close probes (WM_CLOSE
  to the main window only, and to the main plus hidden bootloader
  windows) both died cleanly in 5 seconds, so the normal path is
  healthy; `closeEvent` now reads `stop()`'s result and, if Aether or
  its Psiphon is still alive after the 8-second settle, takes one extra
  bounded round. (4) Iranian tunnel exit (104.28.214.168): live exit
  probes (WARP with the app's own command, Psiphon JP, direct) against
  Gemini and OpenRouter — results in the probe report. (5) Pill with
  Gemini via the GUI: all 7 dropdowns (5 in the Settings dialog + 2
  language selectors in the main window), the pill and the retry button
  now have unique `objectName` and `accessibleName` values (before,
  three identical unnamed dropdowns made agent-desktop report
  `AMBIGUOUS_TARGET`). (6) Stale Settings dialogs: `open_settings`
  re-reads the config from disk before building the dialog, a second
  open dialog is not created (the open one is raised), and `save()`
  takes non-dialog keys from a fresh disk read so a stale snapshot
  cannot restore an old value. The 3.4.16 regression and the "Tunnel
  for localhost" option are healthy (OFF/ON/OFF with real translation
  in the live probe).

## 3.4.17 (2026-12-11)

- A "Tunnel for localhost" option in the Connection tab (user order
  2026-12-11, built immediately): a general, optional localhost option
  — not specific to 9Router (the user chooses whether the tunnel is on
  or off for localhost). Off by default — the local tunnel never turns
  on by itself, and direct mode always wins over it. When on: the
  translator keeps its own tunnel up even with a local engine (the
  `ensure()` path for local was opened; before, "a local server never
  needs the tunnel" and the tunnel did not come up), local services
  (9Router on localhost:20128) are restarted with that tunnel's HTTP
  proxy so all their upstream traffic goes through the tunnel, and the
  pill shows "Secure connection" for a local engine (not "Direct");
  the intermediate "Checking" state is kept too. The app's own engine
  still connects directly to localhost (empty proxy — 127.0.0.1 does
  not come back to the user from the tunnel exit) and local-tunnel
  verification uses only public destinations. The tunnel HTTP proxy is
  pinned to fixed port 1844 (the last port of the translator's range)
  so a tunnel rebuild (IP change, monitor) does not require restarting
  the local service; if 1844 is taken, the ladder continues with a free
  port and the app reconnects the local service to the new address.
  When the tunnel goes down there is no automatic fallback to direct —
  9Router on the dead proxy gives a clear error (`fetch failed`) and
  the pill shows the state. Turning the option off stops the tunnel
  and returns 9Router without a proxy (direct). Closing the app also
  returns 9Router — if we started it with the tunnel proxy — to direct,
  so it is not left on a dead proxy after closing. The previous
  temporary sidecar setup (a separate Aether on 1851-1854 + the
  `9router-tunnel` task) is cleaned up on this version's first run
  (task deleted, sidecar Aether killed, 9Router started direct), after
  which the translator's managed tunnel is the only tunnel; two
  parallel tunnels do not remain. 9Router management lives in the new
  `local_router.py` module (no Qt; finding node and cli.js, separate
  stop/start with no CMD window, counting upstream connections for the
  probe). This version's probe crash was fixed (two crashes at 18:35
  and 18:36, `0xc0000409` in `Qt6Core.dll` — dump analysis and
  disassembly proved a `qFatal` in the thread destructor: "QThread:
  Destroyed while thread is still running"): the `_LocalRouterWorker`
  reference (startup and sync) was released in the `done` slot, while
  the thread was still exiting; now the reference is released only on
  `finished` (`deleteLater` + sender-identity check) and `done` only
  records state; 5 new regression tests.

## 3.4.16 (2026-12-11)

- The "Automatic whole-book translation" dialog, five fixes the user
  found while testing 3.4.15: (1) The "Whole book" and
  "Continue/start over" options are two independent choices, not four
  options in one list — before, all four radios had the same parent
  and Qt made them one pseudo-exclusive group: "Whole book" and
  "Continue..." could be ticked at once, clicking "Specific range"
  silently unticked "Continue", and "Start over" cleared the range;
  now two separate QButtonGroups keep each dimension independent and
  the labels state the difference ("Whole book — only untranslated
  pages are translated (113 pages)", "Start over (the previous save is
  deleted and translated anew)"); the emoji at the start of the
  continue-info line was also removed because it rendered as a blue
  square resembling a ticked checkbox. (2) The "Delay between
  requests" value fell to the left with the spinbox suffix and went
  under the arrows (the QLineEdit right alignment had no effect under
  the app style; pixel probe) — the "seconds" unit is now a separate
  label beside the spin and the number is right-aligned like the other
  two spins. (3) The translation-start header shows this run's real
  range: with "Continue" it is the first unfinished page (with 56
  consecutive saved pages, 57 — not 56), not page 1. (4) The "Separate
  the app connection from the system VPN" section was removed from
  Settings entirely (issue 6, replacing issue 4, which was making that
  combo two-state): the user saw in Kamand that this section says the
  same thing as "Connection mode"; so the label, combo, hint and
  related reset were removed and the old stored value (auto/on/off) is
  ignored. Correct behaviour is tied to the connection mode: the
  tunnel process (aether) is always spawned without the system VPN's
  proxy variables — the same behaviour separation-on had — because the
  tunnel is only built when actually in use; in direct mode there is no
  tunnel for separation to mean anything. The direct probe and IP
  detection also bypass the system proxy variables, as before with
  separation on. (5) The "Secure connection" badge became dependent on
  the current provider: before, a tunnel up for the previous provider
  returned the same route for every next provider and the pill stayed
  on "Secure connection" even when the new provider was directly
  reachable; now the manager remembers the decided route per
  provider/address/mode and, when the provider changes, re-probes its
  direct reachability — fresh direct means tearing the tunnel down and
  a "Direct" pill, blocked means keeping the same tunnel. The periodic
  monitor also no longer probes a fixed Gemini (it takes the current
  provider) and saving settings re-evaluates the route for the new
  provider immediately after saving. A local server and a manual proxy,
  which never go through the tunnel at all, set the pill to "Direct" at
  once (before, the pill stayed on the previous provider's "Secure
  connection" because resolve_proxy returned without ensure and the
  manager emitted no status).

## 3.4.15 (2026-12-11)

- The "Failed to remove temporary directory" warning when closing
  3.4.14: after the Python process died, an orphaned aether (PID 11812)
  and its Psiphon child (PID 6608) stayed alive and, because their
  image was inside `_MEI000017982`, the bootloader could not delete the
  temp folder (the Warning dialog stayed open; handle64 proved no other
  file handle held _MEI, and killing the orphans freed the folder).
  Causes: (1) `stop()` only fired taskkill and did not wait for death;
  (2) the Psiphon child is not killed by taskkill /T (3.4.11 history);
  (3) `stop()` did not tell a running ladder to stop, so the ladder
  built a fresh aether after the kill; (4) the aether binary ran from
  inside _MEI. Fix: `stop()` now requests a soft cancel, sets the
  shutdown flag, waits for the process's real death, closes the stdout
  pipe, kills our own Psiphon separately with its parent and settles
  for up to 8 seconds (returning whether anything remains);
  `run_attempt` does not spawn during shutdown and `ensure()` does not
  start a new ladder; `closeEvent` first requests `request_stop()` and
  waits up to 10 seconds for a monitor tick; `atexit` also kills the
  tunnel on exits without closeEvent; and in the installed run, aether
  is taken first from the copy beside the exe
  (`{app}endorether`), not from _MEI — so even a leaked child
  cannot block _MEI deletion. Kamand's Psiphon (a different parent) is
  never touched.

## 3.4.14 (2026-12-11)

- Two bugs the user found while testing 3.4.13: (1) CMD windows kept
  opening and closing while the app opened and worked — all 6
  `subprocess.run` calls in `tunnel.py` (powershell/tasklist in
  `_system_vpn_active`, taskkill in `_kill_proc` and
  `_reap_stale_psiphon`, powershell in `_list_psiphon_processes`,
  tasklist in `_parent_is_live_aether`) lacked `CREATE_NO_WINDOW`; now
  all take the new `_no_window_kwargs()` helper (`_spawn_attempt` and
  `launch_key_page` already had it). (2) The status pill wrote "Direct
  connection" at startup although nothing had been detected yet — the
  initial state and the `checking` state are now "Checking" (the new
  `tunnel_status_checking` string + tip, in Persian and English), and
  after the first monitor tick the real state (direct/tunnel/secure) is
  shown.

## 3.4.13 (2026-12-10)

- OPS-13 (3.4.11 probe): the key-page tunnel did not come up for a
  local engine — `ensure()` returned silently with `is_local` and no
  aether was spawned; the page did not open in 600 seconds. New
  `key_page_tunnel_provider()` function in `tunnel.py`: when the engine
  is local, the key-page tunnel is built and verified with Gemini
  (remote); the key page is always remote and its tunnel is not
  provider-based. A remote engine is unchanged.
- OPS-14 (3.4.11 probe, from 3.4.12): after a full ladder failure, the
  periodic monitor pauses 120 seconds so the pill stays on "Secure
  connection failed"; an explicit user retry and a fresh settings save
  bypass the pause.

## [3.4.12] - 2026-12-10

### Fixed

- OPS-14 on the 3.4.11 probe failed on one assertion
  (`pill_state_consistent`): the failure dialog itself worked and
  the tunnel failed in 8.7 s (was 146.9 s), but the pill still
  showed "Connecting securely..." when sampled — the 45 s monitor tick
  had already started a fresh ladder after the failure, so the
  pill was mid-retry instead of in a terminal state. Root cause:
  fail-fast (3.4.11) shortened the ladder from ~500 s to ~40 s,
  turning the monitor's retry into a hot loop. Now the periodic
  monitor waits 120 s after a full ladder failure before building
  a new ladder, and the pill stays on "Secure connection failed" (retry
  button visible) during the wait. Explicit user actions bypass
  the wait: the retry button, the key page, translation, and any
  fresh settings save. A cancelled ladder sets no wait.

### Tests

- New `TestFailureCooldown` regression tests in
  `test_tunnel_340.py`: the monitor holds the error state during
  the wait, retries after it expires, a settings save clears it,
  a direct forced `ensure()` bypasses it, and a cancelled ladder
  sets no wait.

## [3.4.11] - 2026-12-10

### Fixed

- GUI probe of 3.4.10 (10 items: 5 pass, 4 fail, 1 blocked) never
  brought the tunnel up, although recipe-first (3.4.10) worked:
  every Psiphon attempt died at init with
  `tryDatastoreOpenDB failed: timeout` and aether exited, so the
  ladder fell through to the geo-blocked WARP attempts. Root cause:
  the Psiphon child of the successful 16:04 run (PID 1236, parent
  aether 24896) survived when its aether was killed at the end of
  the run and held the Psiphon datastore lock in
  `aether.toml-psiphon\` for ~2.5 hours; headless runs worked only
  because they used the default data dir (a separate datastore).
  Now `run_attempt()` reaps stale `psiphon-tunnel-core.exe`
  orphans before spawning any Psiphon attempt — only our own
  binary (`vendor\aether\pt\psiphon-tunnel-core.exe`, repo copy
  and frozen `_MEI` extraction alike) and only when the parent is
  not a live `aether.exe`, so PattN/Kemend children (own folders,
  live parents) are never touched. Measured after killing the
  orphan by hand: chained Psiphon comes up in ~15 s with a JP
  exit (139.162.101.14), Gemini 404 (reachable, not geo-blocked),
  Google 204.
- `run_attempt()` also fails fast when the aether process dies:
  it no longer spends the full 15 s verify budget probing a dead
  process (`verify_proxy()` takes an `alive` check and returns
  as soon as the process is gone), and a failed attempt now logs
  its error plus aether's last error line instead of a bare
  "did not work".

### Tests

- New `TestStalePsiphonReap` regression tests in
  `test_tunnel_340.py`: only our binary with a dead (or
  non-aether) parent is killed, a live-aether parent and a foreign
  binary are spared, enumeration failure and non-Windows are
  no-ops, `run_attempt()` reaps before a Psiphon attempt,
  `verify_proxy()` stops without probing when the process is dead,
  and `run_attempt()` returns "process exited" without verifying
  when the process is already dead.

## [3.4.10] - 2026-12-10

### Fixed

- Cold tunnel startup took 320–480 s (single-save auto+psiphon:
  320.5 s in PILL-TEARDOWN, 448 s and 480 s in earlier runs,
  465.7 s in the OPS-25 setup) while Kemend brings the same chain
  up in ~60 s. Root cause: the ladder always started from the top
  — five WARP-only attempts that never answer on this network —
  and only reached Psiphon last, even though `_save_recipe()` has
  written the winning attempt to `recipe.json` on every success
  since 3.4.0 and `_load_recipe()` was never called anywhere. Now
  `attempts()` reads the recipe and moves that attempt to the front
  of the ladder (no duplicates); no attempt is removed, so the full
  ladder stays as fallback, and a missing/corrupt/unknown recipe —
  or a Psiphon recipe while Psiphon is off in settings — leaves the
  order unchanged. Expected cold startup when the recipe says
  `psiphon`: ~60 s (the Psiphon attempt itself, same recipe Kemend
  uses), instead of ~320–480 s burning the five dead WARP-only
  attempts first.
- TWO-STEP (run2h): the second save (psiphon=True) only landed in
  the file while the ladder started by the first save (auto,
  psiphon=False) kept running its BASE-only list — it never came
  up in 603 s even though the aether child was alive. Root cause:
  `apply_settings()` stored non-direct settings and returned
  without touching the running ladder, which had built its attempt
  list at start. Now a save that changes a ladder key (mode,
  psiphon, region, isolation) while a ladder holds the lock in
  another thread calls `request_stop()`, so the next refresh tick
  builds a fresh ladder with the new settings; when no ladder is
  running the save just lands, and when nothing changed the save
  just lands too, so unrelated saves never disturb a running
  ladder. The direct path (teardown, 3.4.8) is untouched.

### Tests

- New `TestRecipeFirstLadder` regression tests in
  `test_tunnel_340.py`: Psiphon recipe moves first (full ladder
  kept, no duplicates), a middle attempt moves first, an
  already-first recipe keeps the order, unknown/missing/corrupt/
  non-dict recipes keep the order, a Psiphon recipe is ignored
  while Psiphon is off, and `ensure()` starts with the recipe
  attempt. New `TestDirectTeardown` tests: a non-direct save that
  flips Psiphon while the ladder holds the lock cancels it and the
  next `ensure()` works with the fresh settings, while an unchanged
  non-direct save does not cancel anything.

## [3.4.9] - 2026-12-10

### Fixed

- OPS-27 (run2g): typing an invalid custom key-page address
  ("not a url", or non-local `http://…`) into the settings field
  never showed "the key page address is not valid" — the browser
  opened instead and the status said "the key page opened".
  Root cause: `SettingsDialog._collect()` returned the typed
  `key_url` only in the flat field while `profiles[openai].key_url`
  kept the last saved (valid) value (shallow copy shared the
  profiles dict), and `key_page_url_for()` prefers the profile slot,
  so validation saw the stale saved URL while `launch_key_page`
  received the flat typed garbage and opened Chrome with it. Now
  `_collect()` deep-copies the profiles and syncs the active slot
  from the freshly read fields (the same sync `save_config`
  performs), so validation and launch see the typed address; and
  `launch_key_page` refuses an invalid OpenAI custom URL itself
  (defense in depth — no browser is ever opened with it). New
  regression tests: `TestChromiumLaunch` launch-level refusal for
  both invalid halves plus a valid-https control, and dialog-level
  `_collect` / get-key-click tests proving the bad-URL message shows
  with the tunnel already up and no launch happens.

## [3.4.8] - 2026-12-10

### Fixed

- PILL-TEARDOWN (run2f): saving `direct` never tore the tunnel
  down — the aether child stayed alive for 320 s after a confirmed
  direct save and the pill stayed on "secure connection".
  Root cause: no path from the settings save to the tunnel manager
  existed. `SettingsDialog.save()` only wrote the config file,
  `on_settings_saved()` never touched the manager, and the 45 s
  refresh timer called `manager.refresh()` with no config, so
  `_refresh_locked()` only ever read the manager's own stale
  `_settings` (`mode=auto` from the last `ensure()`). Its
  kill-the-child branch was never reached. Now
  `TunnelManager.apply_settings()` is called from
  `on_settings_saved()` and tears the child down immediately (pill
  flips to "direct" on the same save); `refresh()` accepts the
  current tunnel config so the periodic tick stays in sync too,
  and if an `ensure()` ladder is in flight in another thread the
  settings are still stored at once, the ladder is asked to stop,
  and the next tick finishes the teardown. The teardown itself is
  one shared `_teardown_locked()` used by the direct branches of
  `ensure()` and `refresh()`.

### Tests

- New `TestDirectTeardown` regression tests in
  `test_tunnel_340.py`: direct save kills a live child and flips
  the state to `direct`, the refresh tick with a direct config
  kills it too, a bare `refresh()` honours stored direct settings,
  the in-flight-`ensure()` case stores the settings and finishes
  on the next tick without blocking, and a non-direct save leaves
  the tunnel up. `test_v3.py` window-title check now follows
  `APP_VERSION` instead of the hardcoded `3.4.3`.

## [3.4.7] - 2026-12-10

### Fixed

- OPS-23 (run2d/run2e): with a manual proxy set and the engine on
  OpenAI, clicking "Get key" started the tunnel worker ("connecting
  to the secure connection") and Chrome never opened. `key_page_proxy`
  only honoured the manual address for Gemini, so with provider
  `openai` it returned `('', 'none')` and the UI fell through to the
  tunnel. The manual address is the user's own local proxy and the
  key page opens in the browser, not in the translation engine, so it
  now applies to every provider: the key-page browser opens directly
  with `--proxy-server=<manual proxy>` and the tunnel is never
  started. Engine traffic routing (`resolve_proxy`,
  `ensure_tunnel_forced`) is unchanged — the manual proxy stays
  Gemini-only there.

### Tests

- New OPS-23 regression tests: OpenAI + manual proxy with the tunnel
  down returns `manual` without bringing the tunnel up, the manual
  address now wins for Anthropic too, and a malformed manual address
  reports `bad_manual` for OpenAI as well.

## [3.4.6] - 2026-12-10

### Fixed

- Batch translation through the local opeeen server failed with
  `Extra data: line 1 column 12289 (char 12288)`: the server
  returns a complete JSON document followed by trailing bytes
  and the OpenAI-compatible engine parsed it with strict
  `json.loads`. `_post` now takes the first document with
  `JSONDecoder().raw_decode` (same for the `/models` discovery
  parse) and retries a genuinely corrupt/truncated body instead
  of surfacing a raw `JSONDecodeError` as an unexpected error.
- Key-page tunnel budget raised from 120 s to 240 s: the 3.4.5
  ladder needs ~200+ s to reach the chained-Psiphon fallback
  (~198-220 s; 160.9 s just before WireGuard in the diagnosis),
  so the 120 s budget could never get there (OPS-12 failed at
  152.6 s with "secure connection could not be established").
- The tunnel never came up in the GUI: `refresh()` held the
  plain `threading.Lock` while `_refresh_locked()` called
  `ensure()`, which re-acquires the same lock -- the 45 s GUI
  timer thread deadlocked on its first tick, the pill stayed
  "direct" forever, no translator aether child ever spawned,
  and every later `ensure()` (key page, test connection, batch)
  blocked until its own watchdog fired. The manager lock is
  now a re-entrant `RLock`.

## [3.4.5] - 2026-12-09

### Fixed

- Auto connection mode (TUNNEL-AUTO) could never reach the Psiphon
  fallback: the ladder burned its whole 240-second budget on the
  first MASQUE attempts (20.2 + 86.9 + 86.4 + 52.5 s in the
  2026-12-09 diagnosis) while the Psiphon egress — the only one
  Google accepts for Gemini — sits 14th of 17 SNI slots. Three
  changes: a deterministically rejected route now fails fast
  instead of burning five slow verification rounds (provider
  403/451 geo-block, or three verification rounds with zero
  responses from any target); a geo-blocked egress no longer
  rotates SNIs within the same attempt (the WARP egress does not
  change with the SNI); and 60 seconds of any overall budget are
  reserved for the chained-Psiphon fallback so the ladder always
  reaches it.
- Tunnel verification could accept a geo-blocked egress when the
  provider probe timed out while the tunnel was still coming up
  and a generic target then answered: with a strict provider,
  verify now requires the provider root itself to answer once
  without a geo-block before any generic target can pass it.

### Tests

- New regression tests for the auto-ladder fast-fail, geo-block
  SNI skip, Psiphon budget reserve, and strict-provider
  verification; fixed three stale tunnel-settings expectations
  left behind by the 3.4.4 isolation option.
## [3.4.4] - 2026-12-09

### Fixed

- Corrupt or empty files no longer open silently as a 0/0-page book; opening one now shows a clear error dialog (OPS-17).
- When the provider itself rejects a tunnel egress with HTTP 403/451, that route is now rejected and the ladder tries the next egress (Psiphon fallback) instead of stopping at the first tunnel that merely connects.
- MASQUE now connects to a fixed known-good peer, so the tunnel comes up in seconds instead of scanning for a gateway.

### Added

- Connection-isolation option ("Isolate the app connection from the system VPN"): Automatic detection (default, isolates only when needed, e.g. when a system VPN is on), Isolate from the system connection (always), Off (never; the app uses the system connection).

## [3.4.3] - 2026-12-09

### Fixed

- Gemini with a custom loopback gateway (e.g. a local mock at
  http://127.0.0.1:PORT) no longer fails with HTTP 503 on machines with
  an OS-wide proxy: the engine now passes `trust_env=False` to the
  SDK's HTTP client for loopback base URLs, so the request reaches the
  gateway directly instead of being routed to the system proxy.
- After visiting Anthropic (default mode), the Base URL field stayed
  disabled when switching back to OpenAI/Gemini; leaving Anthropic now
  re-enables it.

## [3.4.2] - 2026-12-08

### Fixed

- Closing the Settings dialog while the secure connection was still
  being established no longer risks a Qt crash ("QThread: Destroyed
  while thread is still running"): closing is now deferred until the
  connection thread finishes, and the dialog closes right after.
- The "Get key" connection now has a 120-second overall cap (was
  theoretically ~30 minutes with no feedback), shows progress after
  each failed attempt ("Attempt 2 of 7: ... did not answer"), and has
  a Cancel button.
- Brave, Opera, and Vivaldi are now recognised as Chromium browsers
  and open the key page with the same flags as Chrome/Edge, instead
  of falling back to a manual address.
- The secure browser window no longer shows Chrome's first-run
  welcome page (`--no-first-run --no-default-browser-check`).
- "Clear secure-window sign-ins" now asks for confirmation first,
  and reports "nothing to clear" when the profile folder does not
  exist instead of claiming it was cleared.
- "Open without secure connection" now re-validates the key page
  address instead of silently doing nothing on a bad address, and
  the key page opened mid-connection is always for the engine that
  was active when "Get key" was clicked.
- A malformed manual proxy address is rejected with a clear message
  instead of being passed raw to the browser, where the key page
  would silently fail to load.
- When the default browser differs between http and https, the https
  one is now used (the key page is always https).
- Removed a duplicated settings line (no behavior change).

### Tests

- Two tunnel tests no longer depend on the untracked Aether binary
  in the working tree; the fake-Aether helper normalises CRLF line
  endings so its shebang works on Linux checkouts; the DPAPI-only
  encryption checks are now platform-aware (DPAPI on Windows,
  labelled base64 elsewhere) and the DPAPI-failure section is
  skipped off Windows.

### Notes

- Confirmed behavior (no change): manual proxy still wins over the
  tunnel, which wins over direct, for both engines and the key page
  (spec section 8.1 decision); the secure-connection address row
  refreshes when the Settings dialog is shown.

## [3.4.1] - 2026-12-08

### Added

- "Get key" button in Settings, under the key field: opens the provider's key page in the browser through the app's own secure connection, so the page loads with no VPN of your own. Gemini opens Google AI Studio, Claude opens the Anthropic console, and a custom OpenAI-compatible server opens the key page address you saved once for that engine (the button only appears for custom servers once an address is saved).
- Chrome and Edge open the key page in a separate window with a dedicated, persistent browser profile (`browser-profile` under the app data folder), so the tunnel flag is actually applied even when the browser is already running, and your Google sign-in there is kept for next time. The advanced section always shows the secure-connection address (copyable) for manual browser setup, and a button to clear the secure window's sign-ins.
- Firefox (and any unrecognised browser) gets a manual fallback: the dialog shows the secure-connection address plus short setup guidance instead of touching the Firefox profile.
- Per-engine key page address (`key_url`), stored with the engine's own profile like its key and model, so it never leaks between engines; old configs migrate silently with an empty address.

### Changed

- The key field label is now "Key:" ("کلید:") instead of "API Key:".
- Manual proxy precedence stays as it was for the engines: your own manual proxy wins over the tunnel, which wins over a direct connection — the key page follows the same order.
- The "Get key" button never saves your settings, and launching the browser always uses an argument list (never a shell command).

### Notes

- Honest limit: the button only gets the key page to load. Phone verification, account verification, and payment are still yours — Google may ask for a one-time mobile QR check before creating a key, and Anthropic requires phone verification plus a prepaid balance before a key works. The tunnel changes your network path, not your account.

## [3.4.0] - 2026-12-08

### Added

- Built-in secure connection (Aether tunnel) for all three engines — Gemini, Anthropic Claude, and any custom OpenAI-compatible endpoint that is blocked: when a provider is unreachable from your own connection, the app reaches it through the bundled Aether core (WARP-based) with no VPN and no setup. Local servers (Ollama, LM Studio) always stay direct.
- Three connection modes, exactly like Kemend: **Automatic** (default — your own connection first, tunnel only when needed), **Always secure**, and **Always direct** (tunnel fully off). One switch ("Automatic secure connection") in Settings, with the modes in the advanced section.
- Psiphon inside the tunnel for a foreign exit IP when the tunnel's own exit is blocked for a provider (Psiphon is built into Aether core v2.4.0; the installer now bundles the `pt/` folder). Psiphon is on by default; the exit country is automatic, with an optional two-letter region in advanced settings.
- Per-provider tunnel verification: a route only counts when real traffic to that provider passes through the proxy — a tunnel that is up but geo-blocked for a specific provider is not accepted for it.
- Plain-words status line in the header (Direct / Secure connection / Connecting… / Could not connect securely / Offline) with a retry button when the secure route fails; if the tunnel cannot come up, the app falls back to a direct connection and says so — never silently.
- HTTP proxy support for the Anthropic and OpenAI-compatible engines (previously only Gemini had proxy plumbing), so all three engines — including custom endpoints — can use the tunnel with no new dependencies.
- The translator runs its own Aether instance on its own ports (1832–1844), with its own WARP identity and data folder, and never adopts or kills another app's tunnel — so it can run side by side with Kemend without either tunnel interfering with the other.

### Changed

- Manual proxy precedence is now explicit: your own manual proxy (Settings → Gemini proxy) wins over the tunnel, which wins over a direct connection.

### Notes

- The installer grows by about 47 MB (Aether core + Psiphon). The Aether binary (AGPL-3.0) and Psiphon (GPL-3.0) ship untouched beside the MIT-licensed app; see `THIRD_PARTY_NOTICES.md` for the license texts and the corresponding-source links.
- The license question is deferred to release time; this version stays MIT.

## [3.3.0] - 2026-12-02

### Added

- Anthropic Claude as a third translation engine (native Messages API, no extra dependency): enter an Anthropic API key and a Claude model ID in Settings (default `claude-sonnet-5-5`). It has its own per-engine memory for key and model, like the other engines, and Test connection works the same way.
- Configurable Base URL for the Anthropic engine: Settings offers a server choice for Claude — "Anthropic (default)" for the direct endpoint, or "Custom Base URL" for an Anthropic-compatible gateway if you do not want to call Anthropic directly. The address field is editable only in Custom mode; the choice and the custom address are stored per engine, validated, and used for the `/v1/messages` call.
- Cost estimate for Claude: before a long translation starts with the Anthropic engine, the app shows a rough token and USD estimate (from Anthropic's published per-token prices) and asks for confirmation when the estimate reaches $1 or more. Small translations start without the prompt.

## [3.2.3] - 2026-11-12

### Fixed

- OpenAI-compatible model discovery no longer takes the first advertised
  model blindly when a server reports capability metadata: on a
  multi-purpose gateway that lists embedding, speech or image models
  first, the translator could pick a non-chat model and fail
  mid-translation with a confusing error. Discovery now selects the first
  explicitly chat-capable model, and when no entry can be identified as
  chat-capable it stops with a clear message (English/Persian) asking for
  the exact model ID in **Settings -> Model** instead.
  (Report and implementation contributed by @yibeibingmrishi in #1 / #2.)

### Changed

- Model discovery policy: explicit chat-capability metadata decides when
  a catalog carries any. Catalogs with no capability metadata at all -
  the norm for local servers such as Ollama and LM Studio - keep the
  historical behavior of selecting the first advertised model, so local
  setups with a blank Model field work exactly as before.

## [3.2.2] - 2026-11-11

### Fixed

- The status bar no longer stays on screen forever: it appears while a
  translation (or a short feedback message such as "Copied") needs it and
  hides itself a few seconds after the app goes idle. A paused batch
  keeps it visible, since the resume/cancel buttons live in that bar.

## [3.2.1] - 2026-11-11

### Fixed

- UI language switching is now complete in both directions: the hint under
  the language selectors and the progress percent follow the UI language,
  and every engine error message (Gemini quota / API / safety-guard /
  no-response, local-server quota / HTTP / connection failures, model
  discovery, saved-key decryption) is written in the selected UI language
  instead of hardcoded Persian.
- Light theme readability: stronger borders, darker secondary labels and
  hints, and disabled controls that stay legible instead of washed out.
- The Copy button now confirms visibly: the status bar appears with a
  "Copied" message and the button itself shows "Copied" for a moment, so
  there is no need to click repeatedly to be sure.
- HTML export is a single self-contained file: page images are embedded
  in the HTML (compressed JPEG) instead of a separate `images/` folder
  that broke as soon as the file was moved or sent on its own.
- Export headings and page labels (TXT / Markdown / HTML) now follow the
  translation's target language rather than always being Persian.
- Save failures are no longer silent: all three export actions report
  write errors in a dialog, the current-page TXT export has the same
  busy guard as the other exports, and HTML export creates the output
  folder when it does not exist yet.

## [3.2.0] - 2026-11-10

### Changed

- Complete visual redesign of the interface in a quiet paper-and-ink
  language: flat surfaces with hairline rules instead of filled cards,
  one restrained accent colour, and neutral controls throughout.
- Reading panes now use a serif typeface for long-form book text.
- Action labels no longer carry emoji; the interface reads as a tool,
  not a chat window.
- No changes to translation logic, engines, formats or settings:
  this release is presentation only.

## [3.1.0] - 2026-11-01

### Added

- Arabic as a translation language: all directions among English, Persian
  and Arabic (en⇄ar, fa⇄ar) with academic system prompts and native
  output labels.
- Bilingual interface (Persian / English) with automatic RTL/LTR layout,
  switchable in Settings.
- Per-engine settings memory: base URL, API key and model are stored
  separately for Gemini and for OpenAI-compatible servers, and restored
  when switching back.
- Local-server guidance inside Settings (recommended models and the
  Ollama context-window note) for OpenAI-compatible engines.
- Test Connection now also verifies structured (JSON) output — what book
  translation actually needs — and warns about small local context windows.

### Changed

- The "model output could not be parsed" error now explains the likely
  causes (a model too weak for structured output, or a truncated reply)
  and the concrete fix for each.

### Fixed

- Settings dialog could grow taller than the screen and slide under the
  Windows taskbar; it is now height-capped with a scrollable body and
  always-visible action buttons.
- Switching engines no longer leaks one engine's model, API key or base
  URL into the other engine's fields.
- Truncated model replies (finish_reason "length") are now detected and
  reported as a context-size problem instead of a generic parse error.
- HTML export now follows the target language's direction (LTR for
  English targets) instead of always rendering RTL.
- A batch-killing crash when a model returned JSON fields as arrays or
  numbers instead of strings.
- A startup crash when the stored API key could not be decrypted (e.g.
  the config was copied from another Windows account); the key is now
  treated as empty instead of aborting the launch.
- The AI structure pass could write one book's template into another
  book's job when a second file was opened while it was running.
- Job files silently reused translations after the source file was
  replaced at the same path; a size/mtime fingerprint now starts a fresh
  job and keeps the old one as a `.bak`.
- Scanned pages returned their entire translation as the next page's
  context (now capped like text pages), and truly blank pages (e.g.
  chapter separators) were sent as paid image-translation requests.
- The QC pass could silently replace a page with a much shorter
  "correction"; the acceptance floor is now half the original length.
- Duplicate headings in the auto structure template (dedupe compared the
  raw text but stored the cleaned one).
- Exports raced a running translation; Save is now disabled while busy
  and Markdown/HTML guard against active workers.
- A document/job desync and file-handle leak when reopening files.
- Config writes were not atomic (a crash mid-write could wipe the API
  key); a corrupt config is now preserved as `.corrupt.bak`.
- Gemini transport errors and local-server connection failures bypassed
  the retry logic.
- The "delay between requests" setting only applied between pages; it
  now also applies between the chunks of a page.
- The settings template editor could not clear a book's template.
- Closing the window during a translation now cancels the workers and
  waits briefly for a clean shutdown.
- Light theme colors in Settings now keep helper text and section headings
  readable against the light background.
- Changing the app language now updates the main window immediately and
  preserves the open book and current translation view.
- `pydantic` is an explicit Gemini dependency and missing-install errors now
  explain how to install the project requirements.
- Frozen Windows builds preload the system ICU DLLs before the first Qt import,
  preventing unrelated ICU copies on `PATH` from breaking Qt startup.
- A fresh installation starts in Persian and follows the Windows system theme;
  light mode now paints the complete Settings content and scroll viewport.
- Leaving the model field blank on an OpenAI-compatible server now discovers
  its first advertised model through `/models`. Gemini keeps its default model.
- Arabic translation prompts now explicitly require Modern Standard Arabic and
  prevent unintended Persian or dialect mixing.
- Gemini errors now explain invalid keys, unavailable model IDs, and location
  or regional access restrictions in clear language.
- Gemini connection settings now accept an optional Gemini-native API gateway
  and an HTTP(S) network proxy; the Google SDK's system `HTTPS_PROXY` support
  also works. Temporary 500/502/503/504 and transport failures receive
  bounded exponential retries and a 90-second request timeout.
- The Gemini default is updated to `gemini-3.8-flash`; existing settings that
  still contain the app's former `gemini-2.5-flash` default migrate automatically.
- Gemini 3.6+ requests leave temperature at Google's recommended default, and
  partial `MAX_TOKENS` responses are rejected as truncated instead of saved.
- Book translations and context tails are now stored per language direction.
  Old jobs without language metadata are preserved and retranslated safely.
- EPUB cover images embedded as XHTML image blocks are now detected and sent
  through scanned-page translation instead of being silently skipped.

## [3.0.0] - 2026-10-10

### Changed

- Complete rewrite: the single-page translator became a full book-translation
  studio. Every line of code was rewritten and no v2 module was kept.
- Translation is now bidirectional — English ⇄ Persian.
- Whole-book automation and a quality pipeline for long documents.
- Encrypted in-app settings, and a fully RTL Persian interface.

### Added

- Encryption for stored settings, with the fallback reason written to
  `encrypt_fallback.log`.
- A button that opens the exact local data folder from Settings.

### Fixed

- Corrected the stale test-count badge and the English Quick start section.
- Removed the unused duplicate `icon..ico` asset.

## [2.0.0] - 2026-07-04

### Added

- Initial release: desktop translation of PDF and EPUB documents from English
  into academic Persian, using Google Gemini AI.
