"""Verify and export Smear's bundled, declarative plugin catalog.

No downloads, discovery, third-party execution or extraction. A package digest
covers its declarative bytes only, not an independent executable or signature.
"""
from __future__ import annotations
import argparse
import hashlib
import hmac
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parent.parent
MAX_JSON = 64 * 1024
SUPPORTED = {
    ("beep-feed", "0.1.0"): {
        "source": "https://github.com/SamiAhmed7777/smear",
        "license": "MIT",
        "renderer": "builtin:beep-feed@1",
        "block_kind": "beep-feed",
        "capabilities": ["render-inline-public-snapshot"],
    }
}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def bounded_bytes(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular package file")
    with path.open("rb") as stream:
        data = stream.read(MAX_JSON + 1)
    if len(data) > MAX_JSON:
        raise ValueError("Registry data exceeds size bound")
    return data


def parse_json(raw: bytes):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)


def verify_catalog(root: Path = ROOT / "plugins"):
    root = Path(root)
    if root.is_symlink() or (root / "packages").is_symlink():
        raise ValueError("Symlink package directory not allowed")
    raw_catalog = bounded_bytes(root / "catalog.json")
    catalog = parse_json(raw_catalog)
    if (not isinstance(catalog, dict) or set(catalog) != {"schema", "packages"}
            or type(catalog["schema"]) is not int or catalog["schema"] != 1
            or not isinstance(catalog["packages"], list)
            or len(catalog["packages"]) != len(SUPPORTED)):
        raise ValueError("Unexpected registry schema or package count")
    files = {"catalog.json": raw_catalog}
    entries = []
    seen = set()
    for entry in catalog["packages"]:
        if not isinstance(entry, dict) or set(entry) != {
            "id", "version", "license", "source", "capabilities", "archive_path", "sha256"
        }:
            raise ValueError("Invalid catalog entry")
        if not isinstance(entry["id"], str) or not isinstance(entry["version"], str):
            raise ValueError("Invalid package identity")
        key = (entry["id"], entry["version"])
        if key in seen or key not in SUPPORTED:
            raise ValueError("Unsupported or duplicate package")
        seen.add(key)
        policy = SUPPORTED[key]
        for name in ("license", "source", "capabilities"):
            if entry[name] != policy[name]:
                raise ValueError("Package policy mismatch")
        expected_path = f"packages/{key[0]}-{key[1]}.json"
        digest = entry["sha256"]
        if entry["archive_path"] != expected_path or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Invalid package archive path or digest")
        raw_package = bounded_bytes(root / expected_path)
        if not hmac.compare_digest(hashlib.sha256(raw_package).hexdigest(), digest):
            raise ValueError("Package digest mismatch")
        package = parse_json(raw_package)
        if not isinstance(package, dict) or set(package) != {
            "schema", "id", "name", "version", "license", "source", "renderer",
            "block_kind", "capabilities", "description", "snapshot_schema"
        }:
            raise ValueError("Unexpected package schema")
        if type(package["schema"]) is not int or package["schema"] != 1 or type(package["snapshot_schema"]) is not int or package["snapshot_schema"] != 1:
            raise ValueError("Unsupported package schema version")
        if package["id"] != key[0] or package["version"] != key[1]:
            raise ValueError("Package identity mismatch")
        for name, value in policy.items():
            if package[name] != value:
                raise ValueError("Unsupported package renderer or capabilities")
        for name, limit in (("name", 160), ("description", 512)):
            if not isinstance(package[name], str) or not package[name].strip() or len(package[name]) > limit:
                raise ValueError("Invalid package description")
        entries.append({**entry, "name": package["name"], "description": package["description"], "block_kind": package["block_kind"]})
        files[expected_path] = raw_package
    return entries, files


def archive_registry(destination: Path, root: Path = ROOT / "plugins"):
    _, files = verify_catalog(root)
    files["LICENSE"] = bounded_bytes(ROOT / "LICENSE")
    with zipfile.ZipFile(destination, mode="x", compression=zipfile.ZIP_DEFLATED) as zipped:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zipped.writestr(info, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "verify", "archive"))
    parser.add_argument("destination", nargs="?", type=Path)
    args = parser.parse_args()
    if (args.action == "archive") != (args.destination is not None):
        parser.error("archive requires a new destination ZIP path")
    if args.action == "archive":
        archive_registry(args.destination)
    else:
        entries, _ = verify_catalog()
        if args.action == "list":
            print(json.dumps(entries, indent=2))
        else:
            print(f"Verified {len(entries)} bundled plugin package(s).")


if __name__ == "__main__":
    main()
