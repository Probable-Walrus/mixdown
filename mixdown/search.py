from collections import OrderedDict

from mixdown.links import looks_like_link
from mixdown.models import Collection

MAX_QUERY_LENGTH = 200
MAX_RESULTS = 6
MAX_REMEMBERED = 1000
MAX_REUSED_SEARCHES = 100


class InvalidSearch(ValueError):
    pass


class Searcher:
    def __init__(self, finder):
        self.finder = finder
        self.found = OrderedDict()
        self.recent = OrderedDict()

    def search(self, query):
        query = query.strip()
        self._check(query)
        tracks = self.recent.get(query)
        if tracks is None:
            tracks = self.finder.search(query, MAX_RESULTS)
            self._reuse_later(query, tracks)
        for track in tracks:
            self._remember(track)
        return tracks

    def collection_for(self, key):
        track = self.found.get(key)
        if track is None:
            return None
        return Collection(title=track.title, kind="track", source="youtube", tracks=[track], cover=track.thumbnail)

    def _reuse_later(self, query, tracks):
        self.recent[query] = tracks
        while len(self.recent) > MAX_REUSED_SEARCHES:
            self.recent.popitem(last=False)

    def _check(self, query):
        if not query:
            raise InvalidSearch("Type a song to search")
        if looks_like_link(query):
            raise InvalidSearch("That looks like a link, so it can't be searched for")
        if len(query) > MAX_QUERY_LENGTH:
            raise InvalidSearch("That search is too long")

    def _remember(self, track):
        self.found[track.key] = track
        self.found.move_to_end(track.key)
        while len(self.found) > MAX_REMEMBERED:
            self.found.popitem(last=False)
