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
semantic landmarks and visible keyboard focus. Four bounded theme presets are built in; no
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

## Smear Studio — visual website builder

Start the local editor (Python standard library only; Blood remains the actual
renderer):

```sh
blood build -o smear
python3 tools/studio.py ./smear
```

Open the printed loopback URL. Click **New site**, choose a theme, create pages,
drag heading/text/video blocks from the palette, reorder using the drag handle
or arrow buttons, edit the text, and save a draft. Preview uses actual Blood HTML
with scripts and external images disabled for authoring safety. Switch between
desktop and mobile widths. Publish a saved page to include it in **Export website**. Saving later draft
edits retains the previous published version. Publish site style explicitly to
change the exported theme. Export downloads a ZIP of the last-published
artifacts. **Save project** downloads both editable and last-published JSON
snapshots; keep it private and reopen it to continue editing. The site does not need a database, PHP, or a runtime to
serve the exported static files.

People and agents can use the same schema-1 project JSON (inside the
`smear-studio-1` envelope); stable block IDs survive reorder. An optional `theme`
is one of `paper`, `midnight`, `studio`, and `garden`. The native
`new`, `save`, `publish`, `unpublish`, and `compile` commands remain
the source of truth. The Studio exposes local `/api/project` actions `snapshot`, `new`, `open`,
`save`, `settings`, `publish`, `unpublish`, `publish_site`, and `save_file`.
Trusted local agents read the current snapshot and submit a mutation with its
`project_revision` plus the page revision for edits. Stale updates return 409,
and no draft edits replace the published snapshot before explicit publication.
Studio keeps authoritative working and last-published snapshots in a private
SQLite database by default (`~/.smear/studio.sqlite3`). Page and project revisions
survive process restarts; two local hosts on the same project database use
transactional compare-and-swap, so a stale agent edit cannot overwrite a human
edit. Native validation happens before commit. To keep projects separate, use
`python3 tools/studio.py ./smear --project-db /private/site/studio.sqlite3`.
On Unix the directory must be 0700 and the file 0600; on Windows keep it in a
user-private ACL-protected directory. Existing unrelated/corrupt databases
are refused, never reset. A portable project JSON remains available as a
separate backup, bounded to 24 MiB (each native compiler request remains 8 MiB).
If first-time initialization is interrupted and leaves an invalid file, preserve
it and create a new private path rather than resetting the file. Process restart
is tested; power-loss recovery and hostile local filesystem tampering are not.
Use `--ephemeral` only for disposable sessions.
The loopback-only origin/token guard is not a multi-user login system. Never
expose it to untrusted local processes or the internet. Layout columns, arbitrary
CSS, media uploads and multi-user hosting remain future work.
Never expose the local Studio directly to the internet.

Native acceptance: `python3 tools/test_studio.py ./smear` checks the actual
compiler/HTTP/ZIP flow, stale revision rejection, draft exclusion, allowed
theme, escaping, stale project rejection, published snapshot preservation,
reopen, unpublish and origin/token rejection. Manual drag/drop and
responsive UI testing are separate from this protocol check.


## Plugin catalog and Beep (offline prototype)

Smear ships a small **declarative** plugin registry at `plugins/catalog.json`.
Each immutable version records its source, SPDX license, explicit capabilities,
relative package path, and SHA-256 of the exact package bytes. The current
archive contains only Smear's own MIT-licensed Beep feed descriptor; it is
not a mirror of WordPress or other third-party catalogs. Do not add outside
packages without verified redistribution rights and review of their
capabilities. The hash checks package integrity, not authorship or the
native Smear executable's identity.

```sh
python3 tools/plugin_registry.py list
python3 tools/plugin_registry.py verify
python3 tools/plugin_registry.py archive smear-plugins.zip
python3 tools/test_plugin_registry.py
```

The archive command creates a fresh deterministic ZIP containing the
verified descriptors, catalog and license; it refuses to overwrite an
existing path. The registry does not download, unpack, install or execute
third-party programs. Only explicitly supported built-in renderers work,
and the compiled Blood code checks grants independently of the registry.

**Beep public feed 0.1.0** has one capability:
`render-inline-public-snapshot`. In Studio, enable the Beep checkbox in
Site settings, save those settings, and add a Beep snapshot block. Edit its
JSON using the example in `examples/beep-public-snapshot.json`. It accepts
schema 1, a title and up to 20 entries with plain-text `author`, `date`,
and `message` fields, bounded to 16 KiB per snapshot. The renderer escapes
all displayed text, emits only static markup and labels it not live. It has
no scripts, network fetching, login, filesystem access, or posting
permissions. Only include content authorized for public display.

For command-line/agent authoring, the site schema gains an optional
`plugins` grant array:

```json
[{
  "id": "beep-feed",
  "version": "0.1.0",
  "capability": "render-inline-public-snapshot"
}]
```

Then create a `beep-feed` block whose `text` contains the snapshot JSON.
Unknown versions, capabilities, duplicate grants and unapproved blocks are
rejected. Older sites without grants still compile. Studio revision
checks still apply, and publishing carries only the grant required by
published Beep blocks. Removing or editing a Beep block in a draft leaves
the prior published output intact. A malformed feed refuses the edit.

```sh
python3 tools/publish.py ./smear examples/beep-site.json output-beep
```

The sample uses a synthetic message, not an actual Beep account or feed.
A real Beep export format, authorized public API adapter and network
isolation policy still need independent verification before accepting live
data. No real Beep site, WordPress migration or publishing path was changed.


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


## Heritage backups

Smear integrates the actual native Blood Heritage versioned vault. The Studio
sidebar lets you choose a backup project ID, open an existing Heritage
checkpoint, check its latest version, download a new version, or restore
a selected historical revision. New archives start at version one. Only
the current authoritative, saved project snapshot is backed up: editable pages,
stable block IDs, working themes and grants, plus the separate last-published
snapshot. Smear does not add its Studio database, login tokens, recovery secrets or auth
records. A backup downloads the entire selected vault, including all other
application records or secrets already present, unencrypted. Use a separate
private vault for site backups, never share it, and protect the archive like
the project file. Drafts are private. Restore first verifies and returns a portable
project envelope; explicit local Open is the only operation that changes
the authoritative Studio project. No remote website is uploaded or deployed.

The native dispatcher also supports JSON-line actions `backup-project`,
`inspect-project-backup`, and `restore-project` using an exact project ID,
Heritage checkpoint string and optimistic expected/historical version. Version
checks apply only to the supplied local checkpoint, not independent copies
of a vault or another browser.
Logical record paths are limited to `smear/<project-id>.json`; it cannot
inspect or restore arbitrary paths from other applications. Other records
in an existing Heritage vault are preserved. The fixed adapter bounds the
canonical project to 512 KiB and checkpoint to 2 MiB; oversized archives or
projects fail instead of silently dropping data. Heritage supplies integrity
verification, deduplication and historical versions, not authentication,
encryption, remote backup or power-loss guarantees. The explicit pinned
Heritage manifest correction declares Fs for its existing unused native
checkpoint helpers; this dispatcher's entry only needs Stdio and never
receives real files or host paths. The Studio remains local-only.

`python3 tools/test_heritage.py ./smear` exercises independent native
subprocess backup/history/restore, stale rejection, corruption, and draft
boundaries. Studio HTTP tests additionally exercise explicit backup and restore
without overwriting the current project during inspection.
