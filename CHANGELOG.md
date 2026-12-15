# Changelog

## 3.6.18 (2026-12-15)

- Three owner reports fixed together. (1) Mouse cursor wrong again after saving settings: the settings dialog closes under a stationary mouse that is usually over a text panel, and the cursor refresh pushed and popped Arrow, leaving the visible OS cursor as Arrow even over the translation box - the one place the I-beam belongs - until the mouse crossed a widget boundary; the stored shapes were right, the visible one was wrong, exactly after a save. The refresh now pushes the shape that belongs under the mouse, the cursor contract (I-beam only in the translation box, arrow everywhere else) is re-asserted on settings save/close and on theme re-apply, and if it still does not hold the app tells the user to close and reopen it instead of continuing with a broken cursor. (2) Whole-book translation went to the next page before finishing the current one, for OpenAI, Claude and Gemini alike (parallel pages since 3.5.21: page 95 could be seen while 93/94 were still translating). Pages now translate strictly one at a time in order for every provider: a page is fully translated, saved and delivered before the next page starts, and the context tail chains from the previous page. (3) The tunnel dropping mid-book killed the translation. It now rebuilds itself - even when the using-tunnel flag was stale and the helper process dead, which the old forced-ensure mistook for "already up" - and the same page continues with a fresh engine on the correct route (a local engine stays direct to localhost with the tunnel only for the local service's upstream, on the same fixed port; other providers go through the new tunnel proxy), bounded to three recoveries per page so quota is never burned by an endless retry. The periodic monitor also no longer kills the tunnel under an in-flight request when its probe fails; if the tunnel is really dead the translation watchdog sees it and the rebuild-and-continue path handles it. No option was removed and settings/keys are untouched.

## 3.6.17 (2026-12-15)

- Saved API key, Base URL and model no longer disappear. Live cause: they were not failing to save - a settings-save test run earlier the same day overwrote the real config.json with its synthetic config (empty keys, a local test address, the default model), so the owner's stored values were gone at the next open. The test isolated APPDATA with os.environ.setdefault(...), which does nothing on Windows because APPDATA is always set. Every test now forces its own isolated APPDATA, and the app itself refuses to touch the real per-user config folder under a test runner (KAMAN_TEST_MODE / pytest / unittest): if APPDATA still points at the real Roaming folder there, the config is redirected to a throwaway temp folder. Saving also never drops a stored engine profile the incoming config does not carry, so one engine's saved key, Base URL and model survive saves made from a defaults-shaped config; a field the user deliberately clears is still cleared. Settings save, close/reopen and provider switching were re-proven end to end for all three engines with a test key in an isolated profile. No option was removed; the 3.6.16 cursor contract, 3.6.14 crash guard, 3.6.13 layout repair, 3.6.12 connection pill and 3.6.11 tunnel job guard are unchanged.

## 3.6.16 (2026-12-15)

- Mouse cursor fixed at the root, with the owner's contract kept: I-beam only inside the translation box, the normal arrow everywhere else, and settings text inputs keep their own I-beam. The running instance was proven to be 3.6.15, so the GitHub logic restored there really was what he saw: Qt puts an I-beam on every QTextEdit viewport at construction, so both read-only panels showed the typing cursor. The shape is now declared once at construction on each panel's viewport only (source arrow, translation I-beam) - never on the widget itself, so scrollbars and frames inherit the arrow - with no subclass, timer, whole-window sweep or event filter. Probes on this Qt build show Qt does not re-assert the viewport shape on enter/hover/move/press/drag/focus, theme/language change, show/hide, or settings open/close/save, so the earlier layered repairs were fighting a re-assertion that does not happen and only added flicker and inherited I-beams on scrollbars/containers. Selectable settings labels keep the arrow. Closing the settings dialog or returning from the file dialog now also forces Qt to recompute the OS cursor for the widget under a stationary mouse, so a stale shape from the closed dialog cannot linger. Selection/copy, the 3.6.14 crash guard, the 3.6.13 layout repair and every option are unchanged.
## 3.6.15 (2026-12-15)

- Mouse-cursor logic reverted, at the owner's order, to exactly the last GitHub release (3.4.15): both text panels are plain QTextEdit again and the app sets no widget cursor anywhere; the only cursor code left is the wait-cursor override during long operations, as in 3.4.15. Every later cursor repair is discarded (3.5.12 arrow on read-only panels, 3.5.13 hover re-assert, 3.5.14 post-settings enforcement, 3.5.22 whole-window sweep, 3.5.23 fixed-cursor subclass, 3.6.14 whole-window contract). Everything else is unchanged, including the 3.6.14 crash guard and the 3.6.13 layout repair.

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
- Deterministic output cleanup: citation markers stay attached in one consistent form, and measured Persian errors (بر مرور زمان, می‌آریم, خاطرات کودکانه, stray tashdid) are fixed in post-processing.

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

## 3.5.14 (2026-12-13)

- Fixed the typing cursor returning in the main window after uploading a file and opening/closing Settings: the arrow is now re-asserted after Qt's own mouse handling, and no I-beam is allowed anywhere in the main window.

## 3.5.13 (2026-12-13)

- Arrow cursor on the read-only source/output panels is now re-asserted on every mouse enter/move/hover; Qt's text control could bring the I-beam back after a while on Windows (3.5.12 set it only once). Text selection and copy unchanged.

## 3.5.12 (2026-12-13)

- نشانگر موس روی پنل‌های فقط‌خواندنی متن مبدأ و خروجی ترجمه دیگر
  به حالت تایپ (I-beam) درنمی‌آید و پیکان اصلی می‌ماند؛ نشانگر تایپ
  فقط روی ورودی‌های متنی واقعی تنظیمات است. انتخاب و کپی متن
  خروجی همچنان کار می‌کند.

## 3.5.11 (2026-12-13)

- Key page: the secure browser now disables QUIC (UDP bypassed the
  HTTP proxy and could reach Google with the direct IP), detects a
  still-open key-page window running with a stale connection and asks
  to close it instead of silently reusing it, and verifies the tunnel
  exit country before opening the page (blocked exit forces the route
  ladder once, otherwise a clear message).

## 3.5.10 (2026-12-13)

- «اتصال امن برقرار نشد» وقتی فایل‌های هویت اتصال امن مالکشان Administrators مانده و کاربر عادی حتی جابه‌جایشان هم نمی‌تواند بکند، دیگر نردبان را نمی‌کشد: همهٔ تلاش‌ها (gool و h3 و h2 و بقیه) به زیرپوشهٔ هویتیِ متعلق به کاربر در همان پوشهٔ aether می‌روند و اتر آنجا هویت تازه می‌سازد؛ انتخاب ثبت می‌شود تا اجرای بعدی همان هویت گرم را ادامه دهد و فایل‌های قفل‌شدهٔ اصلی دست نمی‌خورند.
- برنامه تک‌نمونه‌ای شد: اجرای دوم — حتی نسخهٔ دیگری با نام exe متفاوت — نمونهٔ دوم با تونل دوم نمی‌سازد؛ پنجرهٔ موجود جلو می‌آید یا با پیام روشن بسته می‌شود. موتکس نام‌دار مستقل از نام exe و نسخه است.

## 3.5.8 (2026-12-13)

- اصلاح گیر کردن «در حال بررسی» و تست اتصال: فایل‌های هویت اتصال امن اگر از اجرای elevated قبلی با مالک Administrators مانده باشند، پیش از نردبان کنار گذاشته می‌شوند تا اتر هویت تازه با مالکیت کاربر بسازد (علت Access is denied). نردبان مسیر سقف کلی دارد و بعد از دو مرگ پیاپی با همان خطای محلی با خطای روشن تمام می‌شود، نه بعد از هشت‌ونیم دقیقه.

## 3.5.7 (2026-12-13)

- گزینهٔ «بازنشانی به تنظیمات پیش‌فرض» به تنظیمات اضافه شد، هم‌تراز با کمند: با تأیید روشن، همهٔ گزینه‌ها به پیش‌فرض برمی‌گردند (تم و زبان هم)، ولی کلیدهای API، آدرس‌های سرور و پروفایل موتورها حفظ می‌شوند و مدل Gemini روی gemini-4-hydrogen می‌نشیند. نتیجه همان لحظه روی دیسک ثبت و در همان پنجره نشان داده می‌شود.

## 3.5.6 (2026-12-13)

- مهاجرت مدل Gemini کامل شد: پروفایل موجودی که روی هر مدل قدیمی شناخته‌شده مانده باشد (از جمله gemini-3.6-flash که دستی انتخاب شده باشد) هنگام بالا آمدن به gemini-4-hydrogen ارتقا پیدا می‌کند و روی دیسک ثبت می‌شود؛ مدل سفارشی ناشناخته دست نمی‌خورد.

## 3.5.5 (2026-12-13)

- باز شدن تنظیمات دیگر دیالوگ را هر بار از صفر نمی‌سازد: یک نمونهٔ آماده بعد از بالا آمدن برنامه در پس‌زمینه پیش‌ساخته و نگه داشته می‌شود و کلیک روی «تنظیمات» فقط همان را نشان می‌دهد؛ بستن هم پنهانش می‌کند. وضعیت گزینه‌ها هنگام هر نمایش از تنظیمات فعلی تازه می‌شود و با تغییر تم یا زبان نمونهٔ تازه ساخته می‌شود.
- هسته‌های همراه با آخرین نسخهٔ رسمی نصب می‌شوند: اتر 2.5.0 (هش باینری با ریلیز رسمی یکی است) و فهرست سرورهای سایفون منتشرشده در 2026-12-13 با ۴۲۲ ورودی و امضای بررسی‌شده. نصب، هستهٔ تازه‌تری را که کاربر داخل برنامه آپدیت کرده پایین نمی‌آورد.

## 3.5.4 (2026-12-13)

- سکتهٔ باز شدن تنظیمات برطرف شد: محتوای پنجره پیش از نمایش کامل نقاشی می‌شود و انیمیشن باز شدن ویندوز برای این پنجره خاموش است؛ دیگر پنجرهٔ کوچک خالی پیش از تنظیمات دیده نمی‌شود و پنجره یک‌باره با اندازه و جای نهایی باز می‌شود.
- آپدیتر هسته‌ها پیشرفت نصب را زنده و مرحله‌ای نشان می‌دهد (بررسی، دانلود، بررسی درستی فایل، نصب، تست سلامت) و وضعیت با تعویض تب می‌ماند؛ بعد از نصب موفق همان لحظه «به‌روز است» و نسخهٔ تازه نشان داده می‌شود و نیازی به بررسی دستی نیست.

## 3.5.3 (2026-12-13)

- حاشیهٔ سیاه دور پنجرهٔ تنظیمات در تم روشن برطرف شد: پس‌زمینهٔ پنجره حالا از پالت تم می‌آید و قاب بومی ویندوز (نوار عنوان و حاشیه) هم با تم برنامه هماهنگ می‌شود؛ در هر دو تم لبهٔ پنجره دقیقاً رنگ پس‌زمینه است.
- تنظیمات دیگر اول گوشهٔ صفحه باز و بعد جابه‌جا نمی‌شود: جای نهایی پنجره پیش از نمایش تنظیم می‌شود و پنجره یک‌باره وسط پنجرهٔ اصلی باز می‌شود.
- نشان نحوهٔ اتصال (مستقیم/اتصال امن) با تغییر تم و زبان همان‌جا به‌روز می‌شود؛ پیش از این رنگ قرص و متن آن رنگ و زبان قبلی را نگه می‌داشت.

## 3.5.2 (2026-12-13)

- تب پیشرفتهٔ تنظیمات بازطراحی شد: هر گروه یک قاب جدا با سرگروه تمام‌عرض است؛ فلش و عنوان دو بخش جدا در یک ردیف‌اند و در چیدمان راست‌به‌چپ دیگر فلش روی متن نمی‌افتد و جهتش درست است (بسته رو به چپ، باز رو به پایین). بدنهٔ هر گروه زیر عنوان با تورفتگی از سمت شروع می‌نشیند. هیچ گزینه‌ای حذف نشد.
- باز شدن تنظیمات یک‌باره و روان شد: تب‌ها در هر دو تم روشن و تیره استایل گرفتند (قبلاً صفحهٔ تب در تم تیره سفید دیده می‌شد و مثل پنجرهٔ دوم به نظر می‌رسید)؛ چیدمان و پنجرهٔ بومی پیش از نمایش نهایی می‌شوند و کارهای معوق (وضعیت هسته‌ها و نشانی اتصال امن) بعد از اولین نقاشی شروع می‌شوند تا پنجره دو مرحله‌ای باز نشود.

## 3.5.1 (2026-12-13)

- صفحهٔ تنظیمات مرتب شد، بدون حذف هیچ گزینه‌ای: تب‌ها به ترتیب پرکاربرد «ترجمه، کلید، اتصال، پیشرفته» آمدند؛ موتور و مدل، کیفیت و ساختار کتاب در تب ترجمه گروه‌بندی شدند؛ کلید دسترسی و نشانی سرویس در تب کلید کنار هم نشستند؛ و در تب پیشرفته گزینه‌های کم‌کاربرد (ظاهر برنامه، اتصال پیشرفته، هسته‌های متصل و آپدیت، داده‌های برنامه) در گروه‌های جمع‌شده قرار گرفتند که فقط وقت نیاز باز می‌شوند.
- باز شدن تنظیمات دیگر سکته نمی‌کند: وضعیت هسته‌های متصل (اجرای `aether --version` و خواندن لیست سایفون) از سازندهٔ دیالوگ و ترد رابط بیرون رفت و بعد از نمایش پنجره در ترد جدا انجام می‌شود؛ تشخیص تم سیستم هم کش می‌شود. زمان ساخت+نمایش دیالوگ در پروب از ۰٫۲۲۳ به ۰٫۰۹۲ ثانیه و در حالت گرم از ۰٫۰۶۷ به ۰٫۰۳۹ ثانیه رسید.

## 3.5.0 (2026-12-12)

- استخراج ساخت‌یافته: متن صفحه دیگر تخت نیست — مرز پاراگراف، عنوان یکپارچه (##)، نقل‌قول بلوکی (>)، فهرست، شرح تصویر، ایتالیک/بولد و نشان پانوشت صریح [^n] از اسپن‌های فونت/مختصات برگردانده می‌شود؛ سربرگ/پابرگ تکرارشونده و لینک ناوبری «Back to text» حذف، کلمهٔ چسبیده (antiSemitism)، لیگاچر و بیضی فاصله‌دار اصلاح و ترتیب خواندن دوستونه رعایت می‌شود. برای EPUB ساختار بومی XHTML خوانده می‌شود (عنوان‌ها، نقل‌قول، ایتالیک، نشان و متن یادداشت پیوندی، TOC) و با صفحه تطبیق داده می‌شود. برای PDF سلامت لایهٔ متن سنجیده می‌شود (کدگذاری خراب، نویسهٔ گمشده، لیگاچر، فاصلهٔ گمشده): لایهٔ سالم متنی، خراب در حالت حداکثری ترکیبی متن+تصویر با آشتی به نفع تصویر، و اسکن تصویری ترجمه می‌شود؛ بوکمارک/TOC و جدول هم خوانده می‌شوند. پرامپت تصویری چیدمان‌محور شد (ستون، عنوان، پانوشت، سربرگ/پابرگ، جدول، فرمول، شرح تصویر، فهرست، نقل‌قول، چسباندن کلمات شکسته و اتصال نشان پانوشت).
- بلوک ساختار کتاب پاک‌سازی می‌شود: تکه‌های یادداشت پایانی و عنوان‌های غلط شبیه TOC دیگر به پرامپت هر صفحه تزریق نمی‌شوند؛ تحلیل ساختار از TOC/بوکمارک و عنوان‌های بومی EPUB استفاده می‌کند.
- حالت «کیفیت حداکثری» (پیش‌فرض تازه، در تنظیمات قابل تغییر به «سریع»؛ با همان مدل فعلی کاربر، بدون مدل گران‌تر): گذر دوم اقتصادی و هدفمند است — اول راستی‌آزمایی قطعی/ارزان پاراگراف‌به‌پاراگراف، صفحهٔ تمیز درخواست دوم ندارد و فقط پاراگراف‌های مشکوک با پرامپت فشرده بازبینی می‌شوند (هم‌ترازی ناممکن یا مشکوک بودن بیشتر صفحه: بازبینی کامل همان تکه)، واژه‌نامهٔ اصطلاحات و نام‌های خاص کتاب (نامزدهای قطعی + پاس AI ساختار) اعمال‌شده در همهٔ صفحات، راستی‌آزمایی قطعی حذف/اضافه (عدد، نشان پانوشت، عنوان، پاراگراف، طول) با نگه‌داشتن نسخهٔ بهتر، کانتکست غنی‌تر (فصل جاری + واژه‌نامه + نام‌ها + دنبالهٔ صفحهٔ قبل) و پرداخت گسترده‌تر نگارش فارسی (حذف نیم‌خط نرم و اصلاح ZWJ/ZWNJ و ترکیب‌های چسبیدهٔ اندازه‌گرفته‌شده). واژه‌نامه و ساختار کتاب یک بار ساخته و در job کش می‌شوند و برای هر صفحه از نو ساخته نمی‌شوند. حالت سریع همان مسیر تک‌گذر قبلی است.
- fallback مدل جمینای دیگر بی‌صدا نیست: وقتی مدل جایگزین استفاده شود همان‌جا در وضعیت برنامه گزارش می‌شود و در تنظیمات قابل خاموش کردن است.
- هستهٔ اتر به v2.5.0 به‌روز شد (همان مجموعهٔ 3.5.0، بدون تغییر شمارهٔ نسخه): باینری رسمی ریلیز با SHA-256 منتشرشده تأیید شد، vendor کنار exe و نسخهٔ داخل بسته هر دو تازه شدند و آپدیت‌کنندهٔ هسته‌ها نسخهٔ تازه را «به‌روز» گزارش می‌کند. قابلیت‌های تازهٔ اتر (خروجی خارجی h3 با هندشیک سایفون و انتخاب کشور خروجی gool) با اندازه‌گیری واقعی سنجیده شدند: gool با NAT64 هر چهار کشور GB/NL/FI/US را دقیق داد (برقراری گرم 3.7 تا 4.7 ثانیه، پاسخ 0.58 تا 0.95 ثانیه) و h3 با هندشیک آلمان کندتر و وابسته به سایفون بود.
- نردبان مسیرها (همان مجموعهٔ 3.5.0): اول مسیر عادی (اینترنت خود کاربر) برای همان ارائه‌دهنده آزموده می‌شود؛ اگر بسته/رد شد (403/451/429/قطعی)، پلهٔ خروجی کشوری gool-GB با اتر خود مترجم بالا می‌آید و همان ارائه‌دهنده از خروجی GB دوباره آزموده می‌شود؛ اگر آن هم کار نکرد، تلاش‌های WARP قبلی و در آخر زنجیرهٔ سایفون. تونل فقط وقت نیاز بالا می‌آید و در حالت عادی هیچ تونلی بی‌دلیل روشن نمی‌ماند؛ قرص «اتصال امن» همچنان مال ارائه‌دهندهٔ فعلی است و با پلهٔ کشوری کشور خروجی (GB) را نشان می‌دهد. ثبت سرد هویت gool یک‌بار است و سقف زمانی جدا و پیام آماده‌سازی خروجی خارجی دارد؛ رسپی تلاش موفق قبلی دیگر جلوتر از پلهٔ کشوری نمی‌آید.

## 3.4.19 (2026-12-12)

- تایم‌اوت ترجمه: موتور OpenAI-compatible حالا پاسخ را استریمی می‌گیرد و پیشرفت زنده نشان می‌دهد؛ سکوت بالادست با سقف اولین محتوا/گیرکردن و خطای واضح تمام می‌شود و تایم‌اوت دوباره تلاش نمی‌شود تا درخواست ۶۰۰ ثانیه‌ای بی‌نتیجه تکرار نشود. قفل مدیر تونل برای مسیر لوکال سقف دارد و تشخیص IP بیرون قفل انجام می‌شود. در حالت تونل لوکال‌هاست، پورت ثابت 1844 مال شنوندهٔ HTTP سایفون است و پروکسی اصلی WARP روی همان پورت نمی‌نشیند تا اتر با تداخل پورت نمیرد؛ حالت مستقیم هم دیگر پشت نردبان تونلِ در حال اجرا نمی‌ایستد.
- مدل پیش‌فرض جمینای `gemini-4-hydrogen` شد؛ پروفایل‌هایی که روی پیش‌فرض قبلی بودند مهاجرت می‌کنند و انتخاب دستی کاربر دست‌نخورده می‌ماند.
- کیفیت استخراج و ترجمه: پرامپت‌ها و QC قانون نیم‌فاصله، پانوشت، بیضی، عنوان داخل متن و عنوان کتاب را صریح می‌گویند؛ استخراج پانوشت چسبیده را جدا می‌کند؛ پرداخت قطعی نگارش فارسی نقص‌های واقعی خروجی را اصلاح می‌کند؛ تصویر صفحه با وضوح بالاتر خوانده می‌شود؛ ساختار AI و دنبالهٔ کانتکست بزرگ‌تر پیش‌فرض شدند؛ عنوان‌های داخل متن در خروجی و HTML در جای خودشان می‌مانند.
- آپدیت هسته‌های متصل: بخش تازه در تنظیمات برای هستهٔ اتر و لیست سرورهای سایفون؛ بررسی نسخهٔ upstream، دانلود از تونل خود برنامه یا مستقیم، تأیید SHA-256 اتر و امضای RSA لیست سایفون، پشتیبان پیش از جایگزینی، تست سلامت پس از جایگزینی، و در اختلال بازیابی نسخهٔ قبلی + پیام واضح برای دانلود و نصب آخرین نسخهٔ برنامه. لیست امضاشدهٔ سایفون همراه برنامه باندل شد تا اولین اتصال سایفون به دانلود لیست وابسته نباشد؛ هدف آپدیت vendor کنار exe نصب‌شده است، نه پوشهٔ موقت PyInstaller؛ بستن تونل برای تعویض هسته مدیر را قابل‌راه‌اندازی نگه می‌دارد تا تست سلامت و اتصال بعدی بالا بیایند.

## 3.4.18 (2026-12-11)

- شش مورد باز 3.4.17: (۱) حذف تسک sidecar از سشن ۱: مهاجرت اتر sidecar را می‌کشت ولی حذف `schtasks /delete` از سشن ۱ «Access denied» می‌خورد و تسک `9router-tunnel` (تریگر 23:59) می‌ماند و sidecar را دوباره زنده می‌کرد؛ حالا `_delete_task()` چهار روش به ترتیب امتحان می‌کند (مستقیم، `Unregister-ScheduledTask` از راه PowerShell، تسک یک‌بارمصرفِ تعاملی `kaman-del-sidecar`، تسک کمکی با «بالاترین سطح دسترسی» `/rl HIGHEST`) و نتیجهٔ هر روش را بررسی می‌کند، و `migrate_sidecar()` تسک را حتی وقتی اتر sidecar همین حالا زنده نیست هم حذف می‌کند و `ok` فقط وقتی True است که پورت‌ها آزاد شده باشند و تسک حذف شده باشد. روش چهارم از پروب زندهٔ همین نسخه آمد: تسک کمکیِ تعاملی هم «Access denied» خورد و فقط `/rl HIGHEST` حذف کرد (DEL-EXIT 0)؛ ثبتِ آن از برنامهٔ غیر-elevated هم بدون پرسش UAC انجام می‌شود. (پروب زندهٔ دوم: ساخت تسک `/rl HIGHEST` از سشن ۱ هم «Access denied» خورد — ثبتِ elevated فقط از توکنِ elevated ممکن است — و disable هم denied است؛ پس اگر تسک ماند، مهاجرت لانچرهای sidecar ‏(`9router-with-tunnel.cmd` و `9router-tunnel-aether.cmd`)‏ را به ‎`.disabled` تغییر نام می‌دهد (پاک نمی‌شوند) تا تسک در 23:59 چیزی برای اجرا نداشته باشد؛ حذفِ خودِ تسک فقط با توکنِ elevated — دستیِ کاربر یا اجرای برنامه به‌عنوان administrator — ممکن است.) (۲) تونل‌پایین: ترجمه از تونل مرده ۹٫۵+ دقیقه بی‌خطا آویزان می‌ماند و pill حدود ۱۳ دقیقه «اتصال امن» می‌ماند و «آخرین بررسی» یخ می‌زد، چون تیک مانیتور پروکسی زنده را فقط وقتی IP سیستم عوض شده بود می‌سنجید و `_emit` فقط در مسیرهای ensure/teardown زمان می‌زد؛ حالا `_emit` در هر انتشار «آخرین بررسی» را می‌زند و `last_status` را ذخیره می‌کند، مانیتور در هر تیک پروکسی را زنده‌سنجی می‌کند و پروکسی مرده همان‌جا کشته و خطا می‌شود (pill «اتصال امن نشد» + دکمهٔ «تلاش دوباره») و یک بار بازسازی می‌شود (موفق → pill برمی‌گردد؛ ناموفق → خطا می‌ماند و مکث ۱۲۰ ثانیه‌ای جلوی حلقهٔ بازسازی را می‌گیرد؛ برگشت بی‌صدا به مستقیم هرگز اتفاق نمی‌افتد)؛ نگهبان ترجمه (`_run_with_tunnel_watch`) درخواست را در ترد دیمن اجرا می‌کند و اگر مانیتور وسط درخواست مرگ تونل را اعلام کند، همان‌جا با خطای واضح «تونل قطع شد؛ ترجمه متوقف شد — با «تلاش دوباره» تونل را دوباره بسازید.» تمام می‌شود، نه پس از سقف ۶۰۰ ثانیه‌ای سوکت. (۳) ماندگاری لانچر PyInstaller پس از بستن (۵٫۸+ دقیقه؛ بیلد قدیمی ۱–۲ ثانیه): از `close3417i.log` ثابت شد فرزند همان‌جا مرده بود ولی دیالوگ Warning (هشدار «Failed to remove temporary directory» بوتلودر) باز مانده بود و لانچر تا کلیک کاربر می‌ماند (۲۰:۵۰ لانچر + Warning زنده، تا ۲۰:۵۸ هر دو رفته بودند)؛ پروب‌های بستنِ تازه (فقط WM_CLOSE به پنجرهٔ اصلی، و WM_CLOSE به پنجرهٔ اصلی + پنجرهٔ مخفی بوتلودر) هر دو در ۵ ثانیه تمیز مردند، پس مسیر عادی سالم است؛ `closeEvent` حالا نتیجهٔ `stop()` را می‌خواند و اگر aether یا سایفونش بعد از تسویهٔ ۸ ثانیه‌ای هنوز زنده‌اند یک دور اضافهٔ محدود می‌گیرد. (۴) خروجی تونل ایرانی (104.28.214.168): پروب زندهٔ خروجی‌ها (WARP با همان دستور برنامه، سایفون JP، مستقیم) روی Gemini و OpenRouter — نتیجه در گزارش پروب. (۵) pill با جمینای از راه GUI: هر ۷ کرکره (۵ تای دیالوگ تنظیمات + ۲ تای زبان پنجرهٔ اصلی) و pill و دکمهٔ تلاش دوباره حالا `objectName` و `accessibleName` یکتا دارند (پیش از این سه کرکرهٔ بی‌نامِ یکسان agent-desktop را `AMBIGUOUS_TARGET` می‌کرد). (۶) دیالوگ‌های تنظیمات کهنه: `open_settings` پیش از ساختن دیالوگ کانفیگ را از روی دیسک تازه می‌خواند، دیالوگِ بازِ دوم ساخته نمی‌شود (همانِ باز بالا می‌آید)، و `save()` کلیدهای غیر-دیالوگی را از روی دیسکِ تازه می‌گیرد تا اسنپ‌شاتِ کهنه مقدارِ تازه را برنگرداند. رگرسیون 3.4.16 + گزینهٔ «تونل برای لوکال‌هاست» سالم (OFF/ON/OFF با ترجمهٔ واقعی در پروب زنده). (پروب زندهٔ تونل‌پایین روی بیلد ۳: مانیتورِ منطق درست بود — تست VM مرگ پروکسی را خطا می‌دهد و بازسازی می‌کند — ولی زنده بعد از کشتن aether سیزده+ دقیقه pill روی «اتصال امن» ماند و «آخرین بررسی» روی 23:48:49 یخ زد، نه خطا، نه دکمهٔ تلاش دوباره، نه بازسازی، نه aether تازه؛ ترجمه هم سریع (~۳۰ ثانیه) ولی با خطای عمومیِ «connection refused» تمام شد، نه با «تونل قطع شد». علتِ مستقیم: نگهبان فقط وضعیتِ مانیتور (last_status) را می‌پایید و مانیتورِ گیرکرده هرگز «error» نکرد. رفع: نگهبان حالا زنده بودنِ تونل را مستقیم هم می‌سنجد (پروسس aether + درگاه پروکسی) و با مرگِ آن، حتی وقتی وضعیتِ مانیتور کهنه روی «اتصال امن» مانده، همان‌جا «تونل قطع شد» می‌دهد؛ تیک مانیتور نگهبانِ کهنگی هم دارد — اگر آخرین انتشار بیش از ~۱۰۰ ثانیه قدمت داشته باشد و آخرین وضعیت «اتصال امن»/«مستقیم» باشد، pill به خطا می‌رود و دکمهٔ «تلاش دوباره» دیده می‌شود (وضعیت «در حال بررسی» دست نمی‌خورد چون نردبان ممکن است در حال بالا آوردن باشد)؛ و ترد مانیتور دیگر خطا را بی‌صدا نمی‌بلعد — شروع/پایان/خطای ترد و شلوغیِ قفل در tunnel-monitor.log ثبت می‌شود. گزارشِ همین پروب نشان داد تیکِ 00:56:31 هرگز تمام نشد و هیچ ترد تازه‌ای (نه تیک، نه تلاش دوباره) بعد از آن ساخته نشد — مرجعِ تنها جلوی همه را می‌گرفت؛ حالا تردها در فهرست‌اند و تیک/تلاش دوباره/ارزیابیِ دوباره حتی وقتی تردِ قبلی گیر کرده هم تردِ تازه می‌سازند (مرجعِ تردِ تمام‌شده فقط بعد از isRunning()==False رها می‌شود؛ دسترسیِ هم‌زمان با قفلِ non-blocking کنترل می‌شود). علتِ ریشه‌ایِ گیر کردنِ ترد (پروب زندهٔ بیلد ۵، با tunnel-monitor.log ثابت شد): فرزندِ یتیمِ سایفون (psiphon-tunnel-core) بعد از مرگ aether زنده می‌ماند و روی درگاهِ پروکسی گوش می‌دهد ولی هرگز جواب نمی‌دهد — سیاه‌چاله‌ای که timeout سوکتِ urllib جلویش را نمی‌گیرد؛ تردِ تیکِ 01:35:49 پنج‌ونیم دقیقه در verify_proxy گیر کرد و قفلِ مدیر را نگه داشت، و کشتنِ دستیِ سایفون (PID 15048) همان‌جا ترد را آزاد کرد و تونل بازسازی شد («Connected via Psiphon in tunnel» در 01:41:26). رفع: (۱) verify_proxy حالا از `_http_get_bounded` استفاده می‌کند — فراخوانی در تردِ دیمن می‌دود و حداکثر timeout+۲ ثانیه منتظر می‌ماند، پس سوکتِ گیرکرده هرگز تردِ مانیتور را نگه نمی‌دارد؛ (۲) شاخهٔ پروکسیِ مرده حالا `_kill_proc(reap_psiphon=True)` می‌خواند تا سایفونِ یتیم هم با تونل بمیرد و درگاهِ پروکسی برای verifyِ بعدی سیاه‌چاله نماند. (بیلد ۷: با وجودِ محدود کردنِ همهٔ HTTP، تیکِ 02:28:18 دوباره گیر کرد و سایفونِ یتیم (PID 23172) باز زنده ماند؛ کشتنِ دستیِ سایفون دوباره ترد را آزاد کرد و تونل بازسازی شد. علتِ ریشه‌ایِ واقعی: فرزندِ سایفون لولهٔ stdout اتر را به ارث می‌برد؛ وقتی بعد از مرگ aether زنده می‌ماند، تردِ drain در ()readline گیر می‌کند و قفلِ BufferedReader را نگه می‌دارد، و proc.stdout.close() در `_kill_proc` همان‌جا deadlock می‌شود — ترد در شاخهٔ پروکسیِ مرده، پیش از emit خطا و پیش از reap سایفون، گیر می‌کرد. رفع: در `_kill_proc` سایفون اول کشته می‌شود (تا لوله EOF بگیرد و تردِ drain تمام شود) و stdout دیگر صریح بسته نمی‌شود (تردِ drainِ دیمن با EOF تمام می‌شود و __del__ پروسس لوله‌ها را موقع GC می‌بندد).)

## 3.4.17 (2026-12-11)

- گزینهٔ «تونل برای لوکال‌هاست» در تب «اتصال» (دستور کاربر ۲۰۲۶-۱۲-۱۱، ساخت فوری): یک گزینهٔ عمومی و اختیاری برای لوکال‌هاست — مخصوص 9Router نیست (اصلاحیهٔ کاربر: کاربر خودش برای localhost انتخاب می‌کند تونل روشن باشد یا خاموش). پیش‌فرض خاموش — تونلِ لوکال هرگز خودبه‌خود روشن نمی‌شود و حالت direct همیشه بر آن می‌چربد. وقتی روشن است: مترجم حتی با موتور لوکال تونل خودش را بالا نگه می‌دارد (مسیر `ensure()` برای لوکال باز شد؛ پیش از این «سرور لوکال هرگز به تونل نیاز ندارد» و تونل بالا نمی‌آمد)، سرویس‌های لوکال (9Router روی localhost:20128) با پروکسی HTTP همان تونل دوباره اجرا می‌شوند تا همهٔ ترافیک بالادستی‌شان از تونل برود، و pill برای موتور لوکال «اتصال امن» نشان می‌دهد (نه «مستقیم»)؛ حالت میانی «در حال بررسی» هم حفظ شده است. موتورِ خود برنامه همچنان مستقیم به localhost وصل می‌شود (پروکسی خالی — 127.0.0.1 از خروجی تونل به خود کاربر برنمی‌گردد) و صحت‌سنجی تونلِ لوکال فقط با مقصدهای عمومی انجام می‌شود. پروکسی HTTP تونل روی پورت ثابت 1844 پین شده است (آخرین پورت بازهٔ مترجم) تا با بازسازی تونل (تغییر IP، مانیتور) سرویس لوکال لازم نباشد دوباره راه‌اندازی شود؛ اگر 1844 گرفته شده باشد، نردبان با پورت آزاد ادامه می‌دهد و برنامه سرویس لوکال را به نشانی تازه وصل می‌کند. وقتی تونل پایین آمد: برگشت خودکار به مستقیم نیست — 9Router روی پروکسیِ مرده خطای واضح (`fetch failed`) می‌دهد و pill وضعیت را نشان می‌دهد. خاموش کردن گزینه: تونل متوقف و 9Router بدون پروکسی برمی‌گردد (مستقیم). بستن برنامه هم 9Router را — اگر با پروکسی تونل اجراش کرده باشیم — مستقیم برمی‌گرداند تا بعد از بستن روی پروکسیِ مرده نماند. راه‌اندازی موقتِ sidecar قبلی (اتر جدا روی 1851–1854 + تسک `9router-tunnel`) در اولین اجرای این نسخه جمع می‌شود (تسک حذف، اتر sidecar کشته، 9Router مستقیم شروع می‌شود) و بعد از آن تونلِ مدیریت‌شدهٔ مترجم تنها تونل است؛ دو تونل موازی نمی‌ماند. مدیریت 9Router در ماژول تازهٔ `local_router.py` است (بدون Qt؛ پیدا کردن node و cli.js، توقف/اجرای جدا بدون پنجرهٔ CMD، شمارش اتصال‌های بالادستی برای پروب). رفع کرشِ پروبِ همین نسخه (دو کرش 18:35 و 18:36، `0xc0000409` در `Qt6Core.dll` — با تحلیل دامپ کرش و دیس‌اسمبلی ثابت شد `qFatal` در destructor ترد بود: «QThread: Destroyed while thread is still running»): مرجع کارگر `_LocalRouterWorker` (startup و sync) پیش از این در اسلات `done` رها می‌شد، یعنی همان‌جا که ترد هنوز در حال خروج بود؛ حالا مرجع فقط در `finished` رها می‌شود (`deleteLater` + بررسی هویت فرستنده) و `done` فقط وضعیت را ثبت می‌کند؛ ۵ تست رگرسیون تازه دارد.

## 3.4.16 (2026-12-11)

- دیالوگ «ترجمهٔ خودکار کل کتاب»، پنج رفع که کاربر موقع تست 3.4.15 پیدا کرد: (۱) گزینه‌های «کل کتاب» و «ادامه/شروع از اول» دو انتخاب مستقل‌اند، نه چهار گزینهٔ یک لیست — پیش از این هر چهار رادیو والد یکسان داشتند و Qt آن‌ها را یک گروهِ شبه‌انحصاری می‌کرد: هم‌زمان «کل کتاب» و «ادامه…» تیک می‌خوردند، کلیک روی «محدودهٔ خاص» بی‌صدا «ادامه» را برمی‌داشت و «شروع از اول» محدوده را پاک می‌کرد؛ حالا دو QButtonGroup جدا هر بُعد را مستقل نگه می‌دارد و برچسب‌ها تفاوت را می‌گویند («کل کتاب — فقط صفحات ترجمه‌نشده ترجمه می‌شوند (۱۱۳ صفحه)»، «شروع از اول (ذخیرهٔ قبلی حذف می‌شود و از نو ترجمه می‌شود)»)؛ ایموجی 🔄 سر خط اطلاع ادامه هم حذف شد چون به‌صورت مربع آبیِ شبیه چک‌باکسِ تیک‌خورده رندر می‌شد. (۲) مقدار «تاخیر بین درخواست‌ها» با suffix اسپین‌باکس سمت چپ می‌افتاد و زیر فلش‌ها می‌رفت (تراز راستِ QLineEdit زیر استایل برنامه اثر نمی‌کرد؛ پروب پیکسلی) — واحد «ثانیه» حالا برچسبی جدا کنار اسپین است و عدد مثل دو اسپین دیگر راست‌چین است. (۳) سربرگ شروع ترجمه محدودهٔ واقعیِ این اجرا را نشان می‌دهد: با «ادامه»، اولین صفحهٔ ناتمام است (با ۵۶ صفحهٔ ذخیره‌شدهٔ پیوسته، ۵۷ — نه ۵۶)، نه صفحهٔ ۱. (۴) بخش «جداسازی اتصال برنامه از VPN سیستم» کامل از تنظیمات حذف شد (ایراد ۶، جایگزین ایراد ۴ که دو حالته کردن همین کمبو بود): کاربر در Kamand دید این بخش همان چیزی را می‌گوید که «حالت اتصال» می‌گوید؛ پس برچسب، کمبو، راهنما و ریستِ مرتبط حذف شدند و مقدار ذخیره‌شدهٔ قدیمی (auto/on/off) نادیده گرفته می‌شود. رفتار درست به حالت اتصال گره خورد: پروسس تونل (aether) همیشه بدون متغیرهای پروکسی VPN سیستم اسپاون می‌شود — همان رفتاری که جداسازیِ روشن داشت — چون تونل فقط وقتی ساخته می‌شود که واقعاً در حال استفاده است؛ در حالت مستقیم اصلاً تونلی نیست که جداسازی معنایی داشته باشد. پروب مستقیم و تشخیص IP هم مثل قبلِ جداسازیِ روشن، متغیرهای پروکسی سیستم را دور می‌زنند. (۵) نشان «اتصال امن» وابسته به ارائه‌دهندهٔ فعلی شد: پیش از این تونلِ بالا برای ارائه‌دهندهٔ قبلی، برای هر ارائه‌دهندهٔ بعدی هم همان مسیر را برمی‌گرداند و pill روی «اتصال امن» می‌ماند حتی وقتی ارائه‌دهندهٔ تازه مستقیم در دسترس بود؛ حالا مدیر مسیرِ تصمیم‌گرفته‌شده را به‌ازای ارائه‌دهنده/آدرس/حالت به خاطر می‌سپارد و با عوض شدن ارائه‌دهنده دسترسی مستقیم او را دوباره می‌سنجد — مستقیمِ تازه یعنی تخریب تونل و pill «مستقیم»، مسدود یعنی ماندن همان تونل. مانیتور دوره‌ای هم دیگر geminiِ ثابت را نمی‌سنجد (ارائه‌دهندهٔ فعلی را می‌گیرد) و ذخیرهٔ تنظیمات بلافاصله پس از ذخیره مسیر را برای ارائه‌دهندهٔ تازه ارزیابی می‌کند. سرور لوکال و پروکسی دستی هم که اصلاً از تونل نمی‌گذرند، pill را همان‌جا «مستقیم» می‌کنند (پیش از این pill روی «اتصال امن»ِ ارائه‌دهندهٔ قبلی می‌ماند چون resolve_proxy بدون ensure برمی‌گشت و مدیر هیچ وضعیتی emit نمی‌کرد).

## 3.4.15 (2026-12-11)

- هشدار «Failed to remove temporary directory» موقع بستن 3.4.14: بعد از مرگ پروسس پایتون، aether یتیم (PID 11812) و فرزند سایفونش (PID 6608) زنده ماندند و چون تصویرشان داخل `_MEI000017982` بود، bootloader نتوانست پوشهٔ موقت را پاک کند (دیالوگ Warning باز ماند؛ با handle64 ثابت شد هیچ هندل فایل دیگری _MEI را نگه نمی‌داشت و با کشتن یتیم‌ها پوشه پاک شد). علت‌ها: (۱) `stop()` فقط taskkill را شلیک می‌کرد و منتظر مرگ نمی‌ماند؛ (۲) فرزند سایفون با taskkill /T کشته نمی‌شود (سابقهٔ 3.4.11)؛ (۳) `stop()` به نردبانِ در حال اجرا نمی‌گفت بایستد، پس نردبان بعد از کشتن، aether تازه می‌ساخت؛ (۴) باینری aether از داخل _MEI اجرا می‌شد. رفع: `stop()` حالا لغو نرم می‌خواهد، پرچم خاموش شدن می‌گذارد، منتظر مرگ واقعی پروسس می‌ماند، لولهٔ stdout را می‌بندد، سایفونِ خودمان را جدا با والد می‌کشد و تا ۸ ثانیه تسویه می‌کند (برمی‌گرداند آیا چیزی نمانده)؛ `run_attempt` وسط خاموش شدن اسپاون نمی‌کند و `ensure()` نردبان تازه شروع نمی‌کند؛ `closeEvent` اول `request_stop()` می‌خواهد و تا ۱۰ ثانیه منتظر تیک مانیتور می‌ماند؛ `atexit` هم برای خروج‌های بدون closeEvent تونل را می‌کشد؛ و در اجرای نصب‌شده، aether اول از کپیِ کنار exe (`{app}\vendor\aether`) برداشته می‌شود، نه از _MEI — پس حتی فرزندِ نشت‌کرده هم نمی‌تواند پاک شدن _MEI را بگیرد. سایفون کمند (والد متفاوت) هرگز لمس نمی‌شود.

## 3.4.14 (2026-12-11)

- دو باگ که کاربر موقع تست 3.4.13 پیدا کرد: (۱) پنجره‌های CMD موقع باز شدن برنامه و موقع کار هی باز و بسته می‌شدند — هر ۶ فراخوانی `subprocess.run` در `tunnel.py` (powershell/tasklist در `_system_vpn_active`، taskkill در `_kill_proc` و `_reap_stale_psiphon`، powershell در `_list_psiphon_processes`، tasklist در `_parent_is_live_aether`) بدون `CREATE_NO_WINDOW` بودند؛ حالا همه از هلپر تازهٔ `_no_window_kwargs()` می‌گیرند (`_spawn_attempt` و `launch_key_page` از قبل داشتند). (۲) قرص وضعیت در شروع «اتصال مستقیم» می‌نوشت با اینکه هنوز تشخیص نداده بود — حالت اولیه و حالت `checking` حالا «در حال بررسی» است (رشتهٔ تازهٔ `tunnel_status_checking` + تیپ، فارسی و انگلیسی) و بعد از اولین تیک مانیتور وضعیت واقعی (مستقیم/تونل/امن) نشان داده می‌شود.

## 3.4.13 (2026-12-10)

- OPS-13 (پروب 3.4.11): تونلِ صفحهٔ دریافت کلید برای موتورِ لوکال بالا نمی‌آمد — `ensure()` با `is_local` بی‌صدا برمی‌گشت و هیچ aetherای اسپاون نمی‌شد؛ صفحه در ۶۰۰ ثانیه باز نشد. تابع تازهٔ `key_page_tunnel_provider()` در `tunnel.py`: وقتی موتور لوکال است، تونلِ صفحهٔ کلید با Gemini (راه‌دور) ساخته و صحت‌سنجی می‌شود؛ صفحهٔ کلید همیشه راه‌دور است و تونل ارائه‌دهنده‌محور نیست. موتور راه‌دور بدون تغییر می‌ماند.
- OPS-14 (پروب 3.4.11، از 3.4.12): پس از شکستِ کاملِ نردبان، مانیتور دوره‌ای ۱۲۰ ثانیه مکث می‌کند تا pill روی «اتصال امن نشد» بماند؛ تلاشِ صریحِ کاربر و ذخیرهٔ تازهٔ تنظیمات از مکث رد می‌شوند.


All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [3.4.12] - 2026-12-10

### Fixed

- OPS-14 on the 3.4.11 probe failed on one assertion
  (`pill_state_consistent`): the failure dialog itself worked and
  the tunnel failed in 8.7 s (was 146.9 s), but the pill still
  showed «در حال اتصال امن…» when sampled — the 45 s monitor tick
  had already started a fresh ladder after the failure, so the
  pill was mid-retry instead of in a terminal state. Root cause:
  fail-fast (3.4.11) shortened the ladder from ~500 s to ~40 s,
  turning the monitor's retry into a hot loop. Now the periodic
  monitor waits 120 s after a full ladder failure before building
  a new ladder, and the pill stays on «اتصال امن نشد» (retry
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
