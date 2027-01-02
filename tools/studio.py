"""Local, dependency-free Smear Studio host. The Blood executable owns compilation."""
import argparse
import copy
import uuid
import io
import json
import pathlib
import re
import secrets
import subprocess
import sqlite3
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from plugin_registry import verify_catalog
from project_store import ProjectStore, MAX_SNAPSHOT_BYTES

ROOT = pathlib.Path(__file__).resolve().parent
LIMIT = 8 * 1024 * 1024
ACTIONS = {"new", "save", "publish", "unpublish", "compile", "backup-project", "restore-project", "inspect-project-backup"}
BEEP_GRANT = {"id": "beep-feed", "version": "0.1.0", "capability": "render-inline-public-snapshot"}
ARTIFACT = re.compile(r"(?:[a-z0-9][a-z0-9-]{0,79}\.html|smear\.js)\Z")
ASSETS = {"/studio.js": ("studio.js", "text/javascript; charset=utf-8"),
          "/studio.css": ("studio.css", "text/css; charset=utf-8")}


def invoke(binary, request):
    if not isinstance(request, dict) or request.get("action") not in ACTIONS:
        raise ValueError("Unsupported action")
    payload = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(payload) > LIMIT:
        raise ValueError("Project too large")
    run = subprocess.run([str(binary)], input=payload + b"\n", capture_output=True, timeout=120)
    if run.returncode or len(run.stdout) > 32 * 1024 * 1024:
        raise ValueError("Blood rejected this project or action")
    reply = json.loads(run.stdout)
    if not isinstance(reply, dict):
        raise ValueError("Invalid compiler reply")
    return reply


def archive(reply):
    files = reply.get("artifacts")
    if not isinstance(files, list) or not 1 <= len(files) <= 102:
        raise ValueError("Invalid output")
    names = set()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as bundle:
        for f in files:
            name, content = f.get("path"), f.get("content")
            if not isinstance(name, str) or not ARTIFACT.fullmatch(name) or name in names or not isinstance(content, str):
                raise ValueError("Invalid output artifact")
            names.add(name)
            bundle.writestr(name, content)
        if "index.html" not in names:
            raise ValueError("Missing homepage")
    return stream.getvalue()


class StaleProject(ValueError):
    pass


class StudioProject:
    """One authoritative local session; snapshots are explicit portable files."""
    def __init__(self, binary):
        self.binary = binary
        self.site = None
        self.public = None
        self.revision = 0

    def snapshot(self):
        return {"site": self.site, "published": self.public, "project_revision": self.revision, "persistent": False}

    def export_snapshot(self, req):
        if req.get("action") != "compile" or type(req.get("project_revision")) is not int or req["project_revision"] != self.revision or self.public is None:
            raise StaleProject("Reload project before exporting.")
        return copy.deepcopy(self.public)

    def validate(self, site):
        invoke(self.binary, {"action": "compile", "site": site})

    @staticmethod
    def normalize(site):
        site = copy.deepcopy(site)
        for page in site["pages"]:
            for block in page["blocks"]:
                if not block.get("id"):
                    block["id"] = "b-" + str(uuid.uuid4())
        return site

    def apply(self, req):
        action = req.get("action")
        if action == "snapshot":
            return self.snapshot()
        if type(req.get("project_revision")) is not int or req["project_revision"] != self.revision:
            raise StaleProject("Project changed; reload before editing.")
        if action == "save_file":
            return self.snapshot()
        working, public = copy.deepcopy(self.site), copy.deepcopy(self.public)
        if action == "new":
            working = invoke(self.binary, {"action": "new", "title": req["title"], "description": req.get("description", "")})["site"]
            public = copy.deepcopy(working)
        elif action == "open":
            document = req["document"]
            if document.get("format") == "smear-studio-1":
                working = self.normalize(document["working"])
                public = self.normalize(document["published"])
            else:
                working = self.normalize(document)
                public = copy.deepcopy(working)
                public["pages"] = [p for p in public["pages"] if p["status"] == "published"]
            if any(p["status"] != "published" for p in public["pages"]):
                raise ValueError("Published snapshot contains drafts")
        elif not working:
            raise ValueError("No open project")
        elif action == "settings":
            for key in ("title", "description", "theme"):
                working[key] = req[key]
            if "plugins" in req:
                working["plugins"] = req["plugins"]
        elif action in ("save", "publish", "unpublish"):
            request = {"action": action, "site": working, "expected": req["expected"]}
            if action == "save":
                request["page"] = req["page"]
                if any(not b.get("id") for b in request["page"]["blocks"]):
                    raise ValueError("Blocks require stable IDs")
            else:
                request["slug"] = req["slug"]
            working = invoke(self.binary, request)["site"]
            if action in ("publish", "unpublish"):
                public["pages"] = [p for p in public["pages"] if p["slug"] != req["slug"]]
                if action == "publish":
                    public["pages"].append(copy.deepcopy(next(p for p in working["pages"] if p["slug"] == req["slug"])))
                # Keep published page order consistent with the working page list.
                order = {p["slug"]: i for i, p in enumerate(working["pages"])}
                public["pages"].sort(key=lambda p: order.get(p["slug"], 1000))
                # Publication grants follow only explicitly published plugin blocks.
                # A draft edit or disabling a plugin in the working copy does not
                # alter the last-published snapshot.
                has_beep = any(b["kind"] == "beep-feed" for p in public["pages"] for b in p["blocks"])
                public["plugins"] = [copy.deepcopy(BEEP_GRANT)] if has_beep else []
        elif action == "publish_site":
            for key in ("title", "description", "theme"):
                public[key] = working.get(key)
        else:
            raise ValueError("Unsupported project action")
        self.validate(working)
        self.validate(public)
        self.site, self.public = working, public
        self.revision += 1
        return self.snapshot()


class DurableStudioProject:
    """Load authoritative state for every operation; commit both snapshots atomically."""
    def __init__(self, binary, filename):
        self.binary = binary
        self.store = ProjectStore(filename)
        # Validate existing content on startup. A corrupt/incompatible store must
        # not silently reset to an empty website.
        with self.store.transaction(write=False) as db:
            project = self._load(db)
            if project.site is not None:
                project.validate(project.site)
                project.validate(project.public)

    def _load(self, db):
        p = StudioProject(self.binary)
        p.site, p.public, p.revision = self.store.read(db)
        return p

    def apply(self, req):
        write = req.get("action") not in {"snapshot", "save_file"}
        with self.store.transaction(write=write) as db:
            p = self._load(db)
            expected = p.revision
            reply = p.apply(req)
            if p.revision != expected:
                self.store.write(db, expected=expected, working=p.site, public=p.public, revision=p.revision)
            reply["persistent"] = True
            return reply

    def export_snapshot(self, req):
        with self.store.transaction(write=False) as db:
            return self._load(db).export_snapshot(req)


def serve(binary, port=0, project_db=None):
    binary = pathlib.Path(binary).resolve(strict=True)
    token = secrets.token_urlsafe(32)
    project = DurableStudioProject(binary, project_db) if project_db else StudioProject(binary)
    plugin_catalog, _ = verify_catalog()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def send_bytes(self, data, mime, status=200, download=None):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-src 'self' blob:; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
            if download:
                self.send_header("Content-Disposition", 'attachment; filename="website.zip"')
            self.end_headers()
            self.wfile.write(data)
        def error_json(self, error, code):
            self.send_bytes(json.dumps({"error": error}).encode(), "application/json", code)
        def local(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
        def do_GET(self):
            if not self.local():
                return self.error_json("Refused host", 403)
            if self.path == "/":
                html = (ROOT / "studio.html").read_text(encoding="utf-8").replace("__STUDIO_TOKEN__", token)
                return self.send_bytes(html.encode(), "text/html; charset=utf-8")
            if self.path == "/api/plugins":
                return self.send_bytes(json.dumps({"packages": plugin_catalog}).encode(), "application/json")
            if self.path in ASSETS:
                name, mime = ASSETS[self.path]
                return self.send_bytes((ROOT / name).read_bytes(), mime)
            return self.error_json("Not found", 404)
        def do_POST(self):
            base = f"http://127.0.0.1:{self.server.server_port}"
            supplied = self.headers.get("X-Smear-Token", "")
            if not self.local() or self.headers.get("Origin") != base or not secrets.compare_digest(supplied, token):
                return self.error_json("Refused request", 403)
            if self.path not in ("/api/core", "/api/export", "/api/project", "/api/heritage"):
                return self.error_json("Not found", 404)
            try:
                if self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json":
                    raise ValueError("JSON required")
                size = int(self.headers.get("Content-Length", "-1"))
                limit = MAX_SNAPSHOT_BYTES if self.path == "/api/project" else LIMIT
                if not 0 < size <= limit:
                    raise ValueError("Invalid request size")
                request = json.loads(self.rfile.read(size))
                if self.path == "/api/project":
                    reply = project.apply(request)
                elif self.path == "/api/heritage":
                    action = request.get("action")
                    project_id = request.get("project_id")
                    checkpoint = request.get("checkpoint")
                    if action == "backup-project":
                        snap = project.apply({"action":"save_file","project_revision":request.get("project_revision")})
                        if snap["site"] is None:
                            raise ValueError("No open project")
                        native = {"action":action,"project_id":project_id,"checkpoint":checkpoint,
                                  "expected":request.get("expected"),"project":{"format":"smear-studio-1","working":snap["site"],"published":snap["published"]}}
                    elif action == "restore-project":
                        native = {"action":action,"project_id":project_id,"checkpoint":checkpoint,"version":request.get("version")}
                    elif action == "inspect-project-backup":
                        native = {"action":action,"project_id":project_id,"checkpoint":checkpoint}
                    else:
                        raise ValueError("Unsupported Heritage action")
                    reply = invoke(binary,native)
                elif self.path == "/api/export":
                    public = project.export_snapshot(request)
                    reply = invoke(binary, {"action": "compile", "site": public})
                    return self.send_bytes(archive(reply), "application/zip", download=True)
                else:
                    if request.get("action") != "compile":
                        raise ValueError("Core preview only; use the authoritative project for edits")
                    reply = invoke(binary, request)
                return self.send_bytes(json.dumps(reply, ensure_ascii=False).encode(), "application/json")
            except StaleProject as exc:
                return self.error_json(str(exc), 409)
            except (ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError, OSError, sqlite3.Error):
                return self.error_json("Invalid project, stale revision, or compiler failure. No changes saved.", 400)
    with HTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"Smear Studio: http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", help="Path to compiled Smear executable")
    parser.add_argument("--port", type=int, default=0)
    storage = parser.add_mutually_exclusive_group()
    storage.add_argument("--project-db", type=pathlib.Path, default=None, help="Private SQLite project file (default: ~/.smear/studio.sqlite3)")
    storage.add_argument("--ephemeral", action="store_true", help="Disposable in-memory project for testing")
    args = parser.parse_args()
    state = None if args.ephemeral else args.project_db or pathlib.Path.home() / ".smear" / "studio.sqlite3"
    serve(args.binary, args.port, state)
