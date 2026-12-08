"""Run parameters and the services a run needs."""

from dataclasses import dataclass
from datetime import date

from blog_agent.llm.types import LLMCaller
from blog_agent.research.types import PageFetcher, SearchClient
from blog_agent.tone import ToneLibrary

INSTRUCTIONS = """- Consider the target audience and always write an engaging article that causes the users to relate.
- Quote sources from the context material. DO NOT provide article with claims that do not have corresponding links to the sources
- Every factual claim (number, quote, event) must have a markdown link [text](url). Bracket tags like [OneMint] without a URL count as missing. 
- Do not use counter positions of the type 'This is not ...This is ...' excessively. Maximum 2-3 per the whole article
- Do not use '—' excessively
- Output well structured markdown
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
