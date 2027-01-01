"""Thin local output adapter; HTML compilation happens in Blood."""
import argparse
import json
import pathlib
import re
import subprocess

def publish(binary, source, destination, portal=False):
    source = pathlib.Path(source)
    destination = pathlib.Path(destination).absolute()
    if destination.exists() or destination.is_symlink():
        raise ValueError("output must not exist")
    if source.stat().st_size > 8 * 1024 * 1024:
        raise ValueError("site too large")
    data = json.loads(source.read_text(encoding="utf-8"))
    request = {"action": "compile-portal", "portal": data} if portal else {"action": "compile", "site": data}
    request = json.dumps(request, ensure_ascii=False, separators=(",", ":"))
    result = subprocess.run([str(pathlib.Path(binary).resolve())], input=request+"\n",
                            text=True, encoding="utf-8", capture_output=True, check=True, timeout=120)
    files = json.loads(result.stdout)["artifacts"]
    if not isinstance(files, list) or not 1 <= len(files) <= (104 if portal else 102):
        raise ValueError("bad artifacts")
    names = set()
    required = {"index.html", "theme.css", "portal.js", "blog/index.html"} if portal else {"index.html"}
    for artifact in files:
        path = artifact["path"]
        if not isinstance(path, str):
            raise ValueError("bad artifact path")
        valid = (path in required or re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}/index\.html", path)) if portal else (re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}\.html", path) or path == "smear.js")
        if not valid or path in names or not isinstance(artifact["content"], str):
            raise ValueError("bad artifact")
        names.add(path)
    if not required.issubset(names):
        raise ValueError("missing required artifacts")
    destination.mkdir()
    for artifact in files:
        path = destination / artifact["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as f:
            f.write(artifact["content"])

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("source")
    parser.add_argument("destination")
    parser.add_argument("--portal", action="store_true")
    args = parser.parse_args()
    publish(args.binary, args.source, args.destination, args.portal)
