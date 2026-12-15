"""Fetch selected Git LFS files of Garcia-INPE/oilspill-detection-dataset (CC BY 4.0).

Reads LFS pointers at a pinned commit, downloads the objects through the LFS batch API and
verifies SHA-256 and size. Usage: fetch_garcia.py OUT_DIR PATH_PREFIX [PATH_PREFIX ...]
"""
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

REPO = "Garcia-INPE/oilspill-detection-dataset"
COMMIT = "1b9a62c30a9da9698eb470562aa976f9bd1e8fc3"
RAW = f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/"
BATCH = f"https://github.com/{REPO}.git/info/lfs/objects/batch"


def get(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def tree():
    url = f"https://api.github.com/repos/{REPO}/git/trees/{COMMIT}?recursive=1"
    return [t["path"] for t in json.loads(get(url))["tree"] if t["type"] == "blob"]


def pointer(path):
    text = get(RAW + urllib.request.quote(path)).decode()
    fields = dict(line.split(" ", 1) for line in text.strip().splitlines())
    return fields["oid"].removeprefix("sha256:"), int(fields["size"])


def main():
    out, prefixes = Path(sys.argv[1]), sys.argv[2:]
    paths = [p for p in tree() if any(p.startswith(x) for x in prefixes)]
    manifest = {}
    for i in range(0, len(paths), 50):
        chunk = paths[i:i + 50]
        ptrs = {p: pointer(p) for p in chunk}
        todo = {p: v for p, v in ptrs.items()
                if not ((out / p).exists() and hashlib.sha256((out / p).read_bytes()).hexdigest() == v[0])}
        if todo:
            body = json.dumps({"operation": "download", "transfers": ["basic"],
                               "objects": [{"oid": o, "size": s} for o, s in todo.values()]}).encode()
            hdr = {"Accept": "application/vnd.git-lfs+json", "Content-Type": "application/vnd.git-lfs+json"}
            objs = {o["oid"]: o for o in json.loads(get(BATCH, body, hdr))["objects"]}
            for p, (oid, size) in todo.items():
                act = objs[oid]["actions"]["download"]
                blob = get(act["href"], headers=act.get("header", {}))
                if len(blob) != size or hashlib.sha256(blob).hexdigest() != oid:
                    raise SystemExit(f"checksum mismatch: {p}")
                (out / p).parent.mkdir(parents=True, exist_ok=True)
                (out / p).write_bytes(blob)
        manifest.update({p: {"sha256": v[0], "size": v[1]} for p, v in ptrs.items()})
        print(f"{min(i + 50, len(paths))}/{len(paths)}", flush=True)
    meta = {"repo": REPO, "commit": COMMIT, "licence": "CC BY 4.0", "files": manifest}
    old = json.loads((out / "manifest.json").read_text()) if (out / "manifest.json").exists() else {"files": {}}
    meta["files"] = {**old["files"], **manifest}
    (out / "manifest.json").write_text(json.dumps(meta, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
