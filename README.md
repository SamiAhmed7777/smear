# Smear CMS
A static-first publishing system written in Blood. Unlike a WordPress/PHP
compatibility layer, Smear builds static, accessible pages from explicit content
blocks with drafts and revision checks. It uses Blood's own HTML package rather
than implementing escaping. Experimental, not a hosted multi-user CMS.

## Run
Install official Blood 0.0.27 (and Clang 16+ for native executables).
```sh
blood pkg lock
blood check
blood lint
blood test --engine vm
blood build -o smear
python3 tools/publish.py ./smear examples/site.json output
```
The wrapper invokes the native command with a JSON request and writes its
validated artifacts into a new directory (refuses existing output). Open
output/index.html in a browser. The core also accepts one JSON line on stdin
and returns one JSON line. Commands: new (title, description), save (site,
page, expected), publish/unpublish (site, slug, expected), compile (site).
Save always makes a draft; revision 0 creates a page, and edits require its
current revision. This is local authoring, not authentication or a network API.

Content is plain-text paragraph and heading blocks, plus `video` blocks. Rendering escapes title,
description and content, restricts slugs, excludes draft pages and includes
semantic landmarks and visible keyboard focus. The theme is built-in; no
arbitrary markup, media uploads or plug-ins yet. Rebuild into a new directory so
unpublished content cannot survive as stale output. Deploy only public artifacts,
never authoring JSON containing drafts.

### Video blocks
A page block `{"kind": "video", "text": "<id or YouTube URL>"}` embeds a video.
The text accepts a bare 11-character id or the same links as the portal
(`youtu.be/ID`, `youtube.com/watch?v=ID`, `/shorts/`, `/embed/`, `/live/`, `/v/`,
with `www.`/`m.`/`music.`/`youtube-nocookie.com` hosts); anything else fails
validation. Each block renders a click-to-play facade: a `i.ytimg.com` poster
with a play button, no iframe in the HTML. When a site has at least one video
block, the build also emits a small `smear.js` and every page loads it with
`defer`; it swaps the button for the `youtube-nocookie.com` iframe on click, so
no YouTube frame is requested until the visitor asks for it.

Next: native executable acceptance, persistent revision store (using Blood
bsqlite), authoring UI, safe media pipeline, theme API and export/import.
Existing Bloodpress is an independent WordPress compatibility project;
Smear is not a fork or duplicate of that project.

## Personal website reference migration (preview)
The owner-selected migration target is `blood.sami-ahmed.net`, separate from
the current WordPress site at `sami-ahmed.net`. The homepage, theme, article
and archive are compiled by native Blood, not PHP or a WordPress runtime.
The portal accepts structured sections, cards, articles and constrained media
URLs; it does not execute source theme templates or plugin code.

```sh
blood build -o smear
python3 tools/publish.py ./smear examples/sami-ahmed-portal.json preview --portal
python3 tools/check_portal.py preview
python3 -m http.server 8000 --bind 127.0.0.1 --directory preview
```

This is a **reference preview**, not deployment or complete migration. The
layout and public content are based on the existing personal site, with
original public media and font references still pointing at its static assets.
The homepage and one full article are local; other recent entries link to
their original pages pending content export. The Beep feed and message
delivery are deliberately disconnected; no form pretends to send messages.
The original broken church path links to the church's public domain instead.
### YouTube videos
Videos are referenced, never bundled. In the homepage "writings" section list ids
or links: `"videos": ["dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ"]`. In an article
body add a paragraph `video: https://youtu.be/dQw4w9WgXcQ` (or `youtube: ...`).
Accepted links: `youtu.be/ID`, `youtube.com`, `www.`/`m.`/`music.` variants and
`youtube-nocookie.com` with `/watch?v=`, `/shorts/`, `/embed/`, `/live/` or `/v/`;
any other host, id or shape fails the build. Each video renders as a click-to-play
facade (poster from `i.ytimg.com` plus a play button); `portal.js` swaps in the
`youtube-nocookie.com` iframe with autoplay on click, so no YouTube frame loads
until the visitor asks for it. The preview CSP already allows both hosts.

Preview documents are marked noindex/nofollow. Existing payment links are
outbound links only; no payments, credentials or paid resources are created.
The tiny fixed JS file provides client-side contact identifier copying and
click-to-play video facades.
Before a domain launch: import remaining public content and approved media,
validate desktop/mobile/accessibility against the original, connect native
feed and message delivery, configure HTTPS on authorized existing hosting,
and remove preview indexing restrictions only after owner acceptance.

The personal-site example and referenced photos, logos, fonts and prose remain their respective owners' content; the software license does not grant rights to that material.
