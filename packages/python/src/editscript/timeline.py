"""Immutable timeline records for the mutation algebra."""

from dataclasses import dataclass
from fractions import Fraction

from editscript.time import RationalTime


@dataclass(frozen=True)
class Clip:
    id: str
    track: str
    start: RationalTime
    duration: RationalTime
    source_in: RationalTime
    source_out: RationalTime
    rate: Fraction = Fraction(1)
    link: str | None = None
    media_id: str = ""


@dataclass(frozen=True)
class Track:
    id: str
    kind: str
    clips: list[Clip]


@dataclass(frozen=True)
class Timeline:
    fps: Fraction
    tracks: list[Track]

    def sequence_duration(self) -> RationalTime:
        ends: list[Fraction] = [
            clip.start.seconds + clip.duration.seconds
            for track in self.tracks
            for clip in track.clips
        ]
        if not ends:
            return RationalTime.from_seconds(Fraction(0, 1))
        return RationalTime.from_seconds(max(ends))
