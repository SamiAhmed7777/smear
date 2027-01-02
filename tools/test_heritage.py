#!/usr/bin/env python3
"""Independent native subprocesses exercise the actual JSON-line dispatcher."""
import copy
import json
import pathlib
import subprocess
import sys
import unittest

BINARY = pathlib.Path(sys.argv.pop(1)).resolve(strict=True)
PROJECT = json.loads((pathlib.Path(__file__).resolve().parents[1] / "examples/heritage-project.json").read_text())


def run(request, valid=True):
    result = subprocess.run(
        [str(BINARY)], input=json.dumps(request) + "\n", text=True,
        capture_output=True, timeout=60, check=False,
    )
    if not valid:
        if result.returncode == 0:
            raise AssertionError("invalid backup unexpectedly succeeded")
        return None
    if result.returncode:
        raise AssertionError(result.stderr[:500])
    return json.loads(result.stdout)


class HeritageIntegration(unittest.TestCase):
    def test_public_and_draft_history(self):
        first = run(dict(action="backup-project", project_id="demo", project=PROJECT, expected=0))
        self.assertEqual(first["record"]["version"], 1)
        self.assertEqual(first["record"]["path"], "smear/demo.json")
        revised = copy.deepcopy(PROJECT)
        revised["working"]["title"] = "Edited title"
        second = run(dict(action="backup-project", project_id="demo", project=revised,
                          expected=1, checkpoint=first["checkpoint"]))
        checkpoint = second["checkpoint"]
        self.assertEqual(second["record"]["version"], 2)
        for version, project in enumerate((PROJECT, revised), 1):
            restored = run(dict(action="restore-project", project_id="demo", checkpoint=checkpoint, version=version))
            self.assertEqual(restored["project"], project)
            compiled = run(dict(action="compile", site=restored["project"]["published"]))
            self.assertIn("not live", next(a["content"] for a in compiled["artifacts"] if a["path"] == "feed.html"))
        self.assertEqual(run(dict(action="inspect-project-backup", project_id="demo",
                                  checkpoint=checkpoint))["record"], second["record"])
        self.assertIsNone(run(dict(action="inspect-project-backup", project_id="absent",
                                   checkpoint=checkpoint))["record"])
        run(dict(action="backup-project", project_id="demo", project=PROJECT,
                 expected=1, checkpoint=checkpoint), valid=False)
        run(dict(action="restore-project", project_id="demo", checkpoint=checkpoint + "x", version=2), valid=False)
        invalid = copy.deepcopy(PROJECT)
        invalid["published"]["pages"][0]["status"] = "draft"
        run(dict(action="backup-project", project_id="demo", project=invalid, expected=0), valid=False)


if __name__ == "__main__":
    unittest.main()
