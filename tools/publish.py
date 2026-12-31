"""Thin local output adapter; compilation happens in the Blood executable."""
import json, pathlib, re, subprocess, sys, tempfile
def publish(binary, source, destination):
    source=pathlib.Path(source)
    destination=pathlib.Path(destination).absolute()
    if destination.exists() or destination.is_symlink(): raise ValueError("output must not exist")
    if source.stat().st_size > 8*1024*1024: raise ValueError("site too large")
    request=json.dumps({"action":"compile","site":json.loads(source.read_text())},ensure_ascii=False,separators=(",",":"))
    result=subprocess.run([str(pathlib.Path(binary).resolve())],input=request+"\n",text=True,capture_output=True,check=True,timeout=120)
    reply=json.loads(result.stdout)
    files=reply["artifacts"]
    if not isinstance(files,list) or not 1<=len(files)<=101: raise ValueError("bad artifacts")
    names=set()
    for artifact in files:
        path=artifact["path"]
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}\.html",path) or path in names or not isinstance(artifact["content"],str): raise ValueError("bad artifact")
        names.add(path)
    if "index.html" not in names: raise ValueError("missing index")
    # Exclusive destination creation prevents overwriting prior output;
    # if a write fails, leave an incomplete directory for the operator.
    destination.mkdir()
    for artifact in files:
        with (destination/artifact["path"]).open("x",encoding="utf-8") as f:
            f.write(artifact["content"])
if __name__=="__main__":
    if len(sys.argv)!=4: raise SystemExit("usage: publish.py SMEAR SITE.json NEW_DIRECTORY")
    publish(*sys.argv[1:])
