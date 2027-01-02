"""Run the real native compiler behind the local Studio and test the authoring protocol."""
import argparse
import io
import json
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
import zipfile

class StudioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.private_dir = tempfile.TemporaryDirectory()
        cls.db = str(pathlib.Path(cls.private_dir.name)/"studio.sqlite3")
        cls.start_studio()

    @classmethod
    def start_studio(cls):
        cls.proc = subprocess.Popen([sys.executable, str(pathlib.Path(__file__).with_name("studio.py")), cls.binary, "--project-db", cls.db],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        line = cls.proc.stdout.readline().strip()
        if not line.startswith("Smear Studio: "):
            cls.proc.terminate()
            raise RuntimeError("Studio did not start")
        cls.base = line.removeprefix("Smear Studio: ").rstrip("/")
        with urllib.request.urlopen(cls.base + "/", timeout=5) as r:
            html = r.read().decode()
        cls.token = re.search(r'name="smear-token" content="([^"]+)"', html)[1]
        assert "Page builder" in html
    @classmethod
    def stop_studio(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=5)
        cls.proc.stdout.close()
        cls.proc.stderr.close()

    @classmethod
    def tearDownClass(cls):
        cls.stop_studio()
        cls.private_dir.cleanup()

    def call(self, body, path="/api/project", token=None, origin=None):
        req = urllib.request.Request(self.base+path, data=json.dumps(body).encode(), headers={
            "Content-Type":"application/json", "X-Smear-Token": self.token if token is None else token,
            "Origin":self.base if origin is None else origin
        })
        with urllib.request.urlopen(req,timeout=60) as r:
            raw=r.read()
            return raw if path=="/api/export" else json.loads(raw)
    def test_authoring_and_export(self):
        snap=self.call({"action":"snapshot"})
        self.assertEqual(snap["project_revision"],0)
        snap=self.call({"action":"new","title":"Studio Test","description":"Example","project_revision":0})
        rev=snap["project_revision"]
        page={"slug":"welcome","title":"Welcome","status":"draft","revision":1,
              "blocks":[{"id":"b-first","kind":"heading","text":"A heading"},{"id":"b-second","kind":"paragraph","text":"Literal <script>alert(1)</script>"}]}
        snap=self.call({"action":"save","page":page,"expected":0,"project_revision":rev})
        rev=snap["project_revision"]
        self.assertEqual(snap["site"]["pages"][0]["status"],"draft")
        def exported(revision):
            return self.call({"action":"compile","project_revision":revision},"/api/export")
        with zipfile.ZipFile(io.BytesIO(exported(rev))) as z:
            self.assertEqual(z.namelist(),["index.html"])
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call({"action":"publish","slug":"welcome","expected":0,"project_revision":rev})
        self.assertEqual(e.exception.code,400)
        snap=self.call({"action":"publish","slug":"welcome","expected":1,"project_revision":rev})
        rev=snap["project_revision"]
        original=exported(rev)
        # Simulate human reorder while an agent still has the old revision.
        page=snap["site"]["pages"][0]
        page["blocks"].reverse()
        snap=self.call({"action":"save","page":page,"expected":2,"project_revision":rev})
        self.assertEqual(snap["site"]["pages"][0]["blocks"][0]["id"],"b-second")
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call({"action":"settings","title":"Studio Test","description":"Example","theme":"midnight","project_revision":rev})
        self.assertEqual(e.exception.code,409)
        rev=snap["project_revision"]
        with zipfile.ZipFile(io.BytesIO(original)) as before, zipfile.ZipFile(io.BytesIO(exported(rev))) as after:
            self.assertEqual(before.read("welcome.html"),after.read("welcome.html"))
        snap=self.call({"action":"settings","title":"Studio Test","description":"Example","theme":"midnight","project_revision":rev})
        rev=snap["project_revision"]
        before_restart=snap
        old_token=self.token
        type(self).stop_studio()
        type(self).start_studio()
        self.assertNotEqual(old_token,self.token)
        snap=self.call({"action":"snapshot"})
        self.assertEqual(snap,before_restart)
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call({"action":"settings","title":"Stale agent","description":"","theme":"paper","project_revision":rev-1})
        self.assertEqual(e.exception.code,409)
        with zipfile.ZipFile(io.BytesIO(original)) as before, zipfile.ZipFile(io.BytesIO(exported(rev))) as after:
            self.assertEqual(before.read("welcome.html"),after.read("welcome.html"))
        bundle={"format":"smear-studio-1","working":snap["site"],"published":snap["published"]}
        snap=self.call({"action":"open","document":bundle,"project_revision":rev})
        rev=snap["project_revision"]
        self.assertEqual(snap["site"]["theme"],"midnight")
        self.assertEqual(snap["site"]["pages"][0]["blocks"][0]["id"],"b-second")
        with zipfile.ZipFile(io.BytesIO(exported(rev))) as z:
            self.assertNotIn(b"#101827",z.read("welcome.html"))
        snap=self.call({"action":"publish","slug":"welcome","expected":3,"project_revision":rev})
        snap=self.call({"action":"publish_site","project_revision":snap["project_revision"]})
        rev=snap["project_revision"]
        with zipfile.ZipFile(io.BytesIO(exported(rev))) as z:
            self.assertEqual(set(z.namelist()),{"index.html","welcome.html"})
            html=z.read("welcome.html").decode()
            self.assertIn("#101827",html)
            self.assertIn("&lt;script&gt;",html)
            self.assertNotIn("<script>alert(1)</script>",html)
            self.assertLess(html.index("Literal"),html.index("A heading"))
        # Explicitly unpublish a prior public copy while newer private edits exist.
        draft=snap["site"]["pages"][0]
        draft["blocks"][0]["text"]="Private newer edit"
        snap=self.call({"action":"save","page":draft,"expected":4,"project_revision":rev})
        rev=snap["project_revision"]
        self.assertEqual(snap["site"]["pages"][0]["status"],"draft")
        self.assertEqual(snap["published"]["pages"][0]["status"],"published")
        snap=self.call({"action":"unpublish","slug":"welcome","expected":5,"project_revision":rev})
        rev=snap["project_revision"]
        self.assertEqual(snap["site"]["pages"][0]["blocks"][0]["text"],"Private newer edit")
        self.assertEqual(snap["site"]["pages"][0]["status"],"draft")
        with zipfile.ZipFile(io.BytesIO(exported(rev))) as z:
            self.assertEqual(z.namelist(),["index.html"])
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call({"action":"settings","title":"Studio Test","description":"Example","theme":"evil; background:url(https://example.invalid)","project_revision":rev})
        self.assertEqual(e.exception.code,400)
    def test_beep_plugin(self):
        with urllib.request.urlopen(self.base+"/api/plugins",timeout=5) as r:
            catalog=json.loads(r.read())
        self.assertEqual(catalog["packages"][0]["capabilities"],["render-inline-public-snapshot"])
        initial=self.call({"action":"snapshot"})
        snap=self.call({"action":"new","title":"Plugin test","project_revision":initial["project_revision"]})
        rev=snap["project_revision"]
        page={"slug":"feed","title":"Feed","status":"draft","revision":1,"blocks":[
            {"id":"b-beep","kind":"beep-feed","text":json.dumps({"schema":1,"title":"Feed","entries":[
                {"author":"Synthetic author","date":"2027-01-01","message":"<em>literal</em>"}]})}]}
        with self.assertRaises(urllib.error.HTTPError) as err:
            self.call({"action":"save","page":page,"expected":0,"project_revision":rev})
        self.assertEqual(err.exception.code,400)
        grant={"id":"beep-feed","version":"0.1.0","capability":"render-inline-public-snapshot"}
        snap=self.call({"action":"settings","title":"Plugin test","description":"","theme":"paper","plugins":[grant],"project_revision":rev})
        rev=snap["project_revision"]
        snap=self.call({"action":"save","page":page,"expected":0,"project_revision":rev})
        rev=snap["project_revision"]
        def exported(revision):
            return self.call({"action":"compile","project_revision":revision},"/api/export")
        with zipfile.ZipFile(io.BytesIO(exported(rev))) as z:
            self.assertEqual(z.namelist(),["index.html"])
        snap=self.call({"action":"publish","slug":"feed","expected":1,"project_revision":rev})
        rev=snap["project_revision"]
        original=exported(rev)
        with zipfile.ZipFile(io.BytesIO(original)) as z:
            html=z.read("feed.html").decode()
            self.assertIn("&lt;em&gt;literal&lt;/em&gt;",html)
            self.assertIn("Beep public feed snapshot; not live.",html)
            self.assertNotIn("<script",html)
        # Removing the plugin from the draft must not alter published content.
        page=snap["site"]["pages"][0]
        page["blocks"]=[{"id":"b-text","kind":"paragraph","text":"Replacement"}]
        snap=self.call({"action":"save","page":page,"expected":2,"project_revision":rev})
        snap=self.call({"action":"settings","title":"Plugin test","description":"","theme":"paper","plugins":[],"project_revision":snap["project_revision"]})
        rev=snap["project_revision"]
        prior=snap
        type(self).stop_studio()
        type(self).start_studio()
        self.assertEqual(self.call({"action":"snapshot"}),prior)
        with zipfile.ZipFile(io.BytesIO(original)) as before, zipfile.ZipFile(io.BytesIO(exported(rev))) as after:
            self.assertEqual(before.read("feed.html"),after.read("feed.html"))
        snap=self.call({"action":"publish","slug":"feed","expected":3,"project_revision":rev})
        with zipfile.ZipFile(io.BytesIO(exported(snap["project_revision"]))) as z:
            self.assertIn(b"Replacement",z.read("feed.html"))
            self.assertNotIn(b"literal",z.read("feed.html"))
        self.assertEqual(snap["published"].get("plugins"),[])

    def test_heritage_backup(self):
        # Fixture includes a previous published Beep page and a separate draft.
        fixture=json.loads((pathlib.Path(__file__).resolve().parents[1]/"examples/heritage-project.json").read_text())
        rev=self.call({"action":"snapshot"})["project_revision"]
        snap=self.call({"action":"open","document":fixture,"project_revision":rev})
        rev=snap["project_revision"]
        old_public=snap["published"]
        first=self.call({"action":"backup-project","project_id":"demo","expected":0,"project_revision":rev},"/api/heritage")
        self.assertEqual(first["record"]["version"],1)
        self.assertEqual(self.call({"action":"snapshot"})["project_revision"],rev)
        inspect=self.call({"action":"inspect-project-backup","project_id":"demo","checkpoint":first["checkpoint"]},"/api/heritage")
        self.assertEqual(inspect["record"],first["record"])
        snap=self.call({"action":"settings","title":"Updated private title","description":"","theme":"garden","project_revision":rev})
        rev=snap["project_revision"]
        self.assertEqual(snap["published"],old_public)
        second=self.call({"action":"backup-project","project_id":"demo","checkpoint":first["checkpoint"],"expected":1,"project_revision":rev},"/api/heritage")
        self.assertEqual(second["record"]["version"],2)
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call({"action":"backup-project","project_id":"demo","checkpoint":second["checkpoint"],"expected":1,"project_revision":rev},"/api/heritage")
        self.assertEqual(e.exception.code,400)
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call({"action":"backup-project","project_id":"demo","expected":0,"project_revision":rev-1},"/api/heritage")
        self.assertEqual(e.exception.code,409)
        restored=self.call({"action":"restore-project","project_id":"demo","checkpoint":second["checkpoint"],"version":1},"/api/heritage")
        self.assertEqual(restored["project"],fixture)
        self.assertEqual(self.call({"action":"snapshot"})["site"]["title"],"Updated private title")
        # Explicit open is the only operation changing authoritative local state.
        snap=self.call({"action":"open","document":restored["project"],"project_revision":rev})
        self.assertEqual(snap["site"],fixture["working"])
        self.assertEqual(snap["published"],fixture["published"])
        with zipfile.ZipFile(io.BytesIO(self.call({"action":"compile","project_revision":snap["project_revision"]},"/api/export"))) as z:
            self.assertEqual(set(z.namelist()),{"index.html","feed.html"})
            self.assertIn(b"not live",z.read("feed.html"))

    def test_restrictions(self):
        for options in ({"token":"wrong"},{"origin":"https://example.invalid"}):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.call({"action":"new","title":"No"},**options)
            self.assertEqual(e.exception.code,403)
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call({"action":"arbitrary","project_revision":self.call({"action":"snapshot"})["project_revision"]})
        self.assertEqual(e.exception.code,400)
        for path in ("/studio.js","/studio.css"):
            with urllib.request.urlopen(self.base+path,timeout=5) as r:
                self.assertEqual(r.status,200)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    args=parser.parse_args()
    StudioTest.binary=args.binary
    unittest.main(argv=[sys.argv[0]])
