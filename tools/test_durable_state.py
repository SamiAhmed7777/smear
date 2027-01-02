"""Durability controls using a mocked compiler; native HTTP restart is tested separately."""
import copy
import pathlib
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from studio import DurableStudioProject, StaleProject


def fixture(_, r):
    action = r["action"]
    if action == "new":
        return {"site": {"schema": 1, "title": r["title"], "description": "", "pages": []}}
    if action == "compile":
        if r["site"].get("theme") == "bad":
            raise ValueError("synthetic compiler failure")
        return {"artifacts": []}
    s = copy.deepcopy(r["site"])
    if action == "save":
        page = copy.deepcopy(r["page"])
        page.update(revision=r["expected"] + 1, status="draft")
        s["pages"] = [p for p in s["pages"] if p["slug"] != page["slug"]] + [page]
    else:
        page = next(p for p in s["pages"] if p["slug"] == r["slug"])
        page.update(revision=r["expected"]+1, status="published" if action == "publish" else "draft")
    return {"site": s}


class DurableTest(unittest.TestCase):
    @patch("studio.invoke", side_effect=fixture)
    def test_restart_race_rejection_and_rollback(self, _):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp)/"project.sqlite"
            a = DurableStudioProject("mock", path)
            a.apply({"action":"new", "title":"Site", "project_revision":0})
            page = {"slug":"welcome", "title":"Welcome", "revision":1,
                    "blocks":[{"id":"b-one", "kind":"heading", "text":"Public"}]}
            a.apply({"action":"save", "page":page, "expected":0, "project_revision":1})
            a.apply({"action":"publish", "slug":"welcome", "expected":1, "project_revision":2})
            page["blocks"][0]["text"] = "Private"
            original = a.apply({"action":"save", "page":page, "expected":2, "project_revision":3})
            b = DurableStudioProject("mock",path)
            self.assertEqual(b.apply({"action":"snapshot"}),original)
            self.assertEqual(b.export_snapshot({"action":"compile","project_revision":4})["pages"][0]["blocks"][0]["text"],"Public")
            def edit(project,title):
                try:
                    project.apply({"action":"settings","title":title,"description":"","theme":"paper","project_revision":4})
                    return True
                except StaleProject:
                    return False
            with ThreadPoolExecutor(max_workers=2) as pool:
                results=list(pool.map(lambda args:edit(*args),[(a,"Human"),(b,"Agent")]))
            self.assertEqual(sorted(results),[False,True])
            after=b.apply({"action":"snapshot"})
            self.assertEqual(after["project_revision"],5)
            with self.assertRaises(ValueError):
                a.apply({"action":"settings","title":"Broken","description":"","theme":"bad","project_revision":5})
            self.assertEqual(a.apply({"action":"snapshot"}),after)
            self.assertEqual(DurableStudioProject("mock",path).apply({"action":"snapshot"}),after)
    def test_refuse_unrelated_or_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)/"unrelated.db"
            p.touch(mode=0o600)
            with sqlite3.connect(p) as db:
                db.execute("CREATE TABLE unrelated(value TEXT)")
                db.execute("INSERT INTO unrelated VALUES('preserved')")
            before=p.read_bytes()
            with self.assertRaises(ValueError): DurableStudioProject("mock",p)
            self.assertEqual(p.read_bytes(),before)
            symlink=pathlib.Path(tmp)/"alias.db"
            symlink.symlink_to(p)
            with self.assertRaises(ValueError): DurableStudioProject("mock",symlink)


if __name__=="__main__":
    unittest.main()
