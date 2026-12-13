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

- In a repo: **Inbox, Repos, Board, Dashboard, More**. The Inbox tab carries the same count as the header. The current page's tab, or More, is highlighted.
- **More** opens a bottom sheet with the rest in the same order as the desktop menu, plus Knowledge and Follow-ups first:
  Knowledge (with its pending badge), Follow-ups, Workflows, Logs, Manager, Deploy, Repo settings, then All repos: Toggles, Skills, Global settings. Choosing an item closes
  the sheet; Esc closes it and focus returns to the tab.
- Outside a repo: Inbox, Repos, Dashboard, Toggles and More, holding "Back to <last repo>" (when there is a last repo),
  Skills and Global settings.

## On-screen keyboard (phones)

iOS Safari does not shrink `dvh` when the keyboard opens, so sheets and composers size from the visual viewport instead.

- `useVisualViewport()` (mounted once in `RootLayout`) sets `--vvh` (visual viewport height) and `--kb-inset` (how much of the bottom the keyboard covers) on `<html>`, and `data-keyboard="open"` while it is up. It also scrolls a focused field into view. Without `visualViewport` nothing is set and the CSS falls back to `100dvh` and `0px`.
- Bottom sheets and drawers offset with `bottom-[var(--kb-inset,0px)]` and cap their height from `--vvh`. `MobileTabBar` publishes its real height as `--tabbar-h` (Daily live uses it) and hides while the keyboard is open.
- `autoFocus` must go through `useAutoFocus()` (desktop only): a field that grabs focus on render opens the keyboard on a phone. Focus on open only when the person opened the sheet to type in it (the typed-yes confirm, through `initialFocus`). `web/src/no-autofocus.test.ts` checks every component.
- Browser check: `web/e2e/mobile-keyboard.spec.ts` (the `mobile` project) simulates the keyboard with a stubbed `visualViewport`; real iOS and Android behaviour is checked by hand.

## Labels and badges

- "Repo settings" and "Global settings" (never a bare "Settings" except the short tab label, whose tooltip is the full name).
- The Inbox badge is `GET /api/attention`'s `counts.total` (`useAttentionCount`), the same query the Inbox page reads, so the
  header, the tab bar and the page always show the same number; the `attention` event refetches it.
- Counts on a nav item (the Knowledge badge) stay visible. When the item is inside More, More shows a dot; a new
  toggle (Toggles is always inside More) also shows the dot on More.

## Command palette

`paletteNav` lists every destination: Go to Inbox, Board, Dashboard, Knowledge, Follow-ups, Workflows, Logs, Manager, Deploy, Repo settings,
Toggles, Skills, and Global settings (plus "All repos" from the repos commands).

## Tests

Unit: `app-nav.test.ts`, `more-menu.test.tsx`, `more-sheet.test.tsx`, `GlobalCommands.test.tsx`. Layout (jsdom has none):
`web/e2e/nav-fit.spec.ts` asserts a single-line header at 1024, 1280, 1440 and 1728 px in both themes, and five
readable tabs at 360 and 390 px.

## Mobile: no sideways scroll

No page scrolls sideways at 360 or 390 px. Wide content (tables, code, logs, the board's columns) scrolls inside its own box; long unbroken text (ids, paths, snake_case names) wraps with `break-words` / `break-all` and `min-w-0`. A toolbar with more than three controls keeps its primary action visible and puts the rest behind a "More" button on phones (the board toolbar's `board-more`). `web/e2e/mobile-overflow.spec.ts` (the `mobile` Playwright project) fails when `scrollWidth > clientWidth` on the main pages.
