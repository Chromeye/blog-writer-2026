from blog_agent.research.text import (
    clean_text,
    format_docs,
    html_to_text,
    is_bad,
    normalize_title,
)
from blog_agent.research.types import ResearchDoc


def test_normalize_title_strips_site_suffix():
    assert normalize_title("Nvidia Wins  Big | Reuters") == "nvidia wins big"


def test_is_bad_short_and_walled():
    assert is_bad(None) and is_bad("x" * 799)
    assert is_bad("Sign in to view this post" + "x" * 900)
    assert not is_bad("x" * 800)


def test_clean_text_drops_short_dupes_and_image_tags():
    assert (
        clean_text("Image 3: a cat\nthree word line\nthree word line\nab")
        == "three word line"
    )


def test_html_to_text_handles_empty_and_markup():
    assert html_to_text(None) is None
    assert "Hello world" in (
        html_to_text("<html><body><p>Hello world</p></body></html>") or ""
    )


def test_format_docs_caps_each_doc():
    doc: ResearchDoc = {
        "title": "T",
        "url": "https://a.example",
        "content": "",
        "score": 0.9,
        "published_date": None,
        "raw": "y" * 50,
        "raw_source": "farm",
        "farm_status": "ok",
    }
    out = format_docs([doc], max_doc_chars=10)
    assert (
        out
        == "<title>T</title>\n<link>https://a.example</link>\n<article>yyyyyyyyyy</article>"
    )
