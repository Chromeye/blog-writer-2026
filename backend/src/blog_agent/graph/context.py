"""Run parameters and the services a run needs."""

from dataclasses import dataclass
from datetime import date

from blog_agent.llm.types import LLMCaller
from blog_agent.research.types import PageFetcher, SearchClient
from blog_agent.tone import ToneLibrary

INSTRUCTIONS = """- Consider the target audience and always write an engaging article that causes the users to relate.
- Quote sources from the context material. DO NOT provide article with factual claims that do not have a corresponding source
- Cite sources with numbered markers: put [1], [2], ... right after every sentence with factual claim (number, quote, event). 
Number sources in order of first use and reuse a source's number when citing it again. Do not put URLs in the body text.
- End the article with a '## Sources' section: a numbered Markdown list with each cited source once, in number order, as `1. [Source title](url)`.
Every marker must match an entry and every entry must be cited. A claim without a marker, or a marker without a matching entry, counts as missing.
- Do not use counter positions of the type 'This is not ...This is ...' excessively. Maximum 2-3 per the whole article
- Do not use '—', only where absolutely necessary. Rephrase sentences, using ',' for example.
- Output well structured markdown following the plan's sections.
"""


@dataclass(frozen=True)
class RunParams:
    max_queries: int = 3
    max_results: int = 2
    max_selected_queries: int = 3
    query_researchers: int = 3
    max_cycles: int = 3
    doc_relevance_cutoff: float = 0.5
    instructions: str = INSTRUCTIONS
    max_feedback_cycles: int = 2
    word_target: int = 2000
    max_doc_chars: int = 12000


@dataclass(frozen=True)
class RunContext:
    params: RunParams
    llm: LLMCaller
    search: SearchClient
    fetcher: PageFetcher
    tone: ToneLibrary
    today: date
