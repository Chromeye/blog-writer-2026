"""Prompt builders and structured-output schemas, ported from the prototype."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from blog_agent.graph.state import ChatTurn, Option
from blog_agent.llm.types import Message
from blog_agent.tone import ToneSample


def _msgs(system: str, user: str) -> list[Message]:
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


# --- schemas -----------------------------------------------------------------


class QuerySelection(BaseModel):
    has_relevant_queries: bool = Field(
        description="False if none of the supplied queries would help research the topic. Do not invent or force queries."
    )
    queries: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="0 to 3 rewritten queries, only from relevant ones. Empty if has_relevant_queries is false. Fewer than 3 is fine.",
    )


class ArticlePlan(BaseModel):
    has_enough_material: bool = Field(
        description="True only if the articles are enough for a detailed, well-referenced plan. If False, ask questions instead of forcing a plan."
    )
    plan: str = Field(
        default="", description="Detailed plan. Empty if has_enough_material is false."
    )
    questions: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="1 to 3 questions for the researcher. Empty if has_enough_material is true.",
    )


class DocAnalysis(BaseModel):
    verdict: Literal["write", "research"] = Field(
        description="The verdict of the analyser. Can be either 'write' or 'research'"
    )
    questions: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="Up to 3 questions to ask the researcher in order to write the article",
    )


class ResearchQueries(BaseModel):
    queries: list[str] = Field(
        max_length=5,
        description="Precise search queries, one per request, no numbering or commentary.",
    )


class RoutedReply(BaseModel):
    option: str = Field(
        description="The id of the option the editor chose, or 'feedback' if the reply is not a choice."
    )
    text: str | None = Field(
        default=None,
        description="The new topic or the feedback, extracted from the editor's reply, only when the chosen option needs text.",
    )


# --- helpers -----------------------------------------------------------------


def chat_notes(history: list[ChatTurn], topic: str) -> str:
    """What the editor typed while the article had this topic (no button presses)."""
    notes = [t["text"] for t in history if t.get("typed") and t.get("topic") == topic]
    if not notes:
        return ""
    return (
        "Notes from the editor in chat, oldest first. Where notes contradict each other, "
        "follow the latest:\n" + "\n".join(f"- {n}" for n in notes)
    )


def format_tone_samples(samples: list[ToneSample]) -> str:
    return "\n\n".join(
        f"<article>\n# {s.title}\n\n{s.body}\n</article>" for s in samples
    )


# --- research ----------------------------------------------------------------


def series_queries_prompt(topic: str, n: int, today: date) -> list[Message]:
    system = f"""You are an experted researcher. Your expertise is to provide
super relevant search queries on a topic that you receive from the user. You provide
queries that are time relevant and of recent news - past month, nothing older. To help
you format the queries propertly here is the date the requests comes in: {today}"""
    user = f"""Below is the topic that I would like to research. Provide just a list of {n} precise search queries
in the queries field. These will be used in research pipeline that AI agents can split and process.

Topic: {topic}"""
    return _msgs(system, user)


def query_select_prompt(topic: str, queries: list[str], k: int) -> list[Message]:
    queries_str = "\n".join(queries)
    system = """You are a researcher that needs to decide what queries to
search on and which are duplicates or not relevant to the topic and can be discarded.
User supplies topic and queries. You create queires that would return exhaustive results on the topic."""
    user = f"""I am interested in a deep dive in the following topic:

<topic>{topic}</topic>

Create up to {k} queries using the following queries as inspiration,
each on separate line.

Rewrite your new selected queries optimised for diverse and relevant search results.

Discard all repetitve queries. Discard all queries if they do not match or won't be helpful
to research the topic above.

<queries>
{queries_str}
</queries>

Return the selected queries as a list.
"""
    return _msgs(system, user)


def deep_research_prompt(questions: list[str], today: date) -> list[Message]:
    questions_str = "\n\n".join(questions)
    system = f"""You are a researcher who needs to convert questions to searchable queries.
You provide queries that are time relevant about recent news - past month, nothing older. To help
you format the queries propertly here is the date the questions have come in: {today}
"""
    user = f"""Here are the questions that have been asked by the article writer: {questions_str}
For each question write a relevant searchable query to be run through a search engine. Return the queries in the queries field.
Only return the queries, no preamble or thought process."""
    return _msgs(system, user)


# --- planning ----------------------------------------------------------------


def analyser_prompt(
    topic: str,
    docs_text: str,
    word_target: int,
    *,
    previous_plan: str = "",
    plan_feedback: str = "",
    force_plan: bool = False,
    chat_notes: str = "",
) -> list[Message]:
    system = f"""You are an experienced article writer. You would be given a series of articles and a topic.
Your job now is to decide whether you have all you need in order to produce a detailed plan for an article based
on the material provided. You have two options - produce the plan or ask additional questions.

When writing the plan think carefuly who would be interested in the topic. Deduce what would be the best approach
for the article and write a concise plan. The article should never be dry or pure theory. Think about use cases
and wider repercussions for the industry the article belongs to. Make sure the article fits within {word_target} words.

If you cannot produce a plan, supply a series of 1-3 additional questions to the researcher.

Either provide a plan or a list of questions. Nothing else.
"""
    if force_plan:
        system += "\nYou must produce a plan from the material you have. Questions are not allowed.\n"
    user = f"""Provide the plan for the following topic: {topic} based on the articles supplied.
Keep the plan under 600 words: per section give heading, purpose, target length and which sources to use.
Include the key figures, but don't write the section for the writer.
Ensure that you include references to concrete articles in the plan. The plan should include clear instructions on
structure and what the length and purpose of each section is.

<articles>
{docs_text}
<articles>
"""
    if plan_feedback:
        user += f"""
Here is the previous version of the plan:

<previous_plan>
{previous_plan}
</previous_plan>

Revise the plan using this editor feedback:

<editor_feedback>
{plan_feedback}
</editor_feedback>
"""
    if chat_notes:
        user += f"\n{chat_notes}\n"
    return _msgs(system, user)


def write_check_prompt(plan: str, docs_text: str) -> list[Message]:
    system = """You are an expert analyser. You task is to decide if you have enough documents to write an article
according to the plan provided."""
    user = f"""Below you will find the plan and the articles. Cast your verdict as either 'write' or 'research'. Make sure
the plan is fully covered by the articles. If you think the plan is not fully covered, your verdict should be 'research'.

If your verdict is 'research', deliver a list of questions to your researcher colleague. The questions should be specific and 
relevant to the plan. Do not ask for more articles, only ask questions that will help you write the article.

<plan>{plan}</plan>

<articles>{docs_text}</articles>

"""
    return _msgs(system, user)


# --- writing -----------------------------------------------------------------


def write_prompt(
    plan: str,
    docs_text: str,
    tone_samples: list[ToneSample],
    instructions: str,
    chat_notes: str,
) -> list[Message]:
    tone_rule = (
        "- Follow the tone of voice on previous article samples supplied.\n"
        if tone_samples
        else ""
    )
    system = f"""You are an expert copy writer. You have an approved plan and source material for an article.
The context documents have been verified to cover the plan well and you should be able to write a comprehensive article
following the plan closely. Abide by the following rules:
{tone_rule}{instructions}
"""
    user = f"""Write the article, quoting sources from the provided context documents. 
<plan>{plan}</plan>
using the context provided in the following articles
{docs_text}
"""
    if tone_samples:
        user += f"""applying the tone of voice found in these sampled blog articles:
{format_tone_samples(tone_samples)}
"""
    if chat_notes:
        user += f"\n{chat_notes}\n"
    return _msgs(system, user)


def validator_prompt(plan: str, article: str, instructions: str) -> list[Message]:
    system = """You are an article reviewer. Your job is to provide feedback if any to the article editors.
You are supplied with a plan and clear set of instructions that the article writers were required to follow.
You have to decide whether the article plan is implemented and istructions followed.
"""
    user = f"""Make sure the article is according to the plan and follows the instructions. If not, write concrete
feedback with list of amends. This is the feedback to the article editors. Make it concise. If plan and instructions are
completely satisfied, give the article a PASS grade by just replying '_PASS_', nothing else, no preamble.

Either provide feedback or say '_PASS_'

Here is the article plan:

<article_plan>
{plan}
</article_plan>

Below are additional instructions to validate:

<instructions>
{instructions}
</instructions>

Here is the article to review:

<article>
{article}
</article>

An exmaple feedback:

- Section <section_title> does not comply with the plan. It is too ambiguous and vague. Correct it with greater focus on
<concrete_recommendation>
- Claim <claim_quote> has no citation to source material at the end of the sentence. Either find it in the sources you have or drop the claim.
- You have used '_' too frequently. Rework/ rephrase unneeded occurences of the long dash to make your writing resemble human output more.
"""
    return _msgs(system, user)


def write_with_feedback_prompt(
    feedback: str, article: str, plan: str, docs_text: str, chat_notes: str
) -> list[Message]:
    system = """You are a senior article editor. Your task is to receive an article from your colleague and corresponding feedback from
reviewers and to apply it producing a corrected version of the article."""
    user = f"""Apply the following feedback to the article supplied by your teammate. Produced a new copy of the article

Feedback as follows:
<feedback>
{feedback}
</feedback>

The editor's requests take precedence. If reviewer feedback contradicts the editor's feedback or the editor's notes in chat,
follow the editor and ignore that part of the reviewer feedback.
The editor feedback is the editor's latest request: where it contradicts an older note in chat, follow the editor feedback.

Article to apply feedback to:
<article>
{article}
</article>

Article Plan for reference if the feedback refers to it:
<article_plan>
{plan}
</article_plan>

Keep the citation format: numbered markers like [1] after claims, and the numbered '## Sources' list at the end with
`1. [Source title](url)` entries. If you add or remove sources, renumber so markers and list still match.

Context sources from researched documents. Only use the context you have, do not make up facts:
<documents>
{docs_text}
</documents>
"""
    if chat_notes:
        user += f"\n{chat_notes}\n"
    return _msgs(system, user)


# --- routing -----------------------------------------------------------------


def router_prompt(
    question_message: str, options: list[Option], reply_text: str
) -> list[Message]:
    system = """You map an editor's chat reply to one of the options they were offered.
Answer with exactly one option id. If the reply is not a choice of any option
(for example it gives new instructions or comments), answer 'feedback'.
Options marked (needs text) also need text: when you choose one of them, put in
'text' only what the option needs, taken from the reply (for example just the new
topic, or just the feedback), without the rest of the sentence. If the reply does
not contain it, leave 'text' empty. For every other answer leave 'text' empty."""
    option_lines = "\n".join(
        f"{o['id']}: {o['label']}" + (" (needs text)" if o.get("needs_text") else "")
        for o in options
    )
    user = f"""Options:
{option_lines}

Question shown to the editor:
{question_message}

Editor's reply:
{reply_text}
"""
    return _msgs(system, user)
