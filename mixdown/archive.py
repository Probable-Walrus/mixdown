from zipfile import ZIP_STORED, ZipFile, ZipInfo

from mixdown.filenames import MAX_BYTES, clean, shorten

CHUNK_BYTES = 1024 * 1024
DEFAULT_NAME = "Mixdown"


class _Pipe:
    def __init__(self):
        self.pending = bytearray()

    def write(self, data):
        self.pending += data
        return len(data)

    def flush(self):
        pass

    def drain(self):
        data = bytes(self.pending)
        self.pending.clear()
        return data


def stream_zip(paths):
    return stream_named_zip((path, path.name) for path in paths)


def stream_named_zip(entries):
    pipe = _Pipe()
    with ZipFile(pipe, "w", ZIP_STORED) as archive:
        for path, name in entries:
            info = ZipInfo.from_file(path, name)
            with path.open("rb") as source, archive.open(info, "w", force_zip64=True) as entry:
                while chunk := source.read(CHUNK_BYTES):
                    entry.write(chunk)
                    yield pipe.drain()
    yield pipe.drain()


def safe_zip_name(title):
    name = clean(title) or DEFAULT_NAME
    return shorten(name, MAX_BYTES - len(".zip")) + ".zip"
