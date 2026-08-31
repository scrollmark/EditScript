"""Character gate — names exist only after freeze."""

from editscript.index import Index


def freeze_character(index: Index, cluster_id: str, name: str) -> Index:
    characters = dict(index.characters)
    characters[name] = cluster_id
    return Index(
        words=list(index.words),
        markers=dict(index.markers),
        clips=dict(index.clips),
        characters=characters,
    )
