from mixdown.errors import SourceError

SOURCE_NAMES = {"youtube": "YouTube", "spotify": "Spotify"}


class Sources:
    def __init__(self, by_name):
        self.by_name = by_name

    def resolve(self, link):
        source = self.by_name.get(link.source)
        if source is None:
            raise SourceError(f"{SOURCE_NAMES[link.source]} links aren't supported yet")
        return source.resolve(link)
