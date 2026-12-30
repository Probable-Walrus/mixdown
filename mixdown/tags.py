from mutagen.easyid3 import EasyID3
from mutagen.id3 import APIC, ID3, ID3NoHeaderError


def write_tags(path, track):
    try:
        tags = EasyID3(path)
    except ID3NoHeaderError:
        tags = EasyID3()
    tags["title"] = track.title
    tags["artist"] = track.artist
    tags["tracknumber"] = str(track.number)
    if track.album:
        tags["album"] = track.album
    tags.save(path)


def write_cover(path, image):
    tags = ID3(path)
    tags.delall("APIC")
    tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="", data=image))
    tags.save(path)
