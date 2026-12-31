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

Content is plain-text paragraph and heading blocks. Rendering escapes title,
description and content, restricts slugs, excludes draft pages and includes
semantic landmarks and visible keyboard focus. The theme is built-in; no
arbitrary markup, media uploads or plug-ins yet. Rebuild into a new directory so
unpublished content cannot survive as stale output. Deploy only public artifacts,
never authoring JSON containing drafts.

Next: native executable acceptance, persistent revision store (using Blood
bsqlite), authoring UI, safe media pipeline, theme API and export/import.
Existing Bloodpress is an independent WordPress compatibility project;
Smear is not a fork or duplicate of that project.
