"""Reference copy of the notebook prototype graph (Various_Coding_Tests_Misc.ipynb).

Read-only reference for porting into backend/src/blog_agent. Not imported or run.
Internal hosts are replaced with placeholders; notebook test cells are omitted.
"""


# ===== notebook cell 2 =====
from dotenv import load_dotenv, find_dotenv
_ = load_dotenv(find_dotenv(), override=True)

import asyncio, re

from dataclasses import dataclass
from langgraph.graph import StateGraph, START, END
from langgraph.graph import MessagesState
from langgraph.prebuilt import ToolNode
from langgraph.prebuilt import tools_condition
from langgraph.types import Send
from langgraph.runtime import Runtime
from langgraph.types import Command


from pydantic import BaseModel, Field

from tavily import TavilyClient, AsyncTavilyClient

from langgraph.checkpoint.memory import MemorySaver

from langchain_openai import ChatOpenAI

from typing import Annotated, List, Dict, Literal, TypedDict

import json, operator
from datetime import date

from modules import ConsolidateDocs, ConsolidatedDoc
import trafilatura
from bs4 import BeautifulSoup


# _ = load_dotenv() # read local .env file

# ===== notebook cell 5 =====
def queries_reducer(left: List, right: List | None) -> List:
    if right is None:      # explicit reset signal
        return []
    return (left or []) + right

# ============================================================================
# 1) ROOT CAUSE: result_docs gets duplicated every time a subgraph returns.
#    A compiled subgraph used as a node returns its WHOLE state, and the parent
#    applies operator.add -> parent docs + (parent docs + new docs).
#    Replace operator.add with a URL-dedup reducer in ResearcherState AND
#    WriterState (and give ValidatorState the same, it also returns result_docs).
# ============================================================================

def docs_reducer(left: list | None, right: list | None) -> list:
    """Append only docs whose URL we haven't seen. Kills subgraph echo + cross-cycle repeats."""
    left = left or []
    seen = {d["url"] for d in left}
    out = list(left)
    for d in right or []:
        if d["url"] not in seen:
            seen.add(d["url"])
            out.append(d)
    return out

# ===== notebook cell 6 =====
# The State

class SearchResult(TypedDict):
    title: str
    content: str
    published_date: str
    raw: str
    url: str
    score: float
    

class ResearcherState(dict):

    user_topic: str # The input of the graph - whatever the user wants to research
    queries: Annotated[List[str], queries_reducer] # queries to search
    selected_queries: List[str] # The selected queries we are going to search on
    result_docs: Annotated[List[SearchResult], docs_reducer]
    final_article: str
    additional_questions: List[str]
    cycles: int # Full graph cycles
    reached_max_feedbacks: bool
    article_plan: str

# Models
class QuerySelection(BaseModel):
    
    has_relevant_queries: bool = Field(
        description="False if none of the supplied queries would help research the topic. Do not invent or force queries."
    )
    queries: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="0 to 3 rewritten queries, only from relevant ones. Empty if has_relevant_queries is false. Fewer than 3 is fine.",
    )


# ===== notebook cell 8 =====
WALL_MARKERS = ("authwall", "sign in to view", "join linkedin", "log in to continue",
                "enable javascript", "verify you are human")
MIN_CHARS = 800

def html_to_text(html: str | None) -> str | None:
    if not html:
        return None
    if trafilatura:
        text = trafilatura.extract(html, include_tables=True, include_links=False)
        if text:
            return text
    return BeautifulSoup(html, "html.parser").get_text(" ", strip=True)

def farm_text_for(cd: ConsolidatedDoc | None) -> str | None:
    if cd is None:
        return None
    if cd.doc_type == "html":
        return html_to_text(cd.page_content)
    if cd.doc_type == "pdf":
        return cd.page_content          # assuming your loader already extracted PDF text
    return None   

def normalize_title(title: str | None) -> str:
    title = (title or "").lower().split(" | ")[0]
    return " ".join(title.split())

def is_bad(text: str | None) -> bool:
    if not text or len(text) < MIN_CHARS:
        return True
    head = text[:2000].lower()
    return any(m in head for m in WALL_MARKERS)

class ChatMessage(TypedDict):
    role: Literal["system", "user"]
    content: List[dict]

def to_messages(user_message: str, system_message: str | None = None) -> list[ChatMessage]:
    messages = []
    if system_message:
        messages.append({"role": "system", 
                        "content": [{"type": "text", "text": system_message}]})
    messages.append({"role": "user", 
                     "content": [{"type": "text", "text": user_message}]})
    return messages

async def tavily_search_multiple(
    search_queries: list[str],
    max_results: int = 3,
    topic: Literal["general", "news", "finance"] = "general",
    include_raw_content: bool | Literal["markdown", "text"] = "text",
) -> list[dict]:
    client = AsyncTavilyClient()
    return await asyncio.gather(*(
        client.search(query=q, max_results=max_results,
                      include_raw_content=include_raw_content, topic=topic)
        for q in search_queries
    ))

def format_docs(docs: List[SearchResult]):

    """ Format the docs in LLM readable format """

    return "\n\n".join([f"""<title>{doc['title']}</title>\n<link>{doc['url']}</link>\n<article>{doc['raw']}</article>""" for doc in docs])

def make_llm(thinking: bool, **kw):
    return ChatOpenAI(
        model="Qwen3.8-27B-AWQ-INT4",
        base_url="<LOCAL_LLM_URL>",
        api_key="not_needed",
        streaming=True,
        extra_body={"chat_template_kwargs": {"enable_thinking": thinking}},
        **kw,
    )

IMG = re.compile(r"Image \d+(:[^\n]*)?")

def clean_text(text: str | None, min_words: int = 3) -> str | None:
    if not text:
        return text
    text = IMG.sub("", text)
    seen, out = set(), []
    for line in text.splitlines():
        line = " ".join(line.split())
        if len(line.split()) < min_words or line in seen:
            continue
        seen.add(line)
        out.append(line)
    return "\n".join(out)

    
llm_base = make_llm(False, temperature=0.25, max_tokens=4000)
llm = make_llm(True, temperature=0.7, max_tokens=20000, timeout=1800, max_retries=0)

# ChatOpenAI(
#     model="Qwen3.8-27B-AWQ-INT4",          # Swap with any supported model
#     temperature=0.7,
#     base_url="<LOCAL_LLM_URL>",
#     api_key="not_needed",
#     streaming=True,
#     timeout=1800,
#     max_retries=0,
#     max_tokens=32000
# )

# Returns a date object (e.g., datetime.date(2023, 10, 27))
today = date.today()

# ===== notebook cell 17 =====
@dataclass
class ConfigParams:
    max_queries: int = 3
    max_results: int = 2
    max_selected_queries: int = 3
    query_researchers: int = 3
    max_cycles: int = 3
    doc_relevance_cutoff: float = 0.5
    instructions: str = """- Consider the target audience and always write an engaging article that causes the users to relate.
- Quote sources from the context material. DO NOT provide article with claims that do not have corresponding links to the sources
- Every factual claim (number, quote, event) must have a markdown link [text](url). Bracket tags like [OneMint] without a URL count as missing. 
- Do not use counter positions of the type 'This is not ...This is ...' excessively. Maximum 2-3 per the whole article
- Do not use '—' excessively
- Output well structured markdown
"""
    max_feedback_cycles: int = 2
    

# ===== notebook cell 19 =====
def query_decision(state: ResearcherState):

    """ Makes decision what query to use for reasearch """

    topic = state.get("user_topic", "")

    system_message = f"""You are an experted researcher. Your expertise is to provide
    super relevant search queries on a topic that you receive from the user. You provide
    queries that are time relevant and of recent news - past month, nothing older. To help
    you format the queries propertly here is the date the requests comes in: {today}"""
    user_message = f"""Below is the topic that I would like to research. Provide just a string of 3 precise search queries
    delimited with ::. These will be used in research pipeline that AI agents can split and process.
    
    Topic: {topic}"""
    
    prompt = to_messages(user_message, system_message)

    result = llm.invoke(prompt)

    queries = [q.strip() for q in result.content.split('::')]

    return {"queries": queries}

def series_queries(state: dict, runtime: Runtime[ConfigParams]):

    """ processes few parallel query researchers """
        
    system_message = f"""You are an experted researcher. Your expertise is to provide
    super relevant search queries on a topic that you receive from the user. You provide
    queries that are time relevant and of recent news - past month, nothing older. To help
    you format the queries propertly here is the date the requests comes in: {today}"""
    user_message = f"""Below is the topic that I would like to research. Provide just a string of {runtime.context.max_queries} precise search queries
    delimited with ::. These will be used in research pipeline that AI agents can split and process.
    
    Topic: {state['topic']}"""

    prompt = to_messages(user_message, system_message)

    result = llm.invoke(prompt)

    queries = [q.strip() for q in result.content.split('::')]

    return {"queries": queries}
def start_query_search(state: ResearcherState, runtime: Runtime[ConfigParams]):

    """Finds out if this is first cycle and proxies topic to query search. If cycle is > 0
    it sends the additional questions as topics to the series of queries"""
    
    topic = state.get("user_topic", None)
    cycles = state.get("cycles", 0)
    additional_questions = state.get("additional_questions", "")
    
    if not topic:
        raise ValueError("Missing topic by the user")
    if cycles == 0: # first run we just gettin started
        return [Send("series_queries", {"topic": topic}) for i in range(runtime.context.query_researchers)] # can pass a config for this 3
    else:
        if not additional_questions:
            raise ValueError("Not first run, we should have additional questions here!")
        return [Send("series_queries", {"topic": additional_questions[i]}) for i in range(len(additional_questions))] # here we pass each question as a topic
    

# ===== notebook cell 21 =====
def query_select(state: ResearcherState, runtime: Runtime[ConfigParams]):

    """ Node that will decide which queries to search on """

    queries = state.get("queries", [])
    topic = state.get("user_topic", "")
    

    if len(queries) > 0 and topic:
        queries_str = "\n".join(queries)
        system_message = """You are a researcher that needs to decide what queries to 
        search on and which are duplicates or not relevant to the topic and can be discarded.
        User supplies topic and queries. You create queires that would return exhaustive results on the topic."""
        user_message = f"""I am interested in a deep dive in the following topic:

        <topic>{topic}</topic>

        Create up to {runtime.context.max_selected_queries} queries using the following queries as inspiration, 
        each on separate line. 
        
        Rewrite your new selected queries optimised for diverse and relevant search results.
        
        Discard all repetitve queries. Discard all queries if they do not match or won't be helpful 
        to research the topic above.
        
        <queries>
        {queries_str}
        </queries>

        Return the selected queries as a list.
        """
    else:
        raise ValueError("Queries or topic are empty. Aborting.")

    prompt = to_messages(user_message, system_message)

    result = llm_base.with_structured_output(QuerySelection).invoke(prompt)

    if not result.has_relevant_queries or not result.queries:
        raise ValueError("No feasible queries for the topic. Choose another topic or retry.")
        

    return {"selected_queries": result.queries}
    
    
async def tavily_searcher(state: ResearcherState, runtime: Runtime[ConfigParams]):
    
    """Search with Tavily, load pages via the farm, prefer farm text, fall back to Tavily raw."""
    
    selected_queries = state.get("selected_queries", [])
    if not selected_queries:
        raise ValueError("No selected queries. Something is wrong")

    search_results = await tavily_search_multiple(
        selected_queries, max_results=runtime.context.max_results, include_raw_content="text", topic="news"
    )

    flattened = [r for qr in search_results for r in qr["results"]]
    relevant = [d for d in flattened if d["score"] > runtime.context.doc_relevance_cutoff]
    if not relevant:
        raise ValueError("Not enough relevant articles found on this topic. Try something else?")

    deduped, seen = [], set()
    for doc in relevant:
        t = normalize_title(doc.get("title"))
        if not t or t not in seen:
            seen.add(t)
            deduped.append(doc)

    loader = ConsolidateDocs([d["url"] for d in deduped])
    loaded_docs = await loader.load_docs(crawler=True)
    farm_docs = {cd.url: cd for cd in loaded_docs}

    # # ADAPT: map url -> body html from whatever load_docs returns
    # farm_html = {d["url"]: d["content"] for d in loaded_docs}

    result_docs = []
    for doc in deduped:
        farm_text = farm_text_for(farm_docs.get(doc["url"]))
        tavily_text = doc.get("raw_content")

        if not is_bad(farm_text):
            raw, source = farm_text, "farm"
        else:
            raw, source = clean_text(doc.get("raw_content")), "tavily"

        meta = {k: v for k, v in doc.items() if k != "raw_content"}
        result_docs.append(meta | {"raw": raw, "raw_source": source})

    if not result_docs:
        raise ValueError("All relevant results were walled or empty.")

    return {"result_docs": result_docs}

def appraiser(state: ResearcherState, runtime: Runtime[ConfigParams]) -> Command[Literal["start_research", "graph_validator"]]:

    """ This checks if article is written eventually should go to feedback subgraph, but for now exits.
    If on the other hand there are additional questions and no article, inreases cycles and sends control
    to 'start_query_search'
    """
    article = state.get("final_article", "")
    additional_questions = state.get("additional_questions", [])
    cycles =  state.get("cycles", 0)
    
    if article: # article is written, nothing more to do here, end
        return Command(goto="graph_validator")
    else:
        if cycles == runtime.context.max_cycles - 1:
            raise ValueError("Maximum cycles reached and no article. Consider another topic.")

        if additional_questions:
            return Command(
                update = {"cycles": cycles + 1},
                goto = "start_research"
            )
            
        raise ValueError("No article and no additional queries - something is wrong.")

def start_research(state: ResearcherState):

    """ A target node that we can cycle back to. We cannot target START. Perform clean up here. """

    cycles =  state.get("cycles", 0)

    if cycles == 0:
        return {"cysles": 0}
    if cycles > 0:
        return {"queries": None}
    

# ===== notebook cell 26 =====
# The writer. This should be a subgraph with extended researcher

class WriterState(TypedDict):
    user_topic: str
    result_docs: Annotated[List[SearchResult], docs_reducer]
    article_plan: str
    reject_reason: str
    additional_questions: List[str]
    selected_queries: List[str]
    final_article: str

class ArticlePlan(BaseModel):
    has_enough_material: bool = Field(
        description="True only if the articles are enough for a detailed, well-referenced plan. If False, ask questions instead of forcing a plan."
    )
    plan: str = Field(default="", description="Detailed plan. Empty if has_enough_material is false.")
    questions: list[str] = Field(
        default_factory=list, max_length=3,
        description="1 to 3 questions for the researcher. Empty if has_enough_material is true.",
    )

class DocAnalysis(BaseModel):
    verdict: Literal['write', 'research'] = Field(description="The verdict of the analyser. Can be either 'write' or 'research'")
    questions: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="Up to 3 questions to ask the researcher in order to write the article",
    )

def write_check(state: WriterState, runtime: Runtime[ConfigParams]) -> Command[Literal["write", END]]:

    """ The node will receive a plan and will decide whether the documents gathered are enough
    If they are enough, it routes to the writer. If not he will ask questions and fall back to gathering material """

    topic = state.get("user_topic", "")
    result_docs = state.get("result_docs", [])
    plan = state.get("article_plan", "")

    if not plan:
        raise ValueError("There is no plan supplied.")

    formatted_articles = format_docs(result_docs)
    
    system_message = """You are an expert analyser. You task is to decide if you have enough documents to write an article
    according to the plan provided."""
    
    user_message = f"""Below you will find the plan and the articles. Cast your verdict as either 'write' or 'research'.

    If your verdict is 'research', deliver a list of questions to your researcher colleague.

    <plan>{plan}</plan>

    <articles>{formatted_articles}</articles>
    
    """

    prompt = to_messages(user_message, system_message)

    response = llm_base.with_structured_output(DocAnalysis).invoke(prompt)

    if response.verdict == 'write':
        return Command(goto='write')
    if response.verdict == 'research' and response.questions:
        return Command(
            update={"additional_questions": response.questions},
            goto=END
        )
    else:
        raise ValueError("Research requested, but no additional questions posed.")
    

    
        
    # should we filter them here, too, or just on the planning stage?

    

def analyser(state: WriterState) -> Command[Literal["write_check", "deep_researcher"]]:

    """ The node that will analyse the documents found and draft a plan """

    result_docs = state.get("result_docs", [])
    
    if not result_docs:
        raise ValueError("There are no downloaded docs.")
    
    formatted_material = format_docs(result_docs)
        
    # print("filtered", filtered_material)
        
    topic = state.get("user_topic", "")
    if not topic:
        raise ValueError("User topic is missing.")
        
    system_message = """You are an experienced article writer. You would be given a series of articles and a topic.
    Your job now is to decide whether you have all you need in order to produce a detailed plan for an article based
    on the material provided. You have two options - produce the plan or ask additional questions.

    When writing the plan think carefuly who would be interested in the topic. Deduce what would be the best approach
    for the article and write a concise plan. The article should never be dry or pure theory. Think about use cases
    and wider repercussions for the industry the article belongs to. Make sure the article fits within 2000 words.

    If you cannot produce a plan, supply a series of 1-3 additional questions to the researcher.

    Either provide a plan or a list of questions. Nothing else.
    """
    user_message = f"""Provide the plan for the following topic: {topic} based on the articles supplied. 
    Keep the plan under 600 words: per section give heading, purpose, target length and which sources to use. 
    Include the key figures, but don't write the section for the writer.
    Ensure that you include references to concrete articles in the plan. The plan should include clear instructions on
    structure and what the length and purpose of each section is.

    <articles>
    {formatted_material}
    <articles>
    """

    prompt = to_messages(user_message, system_message)

    response = llm.with_structured_output(ArticlePlan).invoke(prompt)

    # print(response)
    if response.has_enough_material and response.plan:
        return Command(update={"article_plan": response.plan, "additional_questions": []}, goto="write_check")
    if response.questions:
        return Command(update={"article_plan": "", "additional_questions": response.questions}, goto="deep_researcher")
    
    raise ValueError("No plan and no questions. Something is wrong here!")

    # return {"article_plan": response.plan, "additional_questions": response.questions}
    

    

# mock this. will write next
def deep_researcher(state: WriterState):
    
    """This node will perform additional research and add documents to the already collected article data."""

    
    additional_questions = state.get("additional_questions", [])
    additional_questions_str = "\n\n".join(additional_questions)
    if not additional_questions:
        raise ValueError("There are no additional questions to research. Exiting.")

    system_message = f""""You are a researcher who needs to convert questions to searchable queries.
    You provide queries that are time relevant about recent news - past month, nothing older. To help
    you format the queries propertly here is the date the questions have come in: {today}
    """
    user_message = f"""Here are the questions that have been asked by the article writer: {additional_questions_str}
    For each question write a relevant searchable query to be run through a search engine. Separate the queries by '::'. 
    Only return the queries separated by '::', no preamble or thought process."""
    prompt = to_messages(user_message, system_message)

    response = llm_base.invoke(prompt)

    queries = response.content.split("::")
    

    if not queries:
        raise ValueError(f"No queries were returned in {response.content}")
    
    return {"selected_queries": queries}
    
def write(state: WriterState, runtime: Runtime[ConfigParams]):

    """This node will have to leverage the plan and resources to create a first draft of the article."""

    plan = state.get("article_plan", "")
    result_docs = state.get("result_docs", [])

    formatted_docs = format_docs(result_docs)

    system_message = f"""You are an expert copy writer. You have an approved plan and source material for an article.
    The context documents have been verified to cover the plan well and you should be able to write a comprehensive article
    following the plan closely. Abide by the following rules:
    - Follow the tone of voice on previous article samples supplied.
    {runtime.context.instructions}
    """
    from pathlib import Path
    import random
    
    files = list(Path("./data/streameye_blog/").glob("*.md"))
        
    texts = {f.stem: f.read_text(encoding="utf-8") for f in files}
    picked = dict(random.sample(list(texts.items()), min(5, len(list(texts)))))
    
    formatted = "</article>\n\n<article>".join(f"# {k.replace('_', ' ')}\n{v}" for k, v in picked.items())
    all_formatted = "<article>"+formatted+"</article>"

    user_message = f"""Write the article, quoting sources for the plan:
    <plan>{plan}</plan>
    using the context provided in the following articles
    {formatted_docs}
    applying the tone of voice found in these sampled blog articles:
    {all_formatted}
    """

    prompt = to_messages(user_message, system_message)

    response = llm.invoke(prompt)

    return {"final_article": response.content}
    

# ===== notebook cell 29 =====
builder_writer = StateGraph(WriterState)  
builder_writer.add_node("analyser", analyser)  
builder_writer.add_node("write_check", write_check)
builder_writer.add_node("deep_researcher", deep_researcher)
builder_writer.add_node("additional_search", tavily_searcher)
builder_writer.add_node("write", write)
  
# Only edge needed: entry point into the first Command-routed node  
builder_writer.add_edge(START, "analyser")
builder_writer.add_edge("deep_researcher", "additional_search")
builder_writer.add_edge("additional_search", "analyser")
builder_writer.add_edge("write", END)
  
graph_writer = builder_writer.compile()

# ===== notebook cell 31 =====
# State
class ValidatorState(TypedDict):
    article_plan: str
    final_article: str
    feedback: str
    result_docs: List[str]
    feedback_cycles: int
    reached_max_feedbacks: bool

# ===== notebook cell 32 =====
# Nodes

def validator(state: ValidatorState, runtime: Runtime[ConfigParams]) -> Command[Literal["write_with_feedback", END]]:

    """The Validator will check the written article"""

    article = state.get("final_article", None)
    plan = state.get("article_plan", None)
    feedback_cycles = state.get("feedback_cycles", 0)

    if not article or not plan:
        raise ValueError("Both article and plan are required here!")
   
    system_message = f"""You are an article reviewer. Your job is to provide feedback if any to the article editors.
    You are supplied with a plan and clear set of instructions that the article writers were required to follow.
    You have to decide whether the article plan is implemented and istructions followed.
    """

    user_message = f"""Make sure the article is according to the plan and follows the instructions. If not, write concrete 
    feedback with list of amends. The feedback is to the article editors. Make it concise. If plan and instructions are
    completely satisfied, give the article a PASS grade by just replying '_PASS_', nothing else, no preamble.

    Either provide feedback or say '_PASS_'

    Here is the article plan:

    <article_plan>
    {plan}
    </article_plan>
    
    Below are additional instructions to validate:
    
    <instructions>
    {runtime.context.instructions}
    - List each claim with a missing link so the editor can add it.
    </instructions>

    Here is the article to review:

    <article>
    {article}
    </article>

    An exmaple feedback:

    - Section <section_title> does not comply with the plan. It is too ambiguous and vague. Correct it with greater focus on 
    <concrete_recommendation>
    - Claim <claim_quote> has no corresponding link to source material. Either find it in the sources you have or drop the claim
    - You have used '_' too frequently. Rework/ rephrase 3 occurences of the long dash to make your writing resemble human output more.
    """

    prompt = to_messages(user_message=user_message, system_message=system_message)

    response = llm.invoke(prompt)

    if '_PASS_' in response.content:
        return Command(
            goto=END
        )
    elif feedback_cycles == runtime.context.max_feedback_cycles:
        return Command(
            update={"reached_max_feedbacks": True},
            goto=END
        )
    else:
        return Command(
            update={"feedback": response.content, "feedback_cycles": feedback_cycles + 1},
            goto="write_with_feedback"
        )


def write_with_feedback(state: ValidatorState):

    """ This is the article editor. Possibly use bigger model here. Its job is to apply the feedback given and supply the 
    article again for validation """

    feedback = state.get("feedback", "")

    if not feedback:
        raise ValueError("There should be feedback if this is routed here.")
    

    article = state.get("final_article", None)
    plan = state.get("article_plan", None)
    result_docs = state.get("result_docs", [])

    formatted_docs = format_docs(result_docs)

    system_message = """You are a senior article editor. Your task is to receive an article from your colleague and corresponding feedback from
    reviewers and to apply it producing a corrected version of the article."""

    user_message = f"""Apply the following feedback to the article supplied by your teammate. Produced a new copy of the article
    
    Feedback as follows: 
    <feedback>
    {feedback}
    </feedback>

    Article to apply feedback to:
    <article>
    {article}
    </article>

    Article Plan for reference if the feedback refers to it:
    <article_plan>
    {plan}
    </article_plan>

    Context sources from researched documents. Only use the context you have, do not make up facts:
    <documents>
    {formatted_docs}
    </documents>
    """

    prompt = to_messages(user_message=user_message, system_message=system_message)

    response = llm.invoke(prompt)

    return {"final_article": response.content}

    
    

# ===== notebook cell 33 =====
builder_validator = StateGraph(ValidatorState, context_schema=ConfigParams)

builder_validator.add_node("validator", validator)
builder_validator.add_node("write_with_feedback", write_with_feedback)

builder_validator.add_edge(START, "validator")
builder_validator.add_edge("write_with_feedback", "validator")

graph_validator = builder_validator.compile()

# ===== notebook cell 39 =====
# Add nodes and edges 
builder = StateGraph(ResearcherState, context_schema=ConfigParams)

builder.add_node("start_research", start_research)
builder.add_node("series_queries", series_queries)
builder.add_node("query_select", query_select)
builder.add_node("tavily_searcher", tavily_searcher)
builder.add_node("writer_graph", graph_writer)
builder.add_node("appraiser", appraiser)
builder.add_node("graph_validator", graph_validator)

builder.add_edge(START, "start_research")
builder.add_conditional_edges("start_research", start_query_search, ["series_queries"])
builder.add_edge("series_queries", "query_select")
builder.add_edge("query_select", "tavily_searcher")
builder.add_edge("tavily_searcher", "writer_graph")
builder.add_edge("writer_graph", "appraiser")


graph = builder.compile(checkpointer=memory).with_config(run_name="Research Topic")

# View
display(Image(graph.get_graph(xray=True).draw_mermaid_png()))
