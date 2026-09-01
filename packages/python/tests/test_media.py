import hashlib
from pathlib import Path

import pytest

from editscript.errors import EditError
from editscript.media import AssetRecord, asset_search_paths, hash_file, resolve_media


def test_hash_file_is_sha256_prefix(tmp_path: Path) -> None:
    path = tmp_path / "a.bin"
    path.write_bytes(b"hello")
    expected = "sha256:" + hashlib.sha256(b"hello").hexdigest()
    assert hash_file(path) == expected
    assert len(hash_file(path)) == 7 + 64


def test_asset_search_paths_outside_project(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"x")
    paths = asset_search_paths(project, media)
    assert paths[0] == "talk.mp4"
    assert paths[1] == str(media.resolve())


def test_asset_search_paths_inside_project(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    media = project / "talk.mp4"
    media.write_bytes(b"x")
    paths = asset_search_paths(project, media)
    assert paths[0] == "talk.mp4"
    assert paths[1] == str(media.resolve())


def test_resolve_media_legacy_path(tmp_path: Path) -> None:
    media = tmp_path / "talk.mp4"
    media.write_bytes(b"x")
    assert resolve_media(str(media), {}, tmp_path / "proj") == media


def test_resolve_media_sha256_via_project_filename(tmp_path: Path) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    placed = project / "talk.mp4"
    placed.write_bytes(b"x")
    media_id = "sha256:" + ("ab" * 32)
    assets = {
        media_id: AssetRecord(
            filename="talk.mp4",
            paths=["talk.mp4", "/missing/original.mp4"],
        )
    }
    assert resolve_media(media_id, assets, project) == placed


def test_resolve_media_missing_is_not_ready(tmp_path: Path) -> None:
    media_id = "sha256:" + ("cd" * 32)
    assets = {media_id: AssetRecord(filename="talk.mp4", paths=["talk.mp4"])}
    with pytest.raises(EditError) as exc_info:
        resolve_media(media_id, assets, tmp_path / "proj")
    assert exc_info.value.code == "NOT_READY"
    assert "talk.mp4" in exc_info.value.message
