# In-app EPUB reading (server-side) + HTTP Range streaming

## Why not epub.js

epub.js is the wrong tool for large books behind Cloudflare Access:

- It does a **full download** of the whole file — its internal "Range" handling is DOM ranges (EpubCFI), NOT HTTP `Range` requests. A 12 MB+ book fails the fetch through the proxy: the server logs `200`, the client never gets the full body, and the fetch rejects with "Load failed".
- It needs **JSZip as a separate global** (`window.JSZip`) — JSZip is not bundled in `dist/epub.min.js`. Load `jszip.min.js` before `epub.min.js`, or the factory gets `undefined` and unzip throws.
- Its `determineType` picks zip-vs-directory from the URL extension: the URL must end in `.epub`, otherwise it treats the URL as an unpacked directory and fetches `META-INF/container.xml` relative to it → 404. (Confirmed in source: `determineType` maps no-extension → "directory" mode.)

So for this app, parse the EPUB server-side and ship small chapter JSON + lazily-served images.

## Server-side recipe

`_epub_chapters(slug, subkey, data)` → `{title, chapters: [{title, html}]}`:

1. `zipfile.ZipFile(io.BytesIO(data))`; read `META-INF/container.xml` → `<rootfile full-path>` = OPF path.
2. Parse the OPF with `xml.etree.ElementTree`: `<manifest>` = id→href map; `<spine>` = ordered `<itemref idref>` list; title from `<dc:title>`.
3. For each spine idref: resolve href relative to the OPF dir (`posixpath`), read the XHTML, extract `<body>…</body>` (drop the html/head wrappers and any `<?xml?>`/`<!DOCTYPE>`), strip `<script>`.
4. Rewrite every `src="…"` (relative image path) to `/api/epub-res/{slug}/{subkey}/{quote(abs_zip_path)}`, where `abs_zip_path = posixpath.normpath(join(chapter_dir, src))`. Verify it exists with `zf.getinfo()` before rewriting; leave `http(s):/data:/#` srcs alone.
5. Chapter title: the `<title>`, else first `<h1-6>`, else the href.

Endpoints:
- `/api/epub/{slug}/{subkey}` → `JSONResponse(_epub_chapters(...))`. Small JSON — a map-heavy book is ~640 KB, vs **53 MB if you base64-inline the images**. Never inline images.
- `/api/epub-res/{slug}/{subkey}/{path:path}` → `Response(zf.read(path), media_type=mimetypes.guess_type(path))`.
- Cache the raw epub bytes per (slug, subkey) in a module dict so image requests don't re-read MinIO.

Frontend: fetch `/api/epub/...`, render one chapter at a time with prev/next + a position counter. Pin the nav bar to the BOTTOM (`position:sticky; bottom:0`) — easier to reach on phone. Place the nav element AFTER the chapter content in the DOM, otherwise sticky-bottom has nothing to stick against.

## HTTP Range in a FastAPI proxy

`/api/raw/{slug}/{subkey}` should answer `Range` so lazy loaders and the PDF iframe work:

- Get total size with `client.stat_object(BUCKET, key).size`.
- Parse `Range: bytes=(start?)-(end?)` and handle all three forms: `bytes=0-1023`, `bytes=1024-` (open-ended), `bytes=-2048` (suffix = last N bytes — how a zip central directory is read). Suffix form: `start = max(0, total - N); end = total - 1`.
- Read the slice with `client.get_object(BUCKET, key, offset=start, length=end-start+1)`.
- Return `206` with `Content-Range: bytes {start}-{end}/{total}`, `Accept-Ranges: bytes`, `Content-Length: {length}`.
- Out-of-range → `416` + `Content-Range: bytes */{total}`. Full request → `200` + `Accept-Ranges: bytes`.

## Headless-testing browser JS (jsdom + vm)

Run a browser library (epub.js, etc.) against the app without a browser:

```js
const { JSDOM } = require("jsdom");
const vm = require("vm");
const dom = new JSDOM("<!doctype html>...", { url: "http://127.0.0.1:8000/", pretendToBeVisual: true });
const sandbox = { window: dom.window, self: dom.window, document: dom.window.document,
  DOMParser: dom.window.DOMParser, XMLHttpRequest: dom.window.XMLHttpRequest,
  navigator: dom.window.navigator, Node: dom.window.Node, URL, console,
  setImmediate, clearImmediate, setTimeout, clearTimeout,
  TextEncoder, TextDecoder, Uint8Array, ArrayBuffer,
  btoa: s => Buffer.from(s, "binary").toString("base64"),
  atob: s => Buffer.from(s, "base64").toString("binary") };
sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
vm.runInContext(jszipSrc, ctx);   // load JSZip first
vm.runInContext(epubSrc, ctx);    // then epub.js — both UMDs take the browser branch
const book = sandbox.window.ePub(url);
book.loaded.navigation.then(() => console.log("OK", book.packaging.metadata.title));
```

Two gotchas that make this fail:
- The sandbox must NOT expose `module`/`exports`/`require`, or the UMD bundles take the CommonJS branch and try `require("JSZip")` instead of using `window.JSZip`.
- Add `setImmediate`/`clearImmediate` to the sandbox — JSZip's pako shim calls `setImmediate` and throws `ReferenceError` without it.
