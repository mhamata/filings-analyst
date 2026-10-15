# Prototype inventory: Filings Analyst terminal v3

Written 2026-10-15 for Session 2, phase 3 (Terminal UI in the real app). Read-only inventory of `/Users/zazu/Desktop/Filings-Analyst-Design-Review-2026-10-14/terminal-v2-src/` (`p1-style.html` tokens and components, `p2-markup.html` shell, `p3-data.js` fixtures, `p4-windows.js` renderers `R.X`, `p5-app.js` window manager, parser, AI engine, keyboard). The folder holds the **v3 state** (Geist, indigo accent). Design brief: [HANDOFF-terminal-v3-modern-rust.md](../HANDOFF-terminal-v3-modern-rust.md). Priorities: `claude-second-opinion-2026-10-14.md` in the prototype's parent folder.

How to read this: "p5:80-98" means lines of `p5-app.js` (likewise p1 to p4). **Read** = I read the source. **Reported verified** = taken from the handoff's puppeteer run of 2026-10-14; I did not re-run the prototype. All prototype data is fictional (five issuers: NSTR has a deep fixture; HBR, SMRT, COVA and MESA have shallow ones). Status words: planned, implemented, verified and deployed are kept apart; nothing here is implemented in `web/` yet.

## 0. What a builder must know first

1. The prototype is string-template HTML plus one delegated listener per concern (`data-a` attributes, p5:280-302). Port as React components with a layout store; do not port the `innerHTML` mechanics.
2. Everything time-dependent flows through one demo-clock index `ph` (0 to 5, section 5). The real app has no such index: event state must come from the real clock, the calendar and filed documents.
3. The real data cannot supply consensus estimates, options-implied move, call transcripts or 13F holders (section 7). Windows built on them need an honest "not available" state, not a fixture.
4. Eleven hazards found while reading are in section 10 (function codes colliding with real tickers, the unbounded z-order counter, Ctrl+K collisions, token-by-token streaming that the real stream does not provide).

## 1. Design tokens

### 1.1 Token block (verbatim, `p1-style.html` lines 10-64)

```css
:root{
  --bg:#0B0D10; --ws:#0B0D10; --chrome:#111418; --panel:#121519; --panel-2:#171B21; --raise:#1E232B; --knob:#272D37;
  --hover:rgba(255,255,255,.045); --hover-2:rgba(255,255,255,.075);
  --line:rgba(255,255,255,.07); --line-2:rgba(255,255,255,.11); --line-3:rgba(255,255,255,.2); --line-soft:rgba(255,255,255,.045);
  --fg:#E7EAF0; --fg-2:#A8AFBB; --muted:#7A8290;
  --accent:#6E8BFF; --accent-strong:#4F6BEA; --on-accent:#FFFFFF; --accent-bg:rgba(110,139,255,.14); --accent-line:rgba(110,139,255,.5);
  --link:#93A8FF; --link-bg:rgba(110,139,255,.14);
  --amber:#F2B544; --amber-bg:rgba(242,181,68,.13); --warn:#E9B949; --warn-bg:rgba(233,185,73,.12);
  --up:#3FCF8E; --down:#F2706A; --up-bg:rgba(63,207,142,.12); --down-bg:rgba(242,112,106,.13);
  --g-red:#F2706A; --g-amber:#F2B544; --g-green:#3FCF8E; --g-blue:#4FB3F6; --g-none:#7A8290;
  --shadow:0 1px 2px rgba(0,0,0,.35),0 8px 24px -10px rgba(0,0,0,.6);
  --shadow-lg:0 2px 6px rgba(0,0,0,.35),0 24px 56px -16px rgba(0,0,0,.75);
  --hi:inset 0 1px 0 rgba(255,255,255,.04);
  --glass:rgba(18,21,25,.78); --dot:rgba(255,255,255,.14); --scrim:rgba(5,7,10,.55);
  --font-ui:"Geist",ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  --font-data:"Geist Mono",ui-monospace,"SFMono-Regular",Menlo,Consolas,monospace;
  --r:10px; --ease:cubic-bezier(.2,.8,.2,1);
  --fs:13px;
  color-scheme:dark;
}
@media (prefers-color-scheme: light){
  :root:not([data-theme="dark"]){
    --bg:#F3F4F7; --ws:#F3F4F7; --chrome:#FFFFFF; --panel:#FFFFFF; --panel-2:#F7F8FA; --raise:#ECEFF4; --knob:#FFFFFF;
    --hover:rgba(16,24,40,.04); --hover-2:rgba(16,24,40,.07);
    --line:rgba(16,24,40,.08); --line-2:rgba(16,24,40,.13); --line-3:rgba(16,24,40,.24); --line-soft:rgba(16,24,40,.06);
    --fg:#0E1420; --fg-2:#3F4857; --muted:#646D7C;
    --accent:#4A5FE0; --accent-strong:#4A5FE0; --on-accent:#FFFFFF; --accent-bg:rgba(74,95,224,.1); --accent-line:rgba(74,95,224,.45);
    --link:#3B51D4; --link-bg:rgba(74,95,224,.09);
    --amber:#A35F00; --amber-bg:rgba(222,150,20,.13); --warn:#8A5A00; --warn-bg:rgba(222,165,30,.14);
    --up:#0E7A4C; --down:#C0362D; --up-bg:rgba(16,150,90,.1); --down-bg:rgba(210,60,50,.09);
    --g-red:#D9453B; --g-amber:#C98600; --g-green:#16915A; --g-blue:#1D86D2; --g-none:#7A8494;
    --shadow:0 1px 2px rgba(16,24,40,.06),0 6px 20px -8px rgba(16,24,40,.14);
    --shadow-lg:0 2px 6px rgba(16,24,40,.06),0 24px 48px -16px rgba(16,24,40,.24);
    --hi:inset 0 1px 0 rgba(255,255,255,.6);
    --glass:rgba(255,255,255,.76); --dot:rgba(16,24,40,.16); --scrim:rgba(236,239,244,.6);
    color-scheme:light;
  }
}
:root[data-theme="light"]{
  --bg:#F3F4F7; --ws:#F3F4F7; --chrome:#FFFFFF; --panel:#FFFFFF; --panel-2:#F7F8FA; --raise:#ECEFF4; --knob:#FFFFFF;
  --hover:rgba(16,24,40,.04); --hover-2:rgba(16,24,40,.07);
  --line:rgba(16,24,40,.08); --line-2:rgba(16,24,40,.13); --line-3:rgba(16,24,40,.24); --line-soft:rgba(16,24,40,.06);
  --fg:#0E1420; --fg-2:#3F4857; --muted:#646D7C;
  --accent:#4A5FE0; --accent-strong:#4A5FE0; --on-accent:#FFFFFF; --accent-bg:rgba(74,95,224,.1); --accent-line:rgba(74,95,224,.45);
  --link:#3B51D4; --link-bg:rgba(74,95,224,.09);
  --amber:#A35F00; --amber-bg:rgba(222,150,20,.13); --warn:#8A5A00; --warn-bg:rgba(222,165,30,.14);
  --up:#0E7A4C; --down:#C0362D; --up-bg:rgba(16,150,90,.1); --down-bg:rgba(210,60,50,.09);
  --g-red:#D9453B; --g-amber:#C98600; --g-green:#16915A; --g-blue:#1D86D2; --g-none:#7A8494;
  --shadow:0 1px 2px rgba(16,24,40,.06),0 6px 20px -8px rgba(16,24,40,.14);
  --shadow-lg:0 2px 6px rgba(16,24,40,.06),0 24px 48px -16px rgba(16,24,40,.24);
  --hi:inset 0 1px 0 rgba(255,255,255,.6);
  --glass:rgba(255,255,255,.76); --dot:rgba(16,24,40,.16); --scrim:rgba(236,239,244,.6);
  color-scheme:light;
}
:root[data-theme="dark"]{ color-scheme:dark; }
```

- Light values are declared twice on purpose: once for the system preference (unless the user forced dark) and once for an explicit `data-theme="light"`. The theme button (p5:329) flips `data-theme` on `<html>`, starting from `matchMedia('(prefers-color-scheme: light)')`, and persists it.
- Canvas and SVG read tokens at draw time with `getComputedStyle(document.documentElement)` (p4:146 `P.G`, sparklines use `var(--accent)`), so they must redraw on theme or density change (p5:328-329, 363).
- Semantics: `--accent` is for focus and interaction only; `--up`/`--down` are semantic; `--amber`/`--warn` only mark warning and live states; `--g-*` are the four link-group colours (`--g-none` is the hollow pinned ring).

### 1.2 Fonts, type, dimensions

| Item | Value |
|---|---|
| UI font | Geist 400/500/600/700, Google Fonts link in p1:1-4 (`web/index.html` already loads IBM Plex from Google Fonts; no CSP found in `web/index.html`, `api/main.py`, `deploy/` or `fly.toml`) |
| Data font | Geist Mono 400/500/600, `font-variant-numeric: tabular-nums` on `.mono`, `.t`, `.px`, `.tile .v`, `.kv dd` |
| Body | `font: var(--fs)/1.45 var(--font-ui)`, antialiased, `overflow:hidden` on body |
| Sizes in use | 9.5 (New badge), 10-10.5 (fn chip, kbd, eyebrow `.h` uppercase .06em, small), 11-11.5 (pills, labels, notes), 12-12.5 (controls, answer text), 13 (window title, `--fs`), 13.5 (brand), 17 `.big`, 20 `.tile .v`, 22 `.px`, 28 `.countdown` |
| Heights | app padding 10px/16px, row gap 8px; command bar 34; window header 32; link button 22; fn chip 18; pill 20; pv badge 18; cite chip 16 (min 17 wide); tab 26; AI header 42; table cell padding 4px 8px |
| Window body | padding 10px 12px 12px; `container-type:inline-size` with an `@container (max-width:600px)` rule that stacks `.tr` and `.cf` (p1:366-375): windows adapt to their own width |
| Workspace | no permanent grid; faint dot grid at cell corners only while `.ws:has(.win.dragging)`, sized by `--cw`/`--ch` set from `measure()` (p5:34) |

### 1.3 Radii, shadows, layers, motion, density, breakpoints

| Group | Values |
|---|---|
| Radii | `--r:10px` windows; 12px AI dock, palette list, answer cards; 9px command bar, cards, tiles; 8px segmented controls, KPI inner cards; 7px buttons, link pill; 6px pills, menu items; 5px chips (fn, kbd, pv, delta, cite); 14px sheet; 16px narrow AI sheet top; 999px tag, prompt chips, FAB; 50% dots |
| Shadows | `--shadow` (rest), `--shadow-lg` (focused window, menus, toasts, sheets), `--hi` inset top highlight on windows and AI dock; `backdrop-filter: blur(18px) saturate(1.4)` on `.ai` (`--glass`), blur(6px) on overlay (`--scrim`) |
| z-index | window counter `zTop` from 10 upward; `.win.max` 700 (!important); ghost 800; cmd-msg 899; cmd-list 900; narrow AI FAB 940, sheet 950; toasts 1000; menu 1001; selection button 1002; overlay 1100 |
| Easing | `--ease: cubic-bezier(.2,.8,.2,1)` |
| Durations | .12s hover and colour (most common), .14s focus, border, popovers, fade, .16s window-in and snap (`left/top` transition), .18s toast, .22s narrow AI sheet, .6s new transcript line, 1s window flash, 1.2s live bar blink, 1.6s pulse; caret `blink 1s steps(2)` |
| Reduced motion | `@media (prefers-reduced-motion: reduce){*{animation:none!important;transition:none!important}}` (p1:487); the AI reveal delay also drops to 0 (p5:188) |
| Density S/M/L | buttons `data-density` 12/13/14 set `--fs` on `<html>` (p5:327-328). `--fs` feeds only three rules: body, `.kv dd` and `.t` (both `calc(var(--fs) - .5px)`); every other size is fixed px. Chart windows re-render on change. Persisted. |
| Narrow | `matchMedia('(max-width: 760px)')` toggles `.app.narrow` (p5:359-361): one window shown at a time (`.win.focused`), `#mswitch` strip replaces the tray, drag and resize disabled, command bar moves to its own row, AI becomes a 72% bottom sheet (`translateY(105%)` when closed, `.open` to show) with an "Ask AI" FAB, Tile/Undo/AI-toggle buttons hidden |

## 2. Components (markup shape, from p4:5-17, p5:37-48 and p1)

| Component | Class | Markup shape |
|---|---|---|
| Window chrome | `.win` (+ `.focused`, `.dragging`, `.max`, `.flash`) | `<section class="win" id=uid data-uid role=region aria-label="FN Title · TK" style="left;top;width;height;z-index"><header class="win-h"/><div class="win-b"/>` plus 8 `<span class="rz n s e w ne nw se sw" data-rz aria-hidden>` handles (edges 6px, corners 12-14px, SE grip appears on hover or focus) |
| Window header | `.win-h` 32px, grab cursor | `<span class="stripe">` (hidden in v3, still emitted) `<button class="linkbtn" data-a="linkmenu">{lock svg or <span class="dot red\|amber\|green\|blue">}{TK or ALL}</button>` `<span class="fn">FN</span>` `<span class="win-t">Title</span>` `<span class="win-per" title="range">Q3 FY2026</span>` (omitted for global windows) `<span class="hb"><button class="ask" data-a="askwin">AI</button><button class="mx" data-a="max"/><button data-a="close"/></span>` |
| Function-code chip | `.fn` | muted 18px mono chip (10.5px, border `--line`, bg `--panel-2`); on the AI header it is solid `--accent-strong` |
| Pill | `.pill` + `beat ok miss bad inline pend flag part live` | `<span class="pill ok">text</span>`; `live` adds a pulsing dot; tones map to up/down/warn/amber backgrounds |
| Provenance badge | `.pv` | `<span class="pv">10-K</span>`, or `<button class="pv" data-a="cite" data-ref="doc#anchor">` which opens the source. v3: solid 1px border and a leading dot (was dashed). Text is the as-of label: `quote`, `bal Sep 30`, `cons. pre-print`, `13F · Jun 30`, `snapshot` |
| Citation chip | `.cite` | `<button class="cite" data-a="cite" data-ref="doc#anchor" title="Form · Title">n or src</button>`, numbered by first appearance within one answer (p5:178) |
| KPI tile | `.tile` + tone `beat miss flag pend` | `<div class="tile beat"><span class="lbl">label</span><span class="vrow"><span class="v">$6.20B</span>{spk(series)}</span><span class="c">{delta(text)} {cite}</span></div>`; tone sets a 6px dot before the label and a tinted border for miss and flag. Grid `.evt-grid` = `repeat(auto-fit,minmax(160px,1fr))` |
| Sparkline | `spk(vals,w=64,h=22)` p4:9-11 | inline SVG: area polygon (accent, 12%), polyline 1.5px, end circle r2.3. Needs 2+ finite values. Pre-print tiles pass only quarters known at the clock (`known = a.slice(0,7)`, p4:267) so no Q3 actual leaks |
| Delta chip | `.delta` `.up` `.down` | `delta(c)` (p4:12) rewrites the first `+n%` or `−n%` in a string to `<span class="delta up">▲ n%</span>` |
| Command palette | `.cmd`, `#cmd-input`, `ul.cmd-list`, `.cmd-msg` | combobox input with leading search icon and `/` kbd; list `role=listbox` with `li.sec` headers, `li[role=option][aria-selected]` rows laid out as `[icon 20px][key 58px][description, 2-line clamp][kind or ↵]`, sticky `li.foot` key hints; `.cmd-msg` (+ `.ok`) is the result or error line (2.6 s ok, 7 s error) |
| AI dock | `aside.ai` | `.ai-head` (fn chip, "Research", scripted badge, Follows-focus toggle, close) / `.ai-ctx` chips / `.ai-scope` / `.ai-thread` (`.q` right-aligned bubble, `.a` answer card) / `.ai-prompts` / `form.ai-compose` (textarea, Enter sends, Shift+Enter newline) |
| Answer card | `.a` | `.ahead` (source count, as-of) → `<p>` claims with `.cite` chips → `<details>` calculation table → `.cov` coverage block → `.acts` (Add to notes, Copy, Open first source) |
| Streaming caret | `.typing` | `<span class="typing" aria-hidden>` 2×14px accent bar, `blink 1s steps(2)`, shown while `t.shown < claims.length` |
| Link-group dot | `.dot` + `red amber green blue none` | 8px circle; `none` is a hollow ring. `.linkbtn:has(.dot.X)` tints the link pill 15% in the group colour |
| Context ribbon | `.ribbon > .rb` | chips: issuer (+dot, "pinned"), Period, phase, As of, Basis, period range (p5:105-108). Basis is FA-specific: "Non-GAAP (issuer-defined)" or "GAAP as reported", else "GAAP + non-GAAP, labeled" |
| Page tabs, tray | `.tabs .tab`, `.tray button` | tab `[n][name][hint]`; tray button `[dot][FN TK]` with `aria-pressed` on the focused window |
| Warn chip | `.warnchip.on` | `role=status`, text per section 4.4 |
| Menus, toasts, sheet | `.menu`, `.toast`, `.overlay > .sheet` | toast has tone dot (`err`, `ok`), optional action buttons, max 4 stacked, default 5.2 s; menu is `role=menu` with `.mh` header and `.sep` |
| Data atoms | `.t`, `.kv`, `.card`, `.seg`, `.subtabs`, `.toolbar`, `.hot`, `.rng`, `.bar`, `.steps`, `.countdown`, `.livebar`, `.ln`, `.cf`, `.doc`, `.fi`, `.wk .day .ev`, `.chk`, `.verdict` | table row classes `sum`, `sub`, `grow`, `sel`, `click`; cell classes `cell` (clickable value), `pend` (italic muted), `l` (left aligned) |

## 3. Window manager (p5)

**Grid model.** `COLS=24, ROWS=12, GAP=8` (p5:3). Cell size is fractional: `cw = ws.clientWidth/24`, `ch = ws.clientHeight/12` (p5:34). A window stores integer `{x,y,w,h}` in cells. `place()` (p5:35-36) draws it at `left = x*cw + GAP/2`, `top = y*ch + GAP/2`, `width = w*cw - GAP`, `height = h*ch - GAP`; maximized uses `0,0,100%,100%`. A `ResizeObserver` re-measures and re-places everything (p5:362); charts redraw. Window record: `{uid, fn, x, y, w, h, st:{}, link, pin, z, max}` (p5:7). Per page: `{wins, focus}`.

**Placement of a new window** (`openFn` p5:64-69, `findSpace` p5:58-63):
1. Resolve alias; unknown code returns null.
2. Link `L = explicit link, else the focused window's link (null if it is pinned and the code is not global), else red`. Pin `= explicit, else the focused window's pin when the code is not global and no explicit link`.
3. **Reuse rule:** if a window of that code already exists with the same link (or the same pin, or the code is global), merge `st`, un-maximize, re-render, focus and flash it. If none matches and no link or pin was requested, reuse any unpinned window of that code. So two FA windows cannot share a group; a second one needs another group or a pin.
4. Otherwise `pushUndo('open FN')`, then `findSpace(def.w, def.h)`: build a 12×24 occupancy grid, compute free run heights per column, scan every free cell for the largest free rectangle with width at least 4 and height at least 3, scoring `fit = min(w,fw)*min(h,fh)` (ties prefer the smaller area). Accept if `fit >= min(16, fw*fh)`.
5. Else **split** the largest non-maximized window: `pushUndo('split window')`, cut it in half along its longer pixel axis (width vs height compared in px), and give the new window the freed half.
6. Mount, focus, flash, re-place the others, re-render chart windows.

**Drag-move** (p5:80-99): `pointerdown` on `.win-h` (not a button) or a `.rz` handle starts a drag, with pointer capture; ignored when maximized or in narrow mode. The element follows the pointer, clamped inside the workspace. The **snap** target is `x=round(l/cw), y=round(t/ch)`, clamped so the window stays inside. A dashed accent ghost (`.ghost`) shows the target cell rect (p1:159-161). The dot grid shows while `.win.dragging` exists. Drops are **not collision-aware**: dropping on a window body overlaps it.

**Drag-to-swap.** During a move, if the pointer is over another non-maximized window and inside its title band (its top `min(1.2, h)` rows, p5:92), `d.swap` is that window and the ghost turns solid (`.ghost.swap`). On release (`endDrag`, p5:94-97) the two windows exchange `{x,y,w,h}`, both re-render, toast "Swapped A and B."

**Resize.** Eight handles. Minimum 4 columns by 3 rows; clamped to the workspace; `w`/`n` handles move the opposite edge (p5:88). Snap rounds `w,h` to cells (p5:90). Release pushes undo `resize FN`, assigns the snapped rect and re-renders the body (charts redraw).

**Tile** (p5:72-75): takes the windows already on the page sorted by `(y,x)`; `n` windows, `cols = n<=2 ? n : n<=4 ? 2 : n<=6 ? 3 : 4`, `rows = ceil(n/cols)`, row height `floor(12/rows)`; the last row may have fewer windows, each `floor(24/inRow)` wide with the last absorbing the remainder; the last row absorbs leftover height; clears `max`. Never opens or closes a window. Toast "Tiled N open windows. Nothing was opened or closed." with Undo. Trigger: button, `TILE` command.

**Undo** (p5:54-55): stack of up to 40 snapshots `{page, label, wins (deep copy), focus}`. Pushed by open, split, close, move, resize, tile and keyboard move/resize (coalesced when within 1.5 s on the same window, p5:355). Not pushed by link, pin, group, page, density, theme or AI actions. `Ctrl/Cmd+Z` (when not typing), the Undo button, the `UNDO` command and the close toast all call it; it switches page if the snapshot belongs to another page.

**Focus and z-order.** `setFocus` (p5:53) sets `page.focus`, assigns `z = ++zTop`, toggles `.focused`, refreshes chrome; pointer-down inside a window focuses it silently (no save). Focused style: accent border and ring. Tray and narrow switcher focus and flash. F6 cycles (section 6.5).

**Close** (p5:71): undo snapshot, remove, focus the previous window in array order, toast "Closed FN. Ctrl+Z restores it." with Undo.

**Maximize** (p5:99-100): double-click on the title or button or `Ctrl+M`; `max` class pins to the workspace at z 700; maximized windows cannot be dragged; Tile and re-opening un-maximize.

**Persistence** (p5:9-10, key `fa-terminal-v2.1`): `localStorage`, debounced 300 ms, everything in try/catch. Saved: page, phase, link-group tickers, all pages (windows with their `st`), density, AI-visible, thesis checks, notes, alerts, theme, `uidN`, `zTop`. **Not saved:** AI threads, AI scope, follow/lock, undo stack, command history, transcript counter. Reset button in the keys sheet clears all (p5:332-333). The prototype states "saved in this browser only"; DECISIONS-v1.2 treats personal research as browser-local, so keep that unless a persistence decision changes it.

## 4. Link groups

1. **Colours:** red, amber, green, blue (`--g-red/amber/green/blue`); defaults `red:NSTR amber:SMRT green:HBR blue:COVA` (p5:5). Pinned windows show a lock icon and a hollow `none` ring.
2. **Joining:** the link pill in each header (`data-a="linkmenu"`) opens a menu (p5:144-145): four rows "Colour · TICKER" with a check on the current one, a separator, then "Pin to TK (stop following)" (toggle; hidden for global windows). Choosing a group sets `w.link=g, w.pin=null`; pinning sets `w.pin = current ticker`. Effective issuer: `winTk(w) = w.pin || state.groups[w.link] || 'NSTR'` (p5:32). New windows inherit the focused window's group.
3. **Global windows** (`QM`, `CAL`, `ECO`) show "ALL" instead of a ticker; their link only decides which group a clicked row loads into.
4. **Propagation** (`loadTicker`, p5:138-143): from a pinned non-global window, only that window's pin changes (toast "now pinned to"). Otherwise `groups[link] = tk`; windows with `!pin && link === group && !global` update; `renderGroup` also re-renders every global window (they highlight the group's ticker). The toast reports how many updated and, in the same sentence, how many windows kept a different issuer (and which tickers). Triggers: ticker-only command, `TICKER FN` command (sets the *focused window's* group, or **red when the focused window is pinned**, p5:137), clicking a QM row or CAL event, AI follow-focus re-render.
5. **Multi-issuer warning** (`renderWarn`, p5:111), exactly: collect `winTk(w)` for every window on the **current page** where `!FN[w.fn].global`, de-duplicated in window order; if more than one, show `.warnchip.on` with `role=status` and text `N issuers on this page: A · B` (tickers in `<b class="mono">`); otherwise hide and empty it. Page-scoped, recalculated by `renderChrome` after focus, link, pin, load and window changes. Default Market page triggers it (N follows red/NSTR, G is amber/SMRT).
6. **Visible companions:** context ribbon for the focused window, tray dots, AI header chip with the followed group's dot (p5:166).

## 5. Pages and the demo clock

### 5.1 Pages (`PAGE_DEFS` p3:285-291; grid `x,y,w,h`; link red unless noted)

| Page (key) | Hint | Windows |
|---|---|---|
| Prep (`prep`, Alt+1) | before the print | EVT 0,0,7,6 · ERN 7,0,10,6 · EE 17,0,7,6 · GUID 0,6,8,6 · NOTE 8,6,8,6 · G 16,6,8,6 |
| Live print (`live`, Alt+2) | release + call | EVT 0,0,9,7 · TR 9,0,9,12 · N 18,0,6,7 · G 0,7,9,5 (range 1D) · QM 18,7,6,5 |
| Post-mortem (`post`, Alt+3) | after the print | EVT 0,0,8,6 · EE 8,0,8,6 · CF 16,0,8,12 · FA 0,6,9,6 · NOTE 9,6,7,6 |
| Company (`company`, Alt+4) | DES, split | DES 0,0,7,6 · PROF 7,0,9,6 · VAL 16,0,8,6 · KPI 0,6,9,6 · FA 9,6,9,6 · OWN 18,6,6,6 |
| Market (`market`, Alt+5) | watchlist + calendars | QM 0,0,10,6 · CAL 10,0,14,6 · N 0,6,9,6 · G 9,6,8,6 (amber) · ECO 17,6,7,6 |

Each page keeps its own windows, focus and undo-able layout. Calendars (CAL, ECO) live on Market, not on the earnings pages; they must be preserved (AGENTS.md scope).

### 5.2 The six clock phases (`PHASES` p3:23-30)

| # | Id and label | Demo time (ET) | What it changes |
|---|---|---|---|
| 0 | `pre` T−6d Prep | Thu Oct 29 10:15 | Consensus "still revising"; EVT countdown 6d 05h 50m; EE "Live · revising"; no thesis check grades; AI answers are set-up answers |
| 1 | `freeze` 15:55 | Wed Nov 4 15:55 | EVT countdown 00h 10m; "Consensus frozen 16:00 ET · 24 contributors" and "Watching EDGAR 8-K Item 2.02"; EE "Frozen · surprise baseline"; toast about the frozen snapshot |
| 2 | `release` 16:05 | Wed Nov 4 16:06 | 8-K out: actuals, guidance and thesis grades appear; quote switches to after-hours vs the 16:00 close; GUID gains the Nov 4 row; FA Q3 flagged "unaudited release · 10-Q pending"; alert toast (if alert on); document `ex99-q3` becomes openable; TR shows "starts at 17:00" |
| 3 | `call` 17:00 | Wed Nov 4 17:14 | Transcript streams one line per 1.3 s (starting at 2 lines); live bar; EVT "Key moments so far"; MESA (printed 16:15) now reported and its alert toast fires |
| 4 | `t1` T+1 | Thu Nov 5 10:30 | Next-day move replaces after-hours; consensus revised (EE "Revised · Nov 5", Q4 and FY27 deltas); EVT "After the print" tiles; NTM multiples use revised consensus; revision toast |
| 5 | `10q` 10-Q filed | Mon Nov 9 16:20 | `10q-q3` readable with diff vs prior 10-Q; PROF shows new and changed risk factors; FA pill "10-Q filed · amounts agree"; EVT 10-Q card ("3 changes"); alert toast |

Phase buttons, `Alt+[`/`Alt+]` step phases without switching page; "Run earnings day" (`play`, p5:132-134) steps every 7 s (call phase waits for the transcript) and **does** switch page (`auto`: phases 0-1 Prep, 2-3 Live, 4-5 Post). Per-issuer state: `reported(tk, ph) = CO[tk].event.ts <= PHASES[ph].ts` (p3:74): HBR reported at every phase, COVA from phase 1, MESA from phase 3, NSTR from phase 2, SMRT never (prints Nov 10).

### 5.3 Demo scaffolding versus behaviour the real app needs

| Part | Class | Real-app note |
|---|---|---|
| `PHASES`, phase strip, "Run earnings day", `Alt+[ ]`, `state.phase`, `trTimer` scripted transcript | Scaffolding | Delete from product. Keep a dev-only time override if useful for tests |
| Fixture arrays indexed by `ph` (`px[ph]`, `ref[ph]`, `pxNote[ph]`) and `docAvail(id, ph)` | Scaffolding | Replace with real quotes and real filing `acceptance` times |
| "Fictional data · scripted AI" tag, "Scripted · no model" badge, "(sample)", "demo" labels | Scaffolding | Replace with the runtime trust-mode badge (`/api/runtime`; DECISIONS: demo, live, auto) |
| `announce()` toasts (p5:124-131) | Behaviour needed | Alert toasts on a real 8-K Item 2.02, 10-Q, guidance change, revision over 2% (alerts exist browser-locally in `web/src/features/alerts`; no server push) |
| Event states pre-print, frozen, released (after hours), call live, T+1, 10-Q filed (EVT steps `Prep Freeze Release Call T+1 10-Q`) | Behaviour needed | Derive from calendar date and time, the 8-K Item 2.02 announcement (`EarningsEvent.announcement`, `/api/calendar/earnings/reported`) and the 10-Q in `/api/filings/recent`. **Frozen consensus** and **call live** need a licensed estimates feed and a transcript feed; without them render "not available", never a stand-in |
| "As of" stamp in ribbon, AI context, `clockShort(ph)` | Behaviour needed | Use the retrieval time of the window's data (`retrieved_at`, `observed_at`) and show staleness |
| Per-value dated provenance, EV-bridge dates, "Quote and balance sheet N days apart" flag (p4:81) | Behaviour needed | Core trust feature; compute from real dates |
| Thesis checks grading themselves once data arrives (`gradeOne`, p4:366) | Behaviour needed | Grade from real metrics; each check cites its source |

## 6. Command parser, palette and keyboard

### 6.1 Function catalog (`FN` p3:258-277; default size w×h in cells; alias map p3:278)

| Code | Title | Size | Aliases | Notes |
|---|---|---|---|---|
| DES | Company snapshot | 7×6 | | hot-button row opens PROF VAL KPI OWN G FA ERN CF |
| PROF | Business profile | 9×6 | | |
| VAL | Valuation | 8×6 | RV | |
| KPI | Operating metrics | 9×6 | | |
| OWN | Holders & insiders | 6×6 | HDS | |
| G | Price chart | 8×6 | GP, GIP | |
| FA | Financial statements | 9×6 | | |
| ERN | Earnings history | 10×6 | EARN | |
| EE | Estimates & revisions | 8×6 | EM | |
| GUID | Guidance tracker | 8×6 | GUIDE | |
| EVT | Earnings event | 8×7 | EVTS, ERNL | |
| TR | Call transcript | 9×12 | TRAN | |
| CF | Filings & sources | 8×12 | | |
| N | News & filings feed | 6×7 | CN | |
| QM | Watchlist monitor | 10×6 | W, WATCH | global |
| CAL | Earnings calendar | 14×6 | | global |
| ECO | Economic calendar | 7×6 | | global |
| NOTE | Thesis checklist | 8×6 | NOTES, THESIS | |

### 6.2 Grammar (`run`, p5:258-269)

```
command  := token+                      (whitespace separated, upper-cased, order-free)
token    := TICKER | FUNCTION | ALIAS | PAGE | ARG | COMMAND
TICKER   := a key of CO (NSTR HBR SMRT COVA MESA)
PAGE     := PREP | LIVE | POST | COMPANY | CO | MARKET | MKT
COMMAND  := TILE | UNDO | HELP | ? | AI
ARG      := Q | A | TTM          -> FA  per   (quarterly, annual, trailing twelve months)
          | GAAP | ADJ           -> FA  basis
          | IS | BS | CASH       -> FA  stmt  (CASH = cash flow)
          | 1D | 5D | 1M | 6M | 1Y -> G range
```

Classification order per token: ticker, then function or alias, then page, then arg, then command; anything else is "bad". Rules:
1. A second, different ticker is bad. Any bad token refuses the whole command: nothing changes, history is not updated, `.cmd-msg` says "X is not an issuer or function in this demo. Nothing changed. Issuers: …" plus "Did you mean Y?" when Levenshtein distance is 1, or 2 with the same first letter and length at least 4 (p5:260-261). This is the `AAPL DES` refusal: AAPL is not a fixture issuer, and the old prototype's silent fallback to the current issuer is gone.
2. Valid commands are pushed to history (30 entries, ↑/↓ when the list is closed) and the input clears.
3. Effects in order: page switch; `TILE`, `UNDO`, `HELP` or `?`, `AI` (show dock, focus the question box); then the issuer and function part:
   - `TICKER FN [args]`: sets the target group's ticker (the focused window's group, or red if it is pinned), re-renders the group, opens or focuses FN with `st` from args. Example `NSTR FA Q ADJ` gives FA `{per:'Q', basis:'ADJ'}`. Message: "● Red group → NSTR · FA Financial statements · Q ADJ".
   - `TICKER` alone: `loadTicker` (p5:138). `FN [args]` alone: open or focus in the focused window's group. Args without a function imply the function of the first arg (`NSTR ADJ` opens FA).
   - Args are not validated against the function (`G ADJ` sets an unused key).

### 6.3 Palette (`suggest`, p5:246-254)

Works on the last token only. Sources in order, then cut to 10 rows: issuers (code starts with token, or token longer than 2 characters and the company name contains it; right label "reported" or "next <date>"), functions (code, alias, or for tokens longer than 2 characters the title and description contain it), options (ARG keys, only after the first token), pages, commands (`TILE UNDO HELP AI`). Section headers are not counted. The first row is selected. Keys: ↑/↓ move (wrap), **Tab** completes the selected row (replaces the last token, adds a space), **Enter** completes the selected row if it differs from the typed token and then runs the command (so `NS` + Enter runs `NSTR`), **Esc** closes list and message, a second Esc blurs. Click completes. Blur hides after 120 ms. ARIA: combobox, `aria-expanded`, `aria-activedescendant`, listbox, alert for messages.

### 6.4 Focus keys

`` ` `` or `/` focus and select the command line when no input is focused (p5:352). The `/` kbd hint sits in the bar.

### 6.5 All keyboard shortcuts (p5:341-356, p2:57-71)

| Keys | Action | Notes |
|---|---|---|
| `` ` `` or `/` | focus command line | not while typing |
| `?` | keys sheet | not while typing |
| Esc | overlay, then menu, then blur input; else double-Esc (within 450 ms) closes the focused window, single Esc toasts the hint | |
| F6 / Shift+F6 | next or previous window (sorted by y then x), flashes it and focuses its link button | |
| Shift+arrows | move focused window one cell | Ctrl or Cmd with Shift resizes (min 4×3) |
| Ctrl+Shift+arrows | resize | |
| Ctrl+M | maximize or restore | double-click title also |
| Ctrl+Z (or Cmd+Z) | undo layout change or close | not while typing |
| Ctrl+J | show or hide AI dock | Ctrl only (not Cmd) |
| Ctrl+K | ask AI about the focused window | Ctrl only; see hazard 5 |
| Alt+1 to Alt+5 | switch page | |
| Alt+[ / Alt+] | step demo clock | scaffolding |
| ↑/↓ in command line | history (list closed) or suggestions (list open) | |
| Enter / Shift+Enter in AI box | send / newline | |
| Selecting text (4 to 300 chars) in a window | floating "Ask AI about selection" button, prefilling `About “…”: ` | p5:336-338 |

## 7. Windows (p4 renderers `R.X`; `c = {w, tk, co, ph}`)

Fixture legend: `CO[tk]` issuer record (`name sector ex fye filer shares px[6] ref[6] pxNote[6] lo52 hi52 event{q range date time when call ts} prints[8] ern[8]{eE eA rE rA rx}`); `NS` NSTR deep fixture (`is bs cf fy25 days kpi{nrr rpo c100 auto gm opm dso}`); `EST`, `GUIDE`, `VALH`, `OWN`, `CALL`, `LASTCALL`, `DELIVERED`, `DOCS`, `NEWS`, `CAL`, `WEEKS`, `ECO`, `METRICS`. Non-NSTR issuers show a shallow view plus an `empty()` card ("scripted for NSTR only in this demo").

### 7.1 What each renderer shows

| Code | Shows | Fixture reads | Interactions (`data-a`) |
|---|---|---|---|
| DES (p4:28) | name, price, change, 52-week range bar, next or last print card with state pill, key stats (market cap, EV, P/E TTM GAAP, P/E NTM non-GAAP, EV/NTM revenue, FCF yield, net cash, diluted shares) each with a dated `pv`, hot-button row | `CO` px ref pxNote lo52 hi52 shares event; `NS.bs` cash debt; `NS.is` eps; `NS.cf` fcf | `open` EVT ERN NOTE and the hot row |
| PROF (p4:53) | description, revenue mix and geography bars, customers (>10% customer, public-sector share, customers over $100k, largest receivable), competitors, leadership, risk factors with New or Changed pills | `NS.kpi.c100`, `DOCS` refs, static prose | `cite` chips |
| VAL (p4:68) | multiples table: now, 1y average, 5y range bar with peer tick, peer median; EV bridge with date and source per input; "N days apart" flag when over 60 | `nsVal`, `VALH`, `NS.bs`, `NS.is.eps`, `NS.cf.fcf` | `cite`, `pv` |
| KPI (p4:86) | 7 company KPIs by 8 quarters (pending quarters blank, `est` for consensus), DSO flagged, bar chart of the selected row | `NS.kpi`, `QL` | row click `set m` |
| OWN (p4:102) | insider and short-interest pills, top holders with QoQ change, insider transactions, diluted shares sparkline | `OWN.*` | insider row `cite` f4 |
| G (p4:134, `P.G` 143) | canvas price chart with volume, earnings markers (E with next-day move), compare line, implied-move band (NSTR, pre-print), hover readout | `series()` synthetic, `CO.px/ref`, `EST.implied` | range seg `set range` (1D 5D 1M 6M 1Y), `toggle cmp`, `toggle noImp`; hover |
| FA (p4:173) | IS, BS or CF; Q, A or TTM columns with start-to-end dates and source per column; GAAP or non-GAAP (IS only); QoQ rows; clickable cells citing the source; pills for unaudited or 10-Q-filed | `NS.is/bs/cf/fy25/days/qr/src`, `CO.ern` for shallow | `set stmt/per/basis`, `toggle qoq`, `copy-fa` (TSV), cell `cite` or `nosrc` |
| ERN (p4:210) | 8 quarters: EPS and revenue estimate vs actual, surprise pills (EPS suppressed within $0.05 of zero), next-day move with bar; beat counts, average surprise, average move | `CO.ern`, `prints`, `EST.implied`, `reported` | NSTR current row opens EVT |
| EE (p4:224) | consensus table (value, high, low, count, 30d and 90d change, guide mid); distribution dot plot with guidance band; Q4 revenue revision trend; state pill live, frozen or revised | `EST.rows`, `EST.q3` | row click `set row` |
| GUID (p4:241) | each guidance issue: range, mid, change vs prior, consensus at issue, mid vs consensus, actual, outcome (above, in, below range, open, implied); FY range-by-issue chart | `GUIDE`, `DOCS` | `cite` per release |
| EVT (p4:259) | phase steps; pre-print countdown and "the bar" tiles; post-print tiles (revenue, EPS, guidance, NRR, RPO, DSO, FCF) with sparklines; move vs implied band; call key moments; after-print revisions; 10-Q card; thesis tally | `CO.event/ern`, `NS.kpi/is/cf`, `EST`, `CALL`, `state.checks` | `open` NOTE, `ask`, `cite`, "Open diff in CF" |
| TR (p4:292) | pre-call: last call's commitments; live or after: topic index with counts, search, speaker list, lines with flag and topic pills, "compare with last call" (kept or not kept) | `CALL`, `LASTCALL`, `DELIVERED`, `state.trCount` | `set topic`, search input, `toggle cmp`, `ask`, `cite` |
| CF (p4:311) | document index (8-K, 10-Q, transcript, estimates, 10-K, Form 4, IR), meta list, body with highlighted anchor paragraph, added or changed diff vs prior filing, not-yet-available docs disabled | `DOCS`, `DOC_ORDER`, `docAvail`, `CALL` | `doc`, `toggle diff`; `w.st.anc` highlight |
| N (p4:327) | feed by kind (filings, company, analyst, macro), New badge for items after the previous phase, Open source and Ask buttons | `NEWS` | `set k`, `toggle all`, `cite`, `ask` |
| QM (p4:335) | sortable watchlist: last, change, print date, status, last EPS surprise, revenue YoY, P/E TTM, per-row alert toggle; row loads the group ticker | `CO.*`, `ern`, `state.alerts` | `sort`, `load`, `alert` |
| CAL (p4:348) | week view BMO or AMC per day, watchlist tint, reported or upcoming pill with EPS surprise, week paging, show-all toggle | `CAL`, `WEEKS`, `CO.ern[7]` | `set wk`, `toggle mine`, `load` |
| ECO (p4:358) | releases with importance dots, prior, consensus, actual (pending until published), next release highlighted, high-importance filter | `ECO` | `toggle hi` |
| NOTE (p4:366) | thesis checklist that grades itself (met, missed, partial, pending, with the actual and a cite), add-check form, reset, notes textarea, Ask AI to grade | `METRICS`, `DEFAULT_CHECKS`, `state.checks/notes` | `add-check`, `rm-check`, `reset-checks`, `notes`, `ask` |

### 7.2 Real data needed and existing endpoints (grep of `api/` in this worktree)

Status: **exists** = an endpoint supplies the core of the window; **partial** = some fields exist, others do not; **no source** = no endpoint, and the data is outside the corpus or needs a new provider. Paths are `GET` unless noted. Delayed market data is display-only (DECISIONS-v1.2).

| Code | Real data needed | Best endpoints | Status and gap |
|---|---|---|---|
| DES | identity, delayed quote, 52-week range, next print, market cap, EV, TTM multiples, NTM multiples | `/api/companies/{t}` (name, cik, indexed), `/api/market/{t}/quote`, `/api/market/{t}/stats` (ranges, profile, after_hours, earnings_estimate date), `/api/companies/{t}/overview`, `/api/companies/{t}/valuation-performance`, `/api/calendar?tickers=` | **partial**: NTM P/E and EV/NTM revenue need consensus (external provider); filer status and employees unverified |
| PROF | business description, revenue mix, geography, risk factors with changes, customers | `/api/documents/{t}/latest?form=10-K&item=1`, `/api/companies/{t}/disclosures` (segment and metric tables for covered issuers), `/api/companies/{t}/changes` (10-K Item 1A heading diff), `POST /api/answers` | **partial**: 10-Q risk-factor diff absent (changes is 10-K Item 1A only); competitors and leadership have no structured source |
| VAL | multiples now vs history and peers, dated EV bridge | `/api/companies/{t}/valuation-performance` (valuations with inputs and formula), `/api/companies/{t}/metrics?peers=` (peer median), `/api/market/{t}/history?range=5Y` | **partial**: NTM and 5-year multiple history need consensus and point-in-time fundamentals; EV-bridge definition is a pending approval (PENDING-APPROVALS Q2) |
| KPI | company KPIs by quarter | `/api/companies/{t}/metrics?mode=quarterly` (standard rows, yoy, peer median), `/api/companies/{t}/disclosures` (operating-metric tables, narrative metrics for covered issuers) | **partial**: NRR and RPO-style KPIs only where a disclosure table exists; consensus column has no source |
| OWN | top holders and change, insiders, short interest, share count | `/api/companies/{t}/ownership` (disclosed holders "as printed", share metrics), `/api/companies/{t}/activity/insiders` (Form 4 rows) | **partial**: insiders **exist**; short interest exists only as a delayed row in `/api/market/{t}/stats` ("Short interest / float", api/services/market.py:250); 13F holders have **no source** (no 13F code in `api/` or `fa/`) |
| G | OHLCV bars, filing and earnings markers, ranges, comparison, implied move | `/api/market/{t}/bars` (bars, markers K Q E 4), `/api/market/{t}/history?range=` | **exists** (web `features/charts`); compare-to-index could reuse bars of an index ticker; implied-move band has **no source** (options feed) |
| FA | statements, Q/A/TTM, source per cell, derived flags | `/api/companies/{t}/financials` (periods quarter, annual, ttm; lines with `evidence_id`, `derived`, `formula`), `/api/companies/{t}/metrics/{metric}` | **exists** for GAAP; "ADJ" non-GAAP is **partial** (no adjusted basis in `financial_schemas`; `fa/tables.py` extracts non-GAAP reconciliation tables from filing text for answers, and press-release tier-2 facts are provisional) |
| ERN | 8 quarters of actuals, estimates, surprise, next-day move | `/api/calendar/earnings/reported`, `/api/companies/{t}/overview` (metric_comparisons), `/api/companies/{t}/financials`, bars for next-day move | **partial**: actuals, dates and move exist; estimates **no source**; surprise rule has no Python implementation (PENDING-APPROVALS Q1), so Rust phase 1 had nothing to port |
| EE | consensus, dispersion, revisions | none | **no source**: external estimates provider dependency (corpus is filings only) |
| GUID | guidance ranges per release vs consensus and outcome | text only: `/api/search?q=&tickers=`, `/api/documents/{t}/{accession}` (8-K Ex 99.1), `POST /api/answers` | **partial**: no structured guidance extraction; consensus at issue is external |
| EVT | event state, countdown, actuals vs bar, guidance, reaction, 10-Q diff | `/api/calendar` (date, time, status, announcement, provider_estimate), `/api/calendar/earnings/reported`, overview, financials, `/api/market/{t}/stats` (after_hours), `/api/filings/recent?ticker=` (10-Q filed) | **partial**: consensus bar, implied move, frozen snapshot and call state need external feeds; 10-Q diff beyond 10-K Item 1A is missing |
| TR | call transcript, topics, compare with last call | none | **no source**: transcripts are outside the corpus (DECISIONS-v1.2 corpus scope; licensed transcripts are an expansion decision in PRODUCT-GOAL). Render the "call transcript not included" state |
| CF | filing index, reader, highlighted passage, diff | `/api/companies/{t}/filings`, `/api/filings/recent`, `/api/documents/{t}/{accession}` (paged, `chunk_id`), `.../find`, `/api/search`, `/api/companies/{t}/changes` | **exists** (web `features/documents`, `evidence`); diff is 10-K Item 1A headings only; estimates, transcript and IR entries in the prototype's index do not exist |
| N | filings, company and regulatory news, macro | `/api/watchlist/feed?tickers=`, `/api/filings/recent`, `/api/companies/{t}/activity/news` (source tiers official, press, community) and `/events`, `/api/calendar` (economic) | **exists** for filings and company news; analyst items (price-target notes) have **no source** and sit near advice language |
| QM | watchlist prices, print dates, last surprise, revenue YoY, P/E, alerts | `/api/watchlist?tickers=`, `/api/grid?tickers=` (up to 5), `/api/calendar?tickers=`, `/api/calendar/earnings/reported` | **partial**: surprise **no source**; alerts are browser-local (`web/src/features/alerts`), no server push or background monitoring (DECISIONS) |
| CAL | earnings calendar by week | `GET /api/calendar` (earnings events, feed status, coverage window, announcement basis) | **exists** (web `features/calendar`); EPS-surprise pill has no source |
| ECO | economic calendar with prior and actual | `/api/calendar` (economic events with previous and actual), `/api/calendar/economic/releases?family=`, `/api/calendar/economic/mentions` | **exists**; consensus column is **excluded by decision** (no economic forecasts); keep the column out |
| NOTE | metric resolvers, thresholds, notes | metrics from FA, KPI, GUID and EVT sources; storage is browser-local investigations (`web/src/features/research`) | **partial**: persistence exists locally; "Q4 guide midpoint" and "NRR" resolvers depend on GUID and KPI sources |

**External provider dependencies (not in the corpus):** consensus estimates and revisions (EE, ERN, EVT, DES NTM, CAL and QM surprise); options-implied move (G, EVT); call transcripts (TR, EVT call moments, AI); 13F holders (OWN; short interest is a delayed stats row only); index series for compare if not served from bars; analyst actions. Live (non-delayed) prices are not offered; DECISIONS limits market data to delayed display-only context.

## 8. AI dock

- **Context** (`aiCtx`, p5:164): issuer follows the focused window (`winTk`) or locks to the issuer at the moment of locking (`Follows focus` / `Locked · TK`, p5:316); chips show issuer with group dot, Period, Sources n/4, As of, From-window (p5:166). Threads are per issuer, in memory (`state.threads[tk]`). Placeholders and suggested prompts adapt to the clock phase and the focused window (`PROMPTS`, `WINPROMPT`, p5:171-174).
- **Entry points:** compose box; suggested prompts; per-window "AI" button and `Ctrl+K` (focus the box with a window-specific placeholder, p5:326); "Ask" pills inside TR lines, N items, EVT and NOTE; selection button. Sending while the dock is hidden shows it (and opens the bottom sheet on narrow screens).
- **Source scope** (p5:165-170, 235-239): four checkboxes (Filings 8-K/10-Q/10-K/Form 4; Call transcripts; Estimates snapshot; Press releases), all on by default, with per-type "N available" counts. Scope applies to **new** answers only. Exclusion: a claim whose every citation belongs to an unchecked type is dropped and counted; a claim with mixed types keeps only the allowed citations; calculation rows citing unchecked types are removed (derived rows stay). If nothing remains: "Nothing in the checked sources answers this. Widen Sources…" and the Answered list is cleared.
- **Coverage block** (`.cov`, p5:182): rows **Answered** (green), **Not found** (red), **Excluded** (amber, "N claims from <type> (unchecked in Sources)") and **Note** (e.g. period mismatch: "You asked about full-year guidance; Q4 is included because…"). Shown only after the answer finishes. This answers second-opinion P0 #7.
- **Streaming** (p5:184-188): the answer object is built up front; `sendAI` pushes a thread entry and reveals one claim per 380 ms after 420 ms, re-rendering the thread; the caret shows until the last claim; then calculation details, coverage and action buttons appear. Reduced motion shows claims with no delay. The answer header says "Scripted answer · N sources".
- **Citation chips** (p5:157-161, 322): a chip click calls `openSource(ref)`: unknown or not-yet-available documents toast an error; `tr-q3#lN` opens TR pinned to NSTR at that line; otherwise `openFn('CF', {st:{doc, anc, diff:true}})` (pinned to NSTR unless the focused window already follows NSTR), then `scrollAnchor` puts the anchored paragraph 30 px below the reader top. The paragraph gets `.hit` (accent background and 2px inset bar). "Open first source" does the same for the first citation.
- **Refusal and limits** (all scripted): issuers other than NSTR get a short answer and a Not-found row; terms outside the sources ("gross churn", headcount, "whisper numbers", dividends) go to Not found; "RPO or deferred-revenue guidance (NSTR does not guide these)"; unmatched questions answer "I could not find that in the selected NSTR sources" and list the question under Not found; pre-release questions say the data is not released at the demo clock. No investment advice is offered.
- **Real replacement:** `askStream()` in `web/src/api/answers.ts` over `POST /api/answers` ([CONTRACT-answers-v1.md](../CONTRACT-answers-v1.md)). Frames: `status` (label, node, draft) → `progress` (**word count only**; draft text never leaves the server) → `answer` (verified result) → `background` (web card, zero or more) → `done`; `error` frame or HTTP 409 for setup. Request carries `context_ticker`, `enrich`, `web_tiers` and optional `filing_scope {ticker, accessions[1..2]}`. Mapping: caret and status line while `status`/`progress` arrive; coverage from `presentation` (`withheld_summary`, `withheld_items`, `sources_count`, `tier_chip`), `evidence_unavailable`, `outside_corpus_transcript`, `omitted_*`, `next_actions` and `filing_scope.message`; citation chips from `presentation.citations` (kind passage, fact, derived; `accession`, `evidence_span`, `url`); refusal routes (`refusal`, `out_of_scope`, `quota_exceeded`) from `route`. Gaps: there are no transcript, estimate or press-release source types to toggle (real scope is exact filings plus web tiers), and no per-question-part Answered/Not-found list exists yet in `presentation`.

## 9. Acceptance checks

### 9.1 The prototype's checks, rewritten for real data

Prototype evidence: all items below are "reported verified" in the handoff (puppeteer, `file://`, 60 renders). None is re-run here, and none is verified on real data yet.

| # | Prototype check | Acceptance on REAL data (planned) |
|---|---|---|
| 1 | 6 phases × 5 pages × 2 themes render with no errors, overflow or console errors | 5 pages × 2 themes × S/M/L density render without console errors, overflow, or "window failed to render" for at least 4 real corpus issuers chosen to cover: print upcoming, reported within a week, 10-Q filed, and one of the six no-fact companies (APA, DTE, SYF, TFC, VMRK, XEL). Every window shows data, an explicit empty state, or an explicit "not available" reason; none shows another issuer's data |
| 2 | `AAPL DES` is refused; the current issuer is never substituted | A symbol absent from `/api/symbols` (e.g. `ZZZZ DES`) is refused with "Nothing changed" and a suggestion. A directory symbol that is not indexed shows its coverage state (`CompanyOut.ingested`, `can_ingest`) and does not open empty windows. A real corpus issuer (`AAPL DES`) opens DES for AAPL, never for the previous issuer. Hazard 1 decided first |
| 3 | `NSTR FA Q ADJ` works | `TICKER FA Q ADJ` parses to FA, quarterly, adjusted. Basis chip states the exact basis. If the source cannot supply the adjusted basis the command opens GAAP with a visible "adjusted basis not available" message instead of silently showing GAAP |
| 4 | Drag-move snaps to the grid; dot grid only while dragging | Same on the 24×12 grid at 1440×900 and 1920×1080; ghost shows target; dot grid appears only during drag; new rect persists across reload; charts redraw with real bars after the move |
| 5 | Resize works | All 8 handles; minimum 4×3; clamped to workspace; keyboard Ctrl+Shift+arrows; table and chart windows reflow at their own width (container query) |
| 6 | Drag-to-swap by dropping on the title band | Dropping on a title band exchanges geometry and toasts; dropping on a body is handled by the chosen rule (hazard 3); both windows keep their own data |
| 7 | Tile arranges only open windows; Undo restores | Tile never opens, closes or re-fetches; Undo (button, command, Ctrl/Cmd+Z, close toast) restores geometry and closed windows. Decide whether link and pin changes are undoable |
| 8 | Link menu changes group; multi-issuer warning fires and clears | Changing a group's issuer refetches every unpinned window in the group and no window in it ever shows the previous issuer after settling; pinned windows stay; toast lists kept issuers; warning appears for 2+ issuers among non-global windows on the page and clears when reduced |
| 9 | AI answer streams with a caret | While `status` and `progress` frames arrive the dock shows the status label, a word count and the caret; the verified answer appears at the `answer` frame; rating enables at `done`; error and 409 paths show the setup banner and hold the question |
| 10 | Coverage block present; source-scope exclusion works | Every grounded answer shows what was answered, what was withheld or not found, and the exact source scope (`filing_scope` with its `message`; web tiers). Choosing a filing scope restricts evidence to those accessions (server-enforced); excluded material is listed |
| 11 | Citation chip opens the highlighted paragraph in CF | Clicking a chip opens the cited accession in CF, scrolls to the passage and highlights it; the highlighted text equals `evidence_span.text`. Fact and derived citations open the cell with formula and inputs |
| 12 | 390px: no horizontal scroll, AI sheet off-screen | At 390px `document.scrollWidth <= 390` on every page; one window at a time with a switcher; sticky command bar; AI sheet closed by default (transformed off-screen, not focusable) and opens from the FAB with focus management |

Added for real data (not prototype checks): **13** keyboard and a11y: every shortcut in 6.5 works and does not collide with existing app hotkeys (hazards 5, 6); focus-visible, roles and live regions hold; reduced motion honoured. **14** provenance: every number shows source and as-of; FA headers show start to end dates; annual is not a sum of quarters; GAAP and adjusted are never merged; EV bridge inputs are dated. **15** event states (pre-print, released, 10-Q filed) come from calendar plus filings; unavailable consensus or transcript states are explicit. **16** calendars: earnings and economic calendars retain their current behaviour (AGENTS.md scope). **17** persistence: layout, density, theme, notes survive reload and have a reset; storage failure degrades silently.

### 9.2 Second-opinion P0 items and where the prototype answers them

| P0 | Prototype answer | Port note |
|---|---|---|
| 1 strict parser | tokens, refusal, args, autocomplete, history (6.2-6.3) | hazard 1 |
| 2 colour link groups, lock, multi-issuer ribbon | section 4 | |
| 3 snap grid, auto-placement, Tile only tiles, undo | section 3 | hazard 3 |
| 4 viewport-fit workspace | `.app` grid fills 100% height; geometry in cells | |
| 5 DES split | DES, PROF, VAL, KPI, OWN | |
| 6 phase-aware earnings model and thesis checklist | EVT, NOTE | section 5.3 |
| 7, 8 coverage block, docked AI, per-claim citations, phase-aware chips | section 8 | |
| 9 provenance badges, 13px default with density | section 1.3, `.pv` | |
| 10 global shortcuts, mobile one-window mode | 6.5, narrow rules | |
| Guidance tracker, filing diff | GUID, CF diff | GUID has no structured source |

## 10. Hazards and decisions for the builder

1. **Function codes collide with real tickers** (CF, TR, G, N, AI, EE and others are listed symbols). The prototype classifies a ticker before a function (p5:259). Decide a positional grammar (ticker first, function second, directory lookup only for token 1) before porting the parser.
2. **`zTop` grows on every focus** and is persisted (p5:4, 53). Past about 690 focus events window z-index exceeds the maximized layer (700), the ghost (800) and the palette (900). Renumber to 1..n on focus.
3. **Drops are not collision-aware** (p5:97): overlap is allowed on body drops, swap only on the title band. Decide: overlap, push, or reject.
4. **Undo gaps:** link, pin, group, page changes are not undoable; opening with a split pushes two entries (p5:63, 68).
5. **Ctrl+K** asks AI about the window (p5:346), but `web/src/lib/hotkeys.ts` and the symbol search own Cmd/Ctrl+K and `/`. Merge: the command line replaces the symbol search; give AI-about-window another key.
6. Existing hotkeys: bare `1`-`9` select work tabs, `[`/`]` step evidence, `e t d N ?` act. Prototype `Alt+1..5` and `?` coexist; `Alt+[ ]` is scaffolding.
7. Pinned focus silently retargets ticker commands to the **red** group (p5:137). Make the target explicit in the message or the UI.
8. Enter on a partial token runs the top suggestion (p5:274). Confirm that is wanted for real tickers (`GO` could run `GOOG`).
9. The AI reveal is simulated; the real `progress` frame is a word count. Do not promise token streaming.
10. Single window per function and group (reuse rule, section 3) is a product decision; document it in the help sheet.
11. The prototype computes multiples, surprise, EV and DSO in the browser (`nsVal`, `surprise`, p3:19, p4:20). Use server or Rust-core results with evidence ids instead; do not recompute client-side (surprise has no approved rule yet).
