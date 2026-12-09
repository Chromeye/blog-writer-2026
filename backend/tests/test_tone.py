import random
from pathlib import Path

from blog_agent.tone import ToneLibrary, ToneSample, normalize_sample


def test_tone_company_then_default(tmp_path):
    (tmp_path / "streameye").mkdir()
    (tmp_path / "streameye" / "a_post.md").write_text("S")
    (tmp_path / "default").mkdir()
    (tmp_path / "default" / "d.md").write_text("D")
    lib = ToneLibrary(tmp_path)
    assert [s.body for s in lib.sample("Streameye")] == ["S"]
    assert [s.body for s in lib.sample("Chromeye")] == ["D"]
    assert lib.sample("Streameye")[0].title == "a post"


def test_bom_stripped():
    assert normalize_sample(Path("a_b.md"), "﻿Body") == ToneSample("a b", "Body")


def test_h2_is_not_a_title():
    assert normalize_sample(Path("a_b.md"), "## Sub\nBody") == ToneSample(
        "a b", "## Sub\nBody"
    )


def test_title_from_file_name():
    assert normalize_sample(Path("my_great-post.md"), "Body") == ToneSample(
        "my great post", "Body"
    )


def test_title_from_h1():
    assert normalize_sample(
        Path("x.md"), "\n# Real Title\n\nBody\n\n\n\nMore"
    ) == ToneSample("Real Title", "Body\n\nMore")


def test_title_from_front_matter():
    raw = '---\ntitle: "Real Title"\ndate: 2026-01-01\n---\n# Other\nBody'
    assert normalize_sample(Path("x.md"), raw) == ToneSample(
        "Real Title", "# Other\nBody"
    )


def test_front_matter_without_title_uses_h1():
    assert normalize_sample(Path("x.md"), "---\ndate: 1\n---\n# H\nB").title == "H"


def test_front_matter_after_bom():
    raw = "﻿---\ntitle: 'T'\n---\nBody"
    assert normalize_sample(Path("x.md"), raw) == ToneSample("T", "Body")


def test_tone_samples_at_most_k(tmp_path):
    d = tmp_path / "acme"
    d.mkdir()
    for i in range(7):
        (d / f"post_{i}.md").write_text(f"body {i}")
    lib = ToneLibrary(tmp_path)
    got = lib.sample("acme", rng=random.Random(1))
    assert len(got) == 5
    assert got == lib.sample("acme", rng=random.Random(1))
    assert len(lib.sample("acme", k=10)) == 7


def test_tone_missing_root_returns_empty(tmp_path):
    assert ToneLibrary(tmp_path / "nope").sample("x") == []


def test_companies_lists_folders_except_default(tmp_path):
    for name in ("streameye", "chromeye", "default", ".git"):
        (tmp_path / name).mkdir()
    (tmp_path / "notes.md").write_text("x")
    assert ToneLibrary(tmp_path).companies() == ["chromeye", "streameye"]


def test_sample_refuses_path_names(tmp_path):
    root = tmp_path / "lib"
    (root / "default").mkdir(parents=True)
    (root / "default" / "a.md").write_text("# A\nbody")
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / "s.md").write_text("# S\nleak")
    lib = ToneLibrary(root)
    assert [s.title for s in lib.sample("../secret", k=1)] == ["A"]
    assert [s.title for s in lib.sample("default/../../secret", k=1)] == ["A"]


def test_companies_lists_only_selectable_folders(tmp_path):
    for name in ("streameye", "Chromeye", "my company", "a.b", "-x", "ok_1-b"):
        (tmp_path / name).mkdir()
    assert ToneLibrary(tmp_path).companies() == ["ok_1-b", "streameye"]


def test_sample_name_with_trailing_newline_falls_back_to_default(tmp_path):
    (tmp_path / "default").mkdir()
    (tmp_path / "default" / "a.md").write_text("# A\nbody")
    (tmp_path / "acme").mkdir()
    (tmp_path / "acme" / "b.md").write_text("# B\nbody")
    lib = ToneLibrary(tmp_path)
    assert [s.title for s in lib.sample("acme", k=1)] == ["B"]
    assert [s.title for s in lib.sample("acme\n", k=1)] == ["A"]
