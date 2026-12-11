from whatsduo.core.downloads import expand_dir, sanitize_filename, unique_path, within_directory


def test_sanitize_filename_strips_paths_and_control_chars():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("C:\\Users\\me\\photo.jpg") == "photo.jpg"
    assert sanitize_filename("..") == "download"
    assert sanitize_filename(".") == "download"
    assert "\n" not in sanitize_filename("bad\nname.txt")
    assert "\x00" not in sanitize_filename("bad\x00name.txt")
    assert sanitize_filename("") == "download"


def test_sanitize_filename_limits_length():
    assert len(sanitize_filename("a" * 500 + ".txt")) <= 190


def test_unique_path_does_not_clobber(tmp_path):
    (tmp_path / "file.txt").write_text("existing", encoding="utf-8")
    first = unique_path(tmp_path, "file.txt")
    assert first.name == "file (1).txt"
    (tmp_path / first.name).write_text("existing", encoding="utf-8")
    assert unique_path(tmp_path, "file.txt").name == "file (2).txt"
    assert unique_path(tmp_path, "../escape.txt").parent == tmp_path


def test_expand_dir_expands_user(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert expand_dir("~/Downloads") == tmp_path / "Downloads"


def test_within_directory(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    assert within_directory(root / "a" / "b", root) is True
    assert within_directory(tmp_path / "elsewhere", root) is False
