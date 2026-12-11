from blog_agent.runs.sync import (
    article_title,
    fields_from_update,
    fields_from_values,
    status_for_stage,
    word_count,
)

ARTICLE = (
    "# Big Title\n\nOne two three [1].\n\n## Sources\n\n1. [A](https://a.example)\n"
)


def test_word_count_stops_at_sources():
    assert word_count(ARTICLE) == 5  # Big Title One two three
    assert word_count("") == 0


def test_article_title():
    assert article_title(ARTICLE) == "Big Title"
    assert article_title("no heading") is None


def test_status_for_stage():
    assert [status_for_stage(s, editing=False) for s in range(1, 7)] == [
        "researching",
        None,
        "writing",
        "validating",
        "validating",
        None,
    ]
    assert status_for_stage(4, editing=True) == "editing"
    assert status_for_stage(1, editing=True) == "researching"


def test_fields_from_update():
    assert fields_from_update({"final_article": ARTICLE, "force_write": False}) == {
        "article_md": ARTICLE,
        "word_count": 5,
        "title": "Big Title",
    }
    assert fields_from_update({"user_topic": "New", "result_docs": None}) == {
        "topic": "New",
        "title": "New",
    }
    assert fields_from_update(None) == {}


def test_fields_from_values_sources():
    docs = [
        {
            "title": "T",
            "url": "https://a.example",
            "score": 0.9,
            "content": "",
            "raw": "x",
            "published_date": None,
            "raw_source": "farm",
            "farm_status": "ok",
        }
    ]
    f = fields_from_values(
        {"user_topic": "t", "article_plan": "P", "result_docs": docs}
    )
    assert f["plan_md"] == "P"
    assert f["sources"] == [{"title": "T", "url": "https://a.example", "score": 0.9}]


def test_change_topic_reset_clears_article_fields():
    f = fields_from_update(
        {
            "final_article": "",
            "article_plan": "",
            "last_validator_feedback": "",
            "kept_validator_feedback": "",
            "user_topic": "New topic",
        }
    )
    assert (f["article_md"], f["word_count"], f["plan_md"], f["last_feedback_md"]) == (
        "",
        0,
        "",
        "",
    )
    assert f["kept_feedback_md"] == ""
    assert (f["topic"], f["title"]) == ("New topic", "New topic")


def test_kept_feedback_maps_to_its_column():
    f = fields_from_update(
        {"last_validator_feedback": "", "kept_validator_feedback": "- fix A"}
    )
    assert (f["last_feedback_md"], f["kept_feedback_md"]) == ("", "- fix A")


def test_final_article_h1_gives_title():
    assert fields_from_update({"final_article": ARTICLE})["title"] == "Big Title"


def test_fields_from_values_empty_article():
    f = fields_from_values({"user_topic": "t", "final_article": ""})
    assert f["article_md"] == "" and f["word_count"] == 0
    assert f["title"] == "t"


def test_blank_h1_and_sources_case():
    assert article_title("#   \n\ntext") is None
    assert word_count("One two\n\n## sources\n\n1. x y z") == 2
