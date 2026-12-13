import pytest

from atlas_api.storage import LocalArtifactStore


def test_publish_read_and_never_overwrite(tmp_path):
    store = LocalArtifactStore(tmp_path)
    store.publish("cases/a/file.json", b"one")
    assert store.exists("cases/a/file.json") and store.read("cases/a/file.json") == b"one"
    with pytest.raises(FileExistsError):
        store.publish("cases/a/file.json", b"two")
    assert store.read("cases/a/file.json") == b"one"
    assert [p.name for p in (tmp_path / "cases" / "a").iterdir()] == ["file.json"]  # no partials
    store.discard("cases/a/file.json")
    assert not store.exists("cases/a/file.json")


@pytest.mark.parametrize("key", ["../escape", "/etc/passwd", "a/../../b", "a\\b"])
def test_unsafe_keys_never_reach_the_filesystem(tmp_path, key):
    with pytest.raises(ValueError):
        LocalArtifactStore(tmp_path / "root").publish(key, b"x")
    assert list(tmp_path.iterdir()) == []


def test_symlink_out_of_the_root_is_refused(tmp_path):
    (tmp_path / "root").mkdir()
    (tmp_path / "outside").mkdir()
    (tmp_path / "root" / "cases").symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError):
        LocalArtifactStore(tmp_path / "root").publish("cases/x", b"x")
    assert list((tmp_path / "outside").iterdir()) == []
