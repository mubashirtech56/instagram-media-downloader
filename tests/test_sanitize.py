import pytest

from app.native import (
    count_files,
    exists,
    file_size,
    hash_bytes,
    hash_file_xxh64,
    mkdirs,
    move_file,
    remove_file,
    sanitize_filename,
    sanitize_username,
    truncate_filename,
)


def _importable(name):
    import importlib
    try:
        importlib.import_module(name)
        return True
    except Exception:
        return False


class TestSanitize:
    def test_replaces_illegal_chars(self):
        name = sanitize_filename('a b??:bad/name<>*|.txt')
        assert '/' not in name and '\\' not in name
        assert ':' not in name and '*' not in name

    def test_collapses_whitespace(self):
        assert sanitize_filename('  multi   word  ').startswith('multi word')

    def test_trims_dots_and_spaces(self):
        out = sanitize_filename('..myfile.. ')
        assert not out.startswith('.')
        assert not out.endswith('.')

    def test_empty_becomes_unnamed(self):
        assert sanitize_filename('') == 'unnamed'
        assert sanitize_filename('///') != ''

    def test_reserved_windows_names_prefixed(self):
        assert sanitize_filename('CON') != 'CON'
        assert sanitize_filename('COM1.txt') != 'COM1.txt'

    def test_dot_dot_is_reserved(self):
        assert sanitize_filename('..') != '..'

    def test_single_component_only(self):
        out = sanitize_filename('folder/sub/file.jpg')
        assert '/' not in out and '\\' not in out


class TestSanitizeUsername:
    def test_url_username_kept(self):
        assert sanitize_username('@photographer.one/') == 'photographer.one'

    def test_illegal_chars_stripped(self):
        assert sanitize_username('user!name#') == 'username'

    def test_case_lowered(self):
        assert sanitize_username('MyAccoUnt') == 'myaccount'

    def test_leading_trailing_dots_removed(self):
        assert sanitize_username('.username.') == 'username'

    def test_squashes_consecutive_dots(self):
        assert sanitize_username('a..b') == 'a.b'

    def test_empty_falls_back(self):
        assert sanitize_username('!@#$') == 'unknown'


class TestTruncate:
    def test_keeps_extension(self):
        out = truncate_filename('x' * 300 + '.jpg', 50)
        assert len(out) <= 50
        assert out.endswith('.jpg')

    def test_short_stays(self):
        assert truncate_filename('short.jpg', 255) == 'short.jpg'


class TestFilesystem:
    def test_mkdirs_and_exists(self, tmp_path):
        target = str(tmp_path / "a" / "b" / "c")
        assert mkdirs(target) is True
        assert exists(target) is True

    def test_file_size(self, tmp_path):
        p = tmp_path / "f.bin"
        p.write_bytes(b"0123456789")
        assert file_size(str(p)) == 10
        assert file_size(str(tmp_path / "missing")) == -1

    def test_remove_and_move(self, tmp_path):
        src = tmp_path / "s.bin"
        dst = tmp_path / "d" / "nested" / "t.bin"
        src.write_bytes(b"hello")
        assert move_file(str(src), str(dst)) is True
        assert not src.exists()
        assert dst.exists()
        assert remove_file(str(dst)) is True
        assert not dst.exists()

    def test_count_files(self, tmp_path):
        for name in ("a", "b", "c"):
            (tmp_path / name).write_text("x")
        (tmp_path / "sub").mkdir()
        assert count_files(str(tmp_path)) == 3


class TestHash:
    @pytest.mark.skipif(not _importable("_igdown_core"),
                        reason="native module not built")
    def test_file_and_bytes_agree(self, tmp_path):
        data = b"hello native world" * 4096
        p = tmp_path / "h.bin"
        p.write_bytes(data)
        assert hash_file_xxh64(str(p)) == hash_bytes(data.decode("latin1"))

    def test_hash_file_missing(self):
        assert hash_file_xxh64("/does/not/exist") == ""

    def test_deterministic(self, tmp_path):
        p = tmp_path / "h.bin"
        p.write_bytes(b"same bytes")
        assert hash_file_xxh64(str(p)) == hash_file_xxh64(str(p))
        p.write_bytes(b"same bytes")
        assert hash_bytes("same bytes") == hash_bytes("same bytes")