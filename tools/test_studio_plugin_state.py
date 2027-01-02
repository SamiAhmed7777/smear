"""Unit test only: a fake compiler isolates authoritative Studio state changes.

Native compiler/HTTP integration is covered by test_studio.py when a compiled
binary is available. The fake does not establish native acceptance.
"""
import copy
import json
import unittest
from unittest.mock import patch

from studio import BEEP_GRANT, StudioProject, StaleProject


def fake_invoke(_binary, req):
    action = req["action"]
    if action == "new":
        return {"site": {"schema": 1, "title": req["title"], "description": req.get("description", ""), "pages": [], "plugins": None}}
    site = copy.deepcopy(req["site"])
    if action == "compile":
        # Fake compiler policy ONLY for exercising the host's rollback path.
        if any(b["kind"] == "beep-feed" for p in site["pages"] for b in p["blocks"]) and site.get("plugins") != [BEEP_GRANT]:
            raise ValueError("Fake compile failure")
        return {"artifacts": [{"path": "index.html", "content": "Fake"}]}
    page = next((p for p in site["pages"] if p["slug"] == req.get("slug", req.get("page", {}).get("slug"))), None)
    if action == "save":
        saved = copy.deepcopy(req["page"])
        saved["revision"] = req["expected"] + 1
        saved["status"] = "draft"
        if page:
            site["pages"][site["pages"].index(page)] = saved
        else:
            site["pages"].append(saved)
    elif page:
        page["status"] = "published" if action == "publish" else "draft"
        page["revision"] = req["expected"] + 1
    else:
        raise ValueError("Fake operation failure")
    return {"site": site}


class StateTest(unittest.TestCase):
    @patch("studio.invoke", side_effect=fake_invoke)
    def test_plugin_public_grant_follows_explicit_publication(self, _invoke):
        p = StudioProject("fake")
        def act(action, **kw):
            return p.apply({"action":action, "project_revision":p.revision, **kw})
        act("new", title="Public snapshot test")
        act("settings", title="Public snapshot test", description="", theme="paper", plugins=[BEEP_GRANT])
        page = {"slug":"feed", "title":"Feed", "status":"draft", "revision":1,
                "blocks":[{"id":"b-beep","kind":"beep-feed","text":json.dumps({"schema":1,"title":"Feed","entries":[]})}]}
        act("save", page=page, expected=0)
        self.assertEqual(p.public["pages"], [])
        act("publish", slug="feed", expected=1)
        self.assertEqual(p.public["plugins"], [BEEP_GRANT])
        published_before = copy.deepcopy(p.public)
        with self.assertRaises(ValueError):
            act("settings", title="Public snapshot test", description="", theme="paper", plugins=[])
        self.assertEqual(p.public, published_before)
        self.assertEqual(p.site["plugins"], [BEEP_GRANT])
        self.assertEqual(p.revision, 4)
        page["blocks"] = [{"id":"b-text","kind":"paragraph","text":"Replacement"}]
        act("save", page=page, expected=2)
        act("settings", title="Public snapshot test", description="", theme="paper", plugins=[])
        self.assertEqual(p.public, published_before)
        with self.assertRaises(StaleProject):
            p.apply({"action":"publish","project_revision":p.revision-1,"slug":"feed","expected":3})
        self.assertEqual(p.public, published_before)
        act("publish", slug="feed", expected=3)
        self.assertEqual(p.public["plugins"], [])
        self.assertEqual(p.public["pages"][0]["blocks"][0]["text"], "Replacement")


if __name__ == "__main__":
    unittest.main()
