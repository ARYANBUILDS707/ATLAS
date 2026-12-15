"""Verify an ATLAS evidence package. Standard library only, so it runs without installing ATLAS:

    python3 verify.py evidence_package.zip [--manifest-sha256 HEX]

It detects missing, added or altered files and inconsistent run identifiers. A package whose
manifest was rewritten together with its files passes unless the expected manifest hash, recorded by
the ATLAS server at publication, is given. Integrity says nothing about scientific correctness.
"""

import hashlib
import io
import json
import re
import sys
import zipfile

MANIFEST = "manifest.json"
MAX_FILES = 100
MAX_TOTAL_BYTES = 500 * 1024 * 1024
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def verify_package(content: bytes, manifest_sha256: str | None = None) -> list[str]:
    """Problems found; an empty list means the package is consistent."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
        entries = archive.infolist()
    except (zipfile.BadZipFile, OSError):
        return ["not a readable zip archive"]
    names = [entry.filename for entry in entries]
    if len(entries) > MAX_FILES or sum(e.file_size for e in entries) > MAX_TOTAL_BYTES:
        return ["the archive exceeds the size limits"]
    if unsafe := [n for n in names if not _NAME.fullmatch(n)]:
        return [f"unsafe file name: {n!r}" for n in unsafe]
    if len(set(names)) != len(names):
        return ["duplicate file names"]
    if MANIFEST not in names:
        return ["manifest.json is missing"]

    def read(name: str) -> bytes | None:
        try:
            return archive.read(name)
        except Exception:  # a damaged member can fail in several ways
            return None

    raw = read(MANIFEST)
    try:
        manifest = json.loads(raw)
        listed = {f["name"]: (f["sha256"], f["bytes"]) for f in manifest["files"]}
        run_id, case_id = manifest["run_id"], manifest["case_id"]
    except (TypeError, ValueError, KeyError):
        return ["manifest.json is not a valid package manifest"]
    problems = []
    if manifest_sha256 and hashlib.sha256(raw).hexdigest() != manifest_sha256:
        problems.append("manifest.json does not match the hash recorded at publication")
    if len(listed) != len(manifest["files"]) or MANIFEST in listed:
        problems.append("the manifest lists a name twice or lists itself")
    problems += [f"missing file: {n}" for n in sorted(set(listed) - set(names))]
    problems += [f"file not listed in the manifest: {n}"
                 for n in sorted(set(names) - set(listed) - {MANIFEST})]
    for name in sorted(set(listed) & set(names)):
        data = read(name)
        if data is None or (hashlib.sha256(data).hexdigest(), len(data)) != listed[name]:
            problems.append(f"altered file: {name}")
    for name in ("summary.json", "candidates.json"):
        if name in names:
            try:
                document = json.loads(read(name))
                if (document["run_id"], document["case_id"]) != (run_id, case_id):
                    problems.append(f"{name} belongs to a different run or case")
            except (TypeError, ValueError, KeyError):
                problems.append(f"{name} does not identify its run")
        else:
            problems.append(f"missing file: {name}")
    return problems


def main(argv: list[str]) -> int:
    expected = None
    if "--manifest-sha256" in argv:
        index = argv.index("--manifest-sha256")
        expected, argv = argv[index + 1], argv[:index] + argv[index + 2:]
    if len(argv) != 1:
        print(__doc__)
        return 2
    with open(argv[0], "rb") as stream:
        problems = verify_package(stream.read(), expected)
    for problem in problems:
        print("FAIL:", problem)
    print("FAILED" if problems else "VERIFIED"
          + ("" if expected else " (no expected manifest hash given)"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
