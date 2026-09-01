"""Content-addressed media ids and path resolution."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from editscript.errors import EditError

SHA256_PREFIX = "sha256:"
_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class AssetRecord:
    filename: str
    paths: list[str]


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return SHA256_PREFIX + digest.hexdigest()


def asset_search_paths(project_dir: Path, media: Path) -> list[str]:
    resolved = media.expanduser().resolve()
    project_root = project_dir.expanduser().resolve()
    try:
        first = str(resolved.relative_to(project_root))
    except ValueError:
        first = media.name
    second = str(resolved)
    if first == second:
        return [first]
    return [first, second]


def resolve_media(media_id: str, assets: dict[str, AssetRecord], project_dir: Path) -> Path:
    if not media_id:
        raise EditError("NOT_READY", "no media on project — run oe ingest first")
    direct = Path(media_id)
    if direct.is_file():
        return direct
    nested = project_dir / media_id
    if nested.is_file():
        return nested
    if media_id.startswith(SHA256_PREFIX) and media_id in assets:
        record = assets[media_id]
        for entry in record.paths:
            candidate = Path(entry)
            if not candidate.is_absolute():
                candidate = project_dir / entry
            if candidate.is_file():
                return candidate
        raise EditError(
            "NOT_READY",
            f"media not found; place {record.filename} in the project directory or restore the ingest path",
        )
    raise EditError("NOT_READY", "no media on project — run oe ingest first")
