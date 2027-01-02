import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
import zipfile

from plugin_registry import ROOT, archive_registry, verify_catalog


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "plugins"
        shutil.copytree(ROOT / "plugins", self.root)
        self.catalog = self.root / "catalog.json"
        self.package = self.root / "packages/beep-feed-0.1.0.json"

    def mutate(self, update, catalog_update=None):
        package = json.loads(self.package.read_text())
        update(package)
        self.package.write_text(json.dumps(package))
        catalog = json.loads(self.catalog.read_text())
        catalog["packages"][0]["sha256"] = hashlib.sha256(self.package.read_bytes()).hexdigest()
        if catalog_update:
            catalog_update(catalog)
        self.catalog.write_text(json.dumps(catalog))

    def test_valid_and_deterministic_archive(self):
        entries, verified = verify_catalog(self.root)
        self.assertEqual(entries[0]["id"], "beep-feed")
        a = self.root.parent / "a.zip"
        b = self.root.parent / "b.zip"
        archive_registry(a, self.root)
        archive_registry(b, self.root)
        self.assertEqual(a.read_bytes(), b.read_bytes())
        with zipfile.ZipFile(a) as zipped:
            self.assertEqual(set(zipped.namelist()), {"LICENSE", *verified})
            for name, data in verified.items():
                self.assertEqual(zipped.read(name), data)
        with self.assertRaises(FileExistsError):
            archive_registry(a, self.root)

    def test_digest_mismatch(self):
        self.package.write_bytes(self.package.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            verify_catalog(self.root)

    def test_escalated_capabilities_rejected_even_with_recomputed_hash(self):
        self.mutate(lambda p: p.update(capabilities=["network"]),
                    lambda c: c["packages"][0].update(capabilities=["network"]))
        with self.assertRaises(ValueError):
            verify_catalog(self.root)

    def test_unknown_renderer_rejected_even_with_recomputed_hash(self):
        self.mutate(lambda p: p.update(renderer="external:program"))
        with self.assertRaises(ValueError):
            verify_catalog(self.root)

    def test_path_escape_rejected(self):
        data = json.loads(self.catalog.read_text())
        data["packages"][0]["archive_path"] = "../other.json"
        self.catalog.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            verify_catalog(self.root)

    def test_duplicate_json_key_rejected(self):
        self.catalog.write_text('{"schema":1,"schema":1,"packages":[]}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            verify_catalog(self.root)

    def test_symlink_package_rejected(self):
        other = self.root.parent / "other.json"
        self.package.rename(other)
        self.package.symlink_to(other)
        with self.assertRaises(ValueError):
            verify_catalog(self.root)


if __name__ == "__main__":
    unittest.main()
