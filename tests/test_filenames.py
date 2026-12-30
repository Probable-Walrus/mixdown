import pytest

from mixdown.filenames import clean, fit_name, shorten, track_filename
from mixdown.models import Track


def named(title, artist="Ivy Okafor"):
    return Track(number=7, title=title, artist=artist, seconds=100)


def test_numbered_name():
    assert track_filename(named("Harbor Lights")) == "007 - Ivy Okafor - Harbor Lights.mp3"


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("AC/DC", "ACDC"),
        ("What?*", "What"),
        ("../../etc/passwd", "....etcpasswd"),
        ('a<b>c:"d|e\\f', "abcdef"),
    ],
)
def test_unsafe_characters_are_removed(title, expected):
    assert track_filename(named(title)) == f"007 - Ivy Okafor - {expected}.mp3"


def test_long_names_are_shortened():
    assert len(track_filename(named("x" * 500)).encode()) <= 255


def test_single_track_has_no_number():
    name = track_filename(named("Harbor Lights"), numbered=False)
    assert name == "Ivy Okafor - Harbor Lights.mp3"


def test_long_names_fit_byte_limit():
    name = track_filename(named("音" * 200))
    assert len(name.encode()) <= 255
    assert name.endswith(".mp3")
    assert "\ufffd" not in name


class TestStrangeNames:
    def test_cutting_never_splits_an_emoji(self):
        name = track_filename(named("🎵" * 100))
        assert len(name.encode()) <= 255
        assert "�" not in name

    def test_control_characters_removed(self):
        assert track_filename(named("Har\nbor\tLights")) == "007 - Ivy Okafor - HarborLights.mp3"

    def test_japanese_is_kept(self):
        assert track_filename(named("夜明け")) == "007 - Ivy Okafor - 夜明け.mp3"

    def test_bad_title_keeps_artist(self):
        assert track_filename(named("???")) == "007 - Ivy Okafor.mp3"

    def test_bad_artist_keeps_title(self):
        assert track_filename(named("Harbor", artist="///")) == "007 - Harbor.mp3"

    def test_fallback_name(self):
        assert track_filename(named("???", artist="   ")) == "007 - Untitled.mp3"
        assert track_filename(named("???", artist="   "), numbered=False) == "Untitled.mp3"


class TestWindowsNames:
    @pytest.mark.parametrize("title", ["CON", "con", "PRN", "AUX", "NUL", "COM1", "lpt9", "CON.live", " nul "])
    def test_reserved_names_are_changed(self, title):
        name = track_filename(Track(number=1, title=title, artist="", seconds=1), numbered=False)
        assert name.split(".")[0].strip().upper() not in {"CON", "PRN", "AUX", "NUL", "COM1", "LPT9"}
        assert name.endswith(".mp3")

    @pytest.mark.parametrize("title", ["Console", "Nullify", "Common", "COM10", "Auxiliary"])
    def test_similar_names_kept(self, title):
        assert clean(title) == title

    @pytest.mark.parametrize("text, expected", [("What now?.", "What now"), ("Dots...", "Dots"), ("End . . ", "End")])
    def test_no_trailing_dots_or_spaces(self, text, expected):
        assert clean(text) == expected

    def test_only_dots_leaves_nothing(self):
        assert clean("...") == ""

    def test_shorten_strips_trailing_dot(self):
        assert shorten("abc. def", 5) == "abc"

    def test_fits_windows_path(self):
        name = track_filename(Track(number=1, title="x" * 500, artist="y" * 500, seconds=1))
        folder = r"C:\Users\someone.long\Mixdown" + "\\" + "f" * 32 + "\\"
        assert len(folder + name) < 260

    def test_cut_japanese_stays_valid(self):
        name = track_filename(Track(number=1, title="夜" * 300, artist="", seconds=1))
        assert name.encode().decode() == name


class TestFitName:
    def test_short_names_are_untouched(self):
        assert fit_name("song.mp3", 40) == "song.mp3"

    def test_long_name_keeps_extension(self):
        name = fit_name("x" * 200 + ".mp3", 40)
        assert len(name) == 40
        assert name.endswith(".mp3")

    def test_emoji_count_double(self):
        name = fit_name("🎵" * 50 + ".mp3", 21)
        assert len(name.encode("utf-16-le")) // 2 <= 21
        assert name.endswith(".mp3")
        assert "\ufffd" not in name

    def test_fit_strips_trailing_dot(self):
        assert fit_name("abc. " + "x" * 50 + ".mp3", 9) == "abc.mp3"

    def test_deep_folder_keeps_usable_name(self):
        name = fit_name("x" * 200 + ".mp3", -30)
        assert name.endswith(".mp3")
        assert len(name) >= 8


class TestBrokenText:
    def test_lone_surrogate(self):
        name = track_filename(Track(number=1, title="a\ud83cb", artist="", seconds=1))
        assert name.encode().decode() == name
