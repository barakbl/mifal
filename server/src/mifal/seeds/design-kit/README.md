# Design kit

The fixed set shipped with mifal and served to demos from `/api/design-kit/<file>` (no CDNs, no per-demo npm):

- `kit.js` sets `window.kit`: `state(v)` (`get()` / `set()`), `effect(fn)`, `html(el, markup)`, `esc(text)`.
- `icons.js` sets `window.icons`: `svg(name, {size})` and `names`.

They are classic scripts: `<script src="/api/design-kit/kit.js"></script>`. Demos run in a sandbox with no network.
- `pin.js` is not for demos to load: mifal adds it to every served demo page so the studio can drop comment pins on it (postMessage only).
