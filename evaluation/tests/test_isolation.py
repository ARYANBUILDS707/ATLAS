"""Integrity, leakage, split separation and independence."""

import ast
import json
import re
import shutil
from pathlib import Path

from conftest import LAYOUT

import atlas_evaluation
from atlas_evaluation.generate import REPO, SPLITS
from atlas_evaluation.manifest import check_directory
from atlas_evaluation.verify import verify

FILES = {"case.json", "slick.geojson", "forcing.nc", "ais.csv", "manifest.json"}
FORBIDDEN = re.compile(
    rb"truth|seed|family|release|expected|windage|bias|seep|lookalike|look-alike|companion|"
    rb"wrong_time|near_miss|silent|held|\bF0[1-7][abc]?\b", re.IGNORECASE)


def test_leak_pattern_finds_family_codes_but_not_hex_digits():
    assert FORBIDDEN.search(b'"note": "F07"') and FORBIDDEN.search(b"case F05a here")
    assert not FORBIDDEN.search(b'"sha256": "9af07c1bf01d"')


def test_committed_fixtures_are_intact():
    assert verify(LAYOUT) == []


def test_tampering_is_detected(tmp_path):
    original = next(iter(sorted((LAYOUT.fixtures / "dev").iterdir())))
    for name, damage in (
        ("edit", lambda p: (p / "ais.csv").write_bytes((p / "ais.csv").read_bytes() + b" ")),
        ("remove", lambda p: (p / "forcing.nc").unlink()),
        ("add", lambda p: (p / "extra.txt").write_text("x")),
    ):
        folder = tmp_path / name
        shutil.copytree(original, folder)
        assert check_directory(folder) == []
        damage(folder)
        assert check_directory(folder), name


def test_investigation_inputs_carry_no_truth(fixtures):
    for f in fixtures:
        assert {p.name for p in f.folder.iterdir()} == FILES
        assert re.fullmatch(r"[0-9a-f]{12}", f.folder.name)
        source = f.truth["source"]["vessel_id"]
        for name in FILES:
            data = (f.folder / name).read_bytes()
            text = data if name != "forcing.nc" else data[:4096]  # header only for binary data
            assert not FORBIDDEN.search(text), (f.folder.name, name, FORBIDDEN.search(text))
            if f.truth["release"] and name != "ais.csv":
                assert f"{f.truth['release']['lon']}".encode() not in data
            if source and name != "ais.csv":
                assert source.encode() not in data
        for name in ("case.json", "slick.geojson", "manifest.json"):
            if f.truth["release"]:
                assert f.truth["release"]["start"].encode() not in (f.folder / name).read_bytes()


def test_domain_follows_the_observed_slick_not_the_release(fixtures):
    for f in fixtures:
        box = f.case["bounding_box"]
        assert round((box["min_lon"] + box["max_lon"]) / 2, 1) == round(f.geometry.centroid.x, 1)
        assert round((box["min_lat"] + box["max_lat"]) / 2, 1) == round(f.geometry.centroid.y, 1)


def test_development_and_held_out_are_separate(fixtures):
    seeds = {split: [e["seed"] for e in LAYOUT.entries(split)] for split in SPLITS}
    assert len(seeds["heldout"]) >= 12
    every = seeds["dev"] + seeds["heldout"]
    assert len(every) == len(set(every))
    folders = {split: {f.folder.name for f in fixtures if f.split == split} for split in SPLITS}
    assert not folders["dev"] & folders["heldout"]
    assert {f.truth["family"] for f in fixtures if f.split == "dev"} == {
        f"F0{i}" for i in range(1, 8)}


def test_generator_shares_no_code_with_inference():
    for path in Path(atlas_evaluation.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            assert not {n.split(".")[0] for n in names} & {"atlas_science", "atlas_api"}, path


def test_inference_packages_never_reference_truth():
    for package in ("backend/src", "science/src"):
        for path in (REPO / package).rglob("*.py"):
            text = path.read_text()
            assert "evaluation/truth" not in text and "atlas_evaluation" not in text, path


def test_truth_is_bound_to_its_inputs(fixtures):
    for f in fixtures:
        manifest = json.loads((f.folder / "manifest.json").read_bytes())
        assert {i["name"]: i["sha256"] for i in manifest["files"]} == f.truth["input_sha256"]
