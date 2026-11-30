# Client-side readers (ePub, media) in a single-file FastAPI app

Recipes for the browser-side of a self-hosted reader (KB reader app): in-app
viewing of source files without opening a new tab.

## ePub reader — epub.js

Use **epub.js** (the standard browser EPUB renderer: pagination, CSS, images,
TOC) — a server-side ZIP-to-chapters hack loses styling and is not worth it
when the user accepts a dependency.

- **epub.js 0.3.x does NOT bundle JSZip.** `dist/epub.min.js` is a UMD whose
  browser branch calls `e(window.JSZip)` at load — if `JSZip` is undefined the
  book constructor throws before rendering. Load `jszip.min.js` BEFORE
  `epub.min.js`. Verify with `grep -o 'e(window.JSZip)\|t.JSZip' epub.min.js`.
- **Self-host both libs, don't CDN.** An Access-gated app should not depend on
  a public CDN the user's device may block/throttle. Download to
  `<app>/static/`, serve via `app.mount("/static", StaticFiles(directory=...))`,
  reference `/static/jszip.min.js` then `/static/epub.min.js`.
- **Pass a URL ending in `.epub` — never `arrayBuffer()` the whole file.**
  epub.js `determineType` reads the URL extension: `.epub` → zip mode (lazy,
  range-based loading); no extension → "directory" mode, which fetches
  `<url>/META-INF/container.xml` and 404s (the book "fails to load" for no
  visible reason). Call `ePub('/api/raw/{slug}/{subkey}.epub')` and strip a
  trailing `.epub` (or any known ext) from `subkey` server-side before the
  lookup. Fetching `arrayBuffer()` first downloads the ENTIRE book up front — a
  heavy illustrated epub then fails through Access (Safari reports "Load
  failed") where lazy loading would not.
- **The proxy must answer HTTP Range requests**, or epub.js cannot lazy-load and
  falls back to a full download. Handle all three byte-range forms: `bytes=0-N`,
  `bytes=N-`, and suffix `bytes=-N` (the zip central directory is read from the
  END, so `bytes=-N` means "last N bytes": `start = max(0, total-N)`, NOT
  `bytes=0-N`). Get the size via `stat_object`, then MinIO
  `get_object(offset=start, length=end-start+1)`, return `206` with
  `Content-Range: bytes start-end/total` + `Accept-Ranges: bytes`. A full
  response still returns `200` with `Accept-Ranges: bytes`.
- Render: `book.renderTo(el, {width:'100%', height:'100%', spread:'none',
  flow:'scrolled-doc'})`, then `rendition.display()`; wire prev/next to
  `rendition.prev()/next()` and progress to `rendition.on('relocated', ...)`.
  The container must have a definite height (flex `flex:1; min-height:0` in a
  flex column whose ancestor has a fixed height) or epub.js renders 0px tall.

## Never base64-inline binary assets into a JSON/HTML response

Inlining EPUB images as `data:` URIs turns a map/illustrated book into a ~50 MB
JSON response the browser chokes on. Serve resources LAZILY: rewrite `src` to a
separate streaming endpoint (`/api/res/{slug}/{subkey}/{path}`) that reads the
bytes from the source on demand. Keep the catalogue payload text-only.

## IntersectionObserver "sentinel" pattern (sticky / picture-in-picture player)

Do NOT observe the element you MOVE. A PiP player that relocates the `<video>`
into a fixed mini-box loops: move → observer sees "intersecting" → move back →
observer sees "not intersecting" → move → …

Observe a stable **sentinel** instead — a 1px marker div that stays put at the
video's original position. The observer then drives both directions
symmetrically with no disconnect and no scroll-listener:

```js
new IntersectionObserver(entries => entries.forEach(e => {
  if (e.isIntersecting) { if (miniMode) exitMini(); }
  else { if (!miniMode && playerEl.src) enterMini(); }
}), { threshold: 0, rootMargin: '-50px 0px 0px 0px' }).observe(sentinelEl);
```

- `threshold: 0` fires only when the sentinel is fully out of view.
- `rootMargin: '-50px 0 0 0'` subtracts a fixed 50px header, so "out of view"
  means "slid behind the header", not "fully off-screen".
- The sentinel must stay put: moving the video out of a flex column shifts the
  content below it up, so keep the sentinel where it is and let the mini-box
  overlay independently; add bottom padding to the scroll container equal to
  the mini-player height + offset so content isn't hidden behind it.

## Verify a browser lib without a browser (jsdom + vm)

A `curl 200` proves the route answers, not that the renderer loads. To actually
confirm a UMD lib (epub.js, JSZip) parses against your live endpoint, run it in
Node with a browser-like sandbox: `vm.createContext` over a `jsdom` window,
expose `window/self/document/DOMParser/XMLHttpRequest/Node` but NOT
`module/exports/require` (so the UMD takes the browser branch), and add
`setImmediate/clearImmediate` (JSZip's pako polyfill needs them). Then
`ePub('http://127.0.0.1:8000/api/raw/slug/sub.epub')` and assert
`book.loaded.navigation` resolves — this caught the `.epub`-extension bug that a
status-code check missed.
