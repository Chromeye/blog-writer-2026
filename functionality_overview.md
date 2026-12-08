# Overview of Functionalities in The Blog Writer

This document will provide an overview of functionalities that we will deliver in the blog writer.

## Phase 1

- Single pool of articles and jobs
- Multi-user, but no accounts. All users see currently create articles
- List of current articles
- Start new article button, which asks for topic
- Ask human to confirm plan by the agent
- Some raises should be replaced by asking for directions from the human operator.

### When to involve the human operator

The whole interaction should be in a chat window where human and agent. The message history will be kept until the article is written and can provide further context to the writer.

- Ask user if searches do not yield results of more than the breakpoint. The user decides whether to retry or change the topic. Router model should decide based on the human input
- Plan ask for feedback or confirm the agent plan
- Article - ask for feedback or confirm the article

### Things for Fix

There have been some lingering issues with the current set up. The models go over board with thinking and return empty responses.

The model spends the whole max_tokens=20000 thinking through a very detailed plan and stops with finish_reason="length" before writing anything. content comes back as "".

final_article = "" and additional_questions = [], so appraiser raises the error you saw.

### The UI

- List of Articles
- New Article opens a chat window for the feedback from the user
- Once a graph starts executing, current node/ stages of the process should be reported in a progress snippet in the UI. 

Wireframe and design to be provided

## Phase 2

TBD

initially potentially provide more options for research, instead of waiting from the user - the agent can do some initial research for current topics in the industry and propose a topic for the article.