# Navigation

The frame of the app: the desktop header, its More menu, the phone tab bar and its More sheet, and the command
palette. They all come from **one definition** in `web/src/components/app-nav.tsx` (`DEFS`); the functions
`headerNav`, `tabBarNav` and `paletteNav` derive each surface, so a destination added there shows up everywhere.

## Desktop header (md and up)

One row that never wraps, at any width from 1024 px up, on every page (one width rule, `max-w-[100rem]`).

- **Primary links** inside a repo: Inbox, Board, Dashboard, Knowledge, Follow-ups. Outside a repo: Inbox, Repos, Dashboard.
  Inbox is always first and carries the attention count as a badge (no badge at 0, "99+" above 99).
- **More** menu, in this order: Workflows, Logs, Manager, Deploy, Repo settings, then under an **All repos** heading Toggles, Skills and
  Global settings. Outside a repo it holds Toggles, Skills and Global settings, and "Back to <last repo>" first when
  there is a last repo (one click away).
- **When the links do not fit**, the last ones move into More (they sit first in the menu), never onto a second line.
  `useOverflowCount` (`web/src/hooks/use-overflow-count.ts`) measures a hidden copy of the row against the width the nav
  has left (`ResizeObserver`), so it also copes with a docked chat that narrows the page.
- The repo switcher keeps a minimum width (about 9 rem) and cuts the name with an ellipsis; the full name is its
  tooltip and its menu. The runtime pill shows its long text (`Running · 2 active`) only from `xl` up and the short
  one (`2 active`) below that, before anything else gives way. The search box is an icon below `xl`.
- The More menu is a keyboard menu: Enter/Space/ArrowDown opens it, arrows move, Enter chooses, Esc closes and focus
  returns to the trigger. The current page has `aria-current="page"`. More itself is highlighted (and has
  `aria-current="true"`) while the current page is inside it.

## Phone tab bar (below md)

Five equal tabs, no scrolling, each at least 44 px tall, above the safe-area inset.

- In a repo: **Inbox, Triage, Board, Dashboard, More**. The Inbox tab carries the same count as the header, Triage the untriaged count. The current page's tab, or More, is highlighted.
- **More** opens a bottom sheet: Repos, Daily, Knowledge (with its pending badge), Follow-ups, Workflows, Logs, Manager, Deploy, Repo settings, then Toggles, Skills and Global settings (`tabBarNav` in `app-nav.tsx` is the truth). Choosing an item closes
  the sheet; Esc closes it and focus returns to the tab.
- **The Runtime row** sits right under Search in the sheet, in a repo whose folder is there (as the header's pill). The header has no pill on a phone, so this is where a phone sees the state and pauses the engine: the label "Runtime", the state's dot and short text (`2 active`, `Idle`, `Paused`) and a chevron. A tap opens the pill's details (Sync now, Pause / Resume, the active workflows) below the row, inside the sheet; Sync now, Pause and Resume leave the sheet open, a link closes it. "Setup needed" is a link to Workflows or Repo settings (the same rule as the pill); a failed request says "Offline" and does not open. The code is `RuntimeSheetRow` in `runtime-pill.tsx`, so the pill and the row always say the same.
- Outside a repo: Inbox, Repos, Triage, Dashboard and More. The sheet holds "Back to <last repo>" (when there is a last repo),
  Toggles, Skills and Global settings.

## On-screen keyboard (phones)

iOS Safari does not shrink `dvh` when the keyboard opens, so sheets and composers size from the visual viewport instead.

- `useVisualViewport()` (mounted once in `RootLayout`) sets `--vvh` (visual viewport height) and `--kb-inset` (how much of the bottom the keyboard covers) on `<html>`, and `data-keyboard="open"` while it is up. It also scrolls a focused field into view. Without `visualViewport` nothing is set and the CSS falls back to `100dvh` and `0px`.
- Bottom sheets and drawers offset with `bottom-[var(--kb-inset,0px)]` and cap their height from `--vvh`. `MobileTabBar` publishes its real height as `--tabbar-h` (Daily live uses it) and hides while the keyboard is open.
- `autoFocus` must go through `useAutoFocus()` (desktop only): a field that grabs focus on render opens the keyboard on a phone. Focus on open only when the person opened the sheet to type in it (the typed-yes confirm, through `initialFocus`). `web/src/no-autofocus.test.ts` checks every component.
- Browser check: `web/e2e/mobile-keyboard.spec.ts` (the `mobile` project) simulates the keyboard with a stubbed `visualViewport`; real iOS and Android behaviour is checked by hand.

## Phone rules

What every page must satisfy below `md`; `docs/phone-audit.md` checks the first three on every page, at 360, 390 and 768 px (Chromium) and at the iPhone Duo sizes 466 x 678, 951 x 669 and 669 x 951 px (WebKit), in light and dark. The iPhone sizes add four rules, below.

- **44 x 44 px targets**: every visible control (link, button, input, select, tab, switch) is at least 44 x 44 px on touch sizes. A smaller visible glyph gets a larger hit area (padding, `max-md:h-11`), not a smaller control.
- **No sideways page scroll**: `documentElement.scrollWidth` never exceeds `clientWidth`. Long text wraps (`break-words`, `min-w-0` on flex children) or is cut with an ellipsis and a way to read it; wide content (tables, code, the graph canvas) scrolls inside its own container.
- **No text cut by `overflow: hidden`** without an ellipsis or a way to see all of it.
- **The tab bar** shows on every page that is not a focus view (pages with their own mobile chrome set it in `phone-routes.json`).
- **Text and icons are centred** (`off-center`): the visible text of a tab, button, pill or column title is within 4 px of the middle of its box. A tall box (a 44 px touch target) centres its content (`inline-flex items-center`), it never leaves it at the top.
- **No overlap** (`overlap`): two controls of the same layer overlap by at most 3 px. The board toolbar is *compact* (`compact-bar:` / `wide-bar:` variants in `index.css`) below 768 px and, on touch, up to 1100 px: an unfolded iPhone is 951 px wide with touch sizes, so `md:` alone would give it the desktop row. What does not fit goes into the "..." menu.
- **Menus stay on the screen** (`popup-outside`): a menu, select, popover or tooltip is fully inside `visualViewport` (collision padding of 8 px plus the safe strips, `max-h-(--available-height)`, scrolling inside itself). It **closes** when its trigger loses its box (a header nav that goes `display: none`) and, on touch, when the layout width changes (a fold, an unfold, a turn: each changes the width); a change of height alone (the keyboard) never closes it. This is `useDismiss` in `web/src/components/ui/use-dismiss.ts`, used by the `ui/` dropdown menu, popover, select, tooltip and context menu, the More sheet and the repo switcher. Other dialogs and sheets stay open, so typed text is not lost.
- **Safe areas** (`safe-area`): `index.css` defines `--safe-top`, `--safe-right`, `--safe-bottom` and `--safe-left` from `env(safe-area-inset-*)`. Use the variables, never `env()` in a class: the header, the page body (left and right padding), the tab bar, sheets, dialogs and toasts read them, and the audit sets them (Playwright's WebKit reports 0). The phone's status pill sits about 75 px from the right edge when unfolded.
- **Hints**: there is no hover on a phone, so a tooltip is never the only place for information. Put the text on the page, or behind a tap (`docs/phone-audit.md` lists the pages that need review).
- **Keyboard**: see "On-screen keyboard" above. On touch, Return in a chat composer is a new line and the send button sends; with a fine pointer Enter sends and Shift+Enter is a new line.

## Touch targets

On a coarse pointer (`pointer: coarse`: phones and tablets in touch mode) every tappable control is at least 44 x 44 px.
`web/src/index.css` enforces it for buttons, links, tabs, radios, summaries, selects and inputs. An inline link in a
sentence takes the `touch-target-inline` class (an invisible 44 px hit area); a custom block control takes
`touch-target`. Do not add `max-md:min-h-11`. `web/e2e/touch-targets.spec.ts` audits the main pages in the `mobile`
project; its short allowlist is in `web/e2e/touch-audit.ts` (a dense table opts in with `data-touch="dense"`).

**`Hint` keeps the size of its text.** A `Hint` (`data-hint`) is left out of the 44 px minimum rules: on touch its wrapper is as big as what it wraps, and its 44 px touch area is an invisible centred `::after` (like `touch-target-inline`), except inside a link, button, tab or menu item, where the control around it is the target. A `Hint` never changes the layout of what it wraps; do not patch its call sites. (The old rule made the wrapper `[role="button"]` 44 px tall with its text at the top, so tabs, column titles and pills sat 12-14 px above the middle.) The audit's `touch-target` rule counts that `::after` as part of the target.

**Overlapping hit areas.** `touch-target-inline` is a pseudo-element centred on the link's box. Two inline links less
than 44 px apart get overlapping hit areas (the later one in DOM order wins the overlap): put links that sit side by
side in a row or list with `gap-*` of 44 px between centres, or make them block controls. A parent with `overflow: hidden`
clips the pseudo-element. A link that can wrap over several lines (a `break-all` URL) takes `touch-target-block` instead:
it becomes `inline-block` with vertical padding, so the hit area follows the text and the layout does not move.

## Labels and badges

- "Repo settings" and "Global settings" (never a bare "Settings" except the short tab label, whose tooltip is the full name).
- The Inbox badge is `GET /api/attention`'s `counts.total` (`useAttentionCount`), the same query the Inbox page reads, so the
  header, the tab bar and the page always show the same number; the `attention` event refetches it.
- Counts on a nav item (the Knowledge badge) stay visible. When the item is inside More, More shows a dot; a new
  toggle (Toggles is always inside More) also shows the dot on More.

## Hints on a phone

A native `title=` never shows on a touch screen, so information goes through `<Hint>` (`web/src/components/hint.tsx`). One pattern for the whole app:

- **A tap does the element's own thing** (opens the card, follows the link, presses the button). A **long-press (about 450 ms)** shows the hint as a small popover. On a fine pointer the hint is a tooltip on hover and focus.
- `<Hint focusable={false}>` is for anything inside a card, link, button or tab: badges, label chips, the time, the author, the tab-bar label, the triage chip. Only the long-press opens it, and the click that follows the lift is swallowed, so the card around it does not open. A short tap and a scroll (the finger moves more than 8 px) pass through untouched. On a board the card's drag sensor ignores a touch that starts on such a hint.
- `<Hint>` (focusable, the default) is for a standalone piece of text, such as a truncated name, that has no action of its own: a tap opens the popover. `DisabledReason` works the same way for a disabled control.
- An icon-only button keeps its name in `aria-label`. Wrap it in `Hint` too when it needs an explanation (the sort direction toggle).
- Do not print an explanation as a muted line on every card (the umbrella and needs-a-workflow chips): the chip carries it as a hint.
- If the information is needed to act, show it as text instead (an inline reason under a disabled button, a visible label).
- `web/src/lib/no-info-title.test.ts` fails on a `title=` that does not repeat the element's `aria-label` or its visible text.
- Browser check: `web/e2e/mobile-hints.spec.ts` (the `mobile` project): a tap on a label chip opens the card; a long-press shows the hint and leaves the card closed.

## Command palette

`paletteNav` lists every destination: Go to Inbox, Board, Dashboard, Knowledge, Follow-ups, Workflows, Logs, Manager, Deploy, Repo settings,
Toggles, Skills, and Global settings (plus "All repos" from the repos commands).

## Tests

Unit: `app-nav.test.ts`, `more-menu.test.tsx`, `more-sheet.test.tsx`, `GlobalCommands.test.tsx`. Layout (jsdom has none):
`web/e2e/nav-fit.spec.ts` asserts a single-line header at 1024, 1280, 1440 and 1728 px in both themes, and five
readable tabs at 360 and 390 px.

## Mobile: no sideways scroll

No page scrolls sideways at 360 or 390 px. Wide content (tables, code, logs, the board's columns) scrolls inside its own box; long unbroken text (ids, paths, snake_case names) wraps with `break-words` / `break-all` and `min-w-0`. A toolbar with more than three controls keeps its primary action visible and puts the rest behind a "More" button on phones (the board toolbar's `board-more`). `web/e2e/mobile-overflow.spec.ts` (the `mobile` Playwright project) fails when `scrollWidth > clientWidth` on the main pages.
