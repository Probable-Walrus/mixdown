from dataclasses import dataclass, field


@dataclass(frozen=True)
class Track:
    number: int
    title: str
    artist: str
    seconds: int
    album: str = ""
    url: str = ""
    cover: str = ""
    key: str = ""
    thumbnail: str = ""


@dataclass(frozen=True)
class Collection:
    title: str
    kind: str
    source: str
    tracks: list[Track] = field(default_factory=list)
    cover: str = ""
    notice: str = ""
