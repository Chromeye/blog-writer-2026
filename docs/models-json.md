# `models.json`: field guide

`models.json` lists the models the Blog Agent can use. Settings shows them in two dropdowns: **thinking model** (analyser, writer, validator; the writer runs with thinking off) and **fast model** (query generation, query selection, reply routing).

- Location: the path in `MODELS_FILE` (`.env`). The file itself is git-ignored; `deploy/models.example.json` is the committed template.
- Read once at startup. To add, change or remove a model, edit the file and restart (or rebuild) the app. Models can't be added at runtime.
- Any string value may contain `${VAR}`; it is replaced with that environment variable from `.env`. Use it for URLs. Keys never go in this file: name the variable in `api_key_env` instead.
- Unknown fields are an error, and so are missing `${VAR}`s and missing keys of enabled models. The app refuses to start and names the problem.

## Add a model

1. Open `deploy/models.json` and copy an entry like the one you want (local server, OpenAI, Claude API or Bedrock; `deploy/models.example.json` has one of each).
2. Give it a new `id` and `label`, set `model` to the provider's model name, and for a cloud model set the two prices.
3. Put its key in `.env` under the name given in `api_key_env`.
4. Restart the api: `deploy/compose.sh up -d api` (or restart `uvicorn` in development). If something is wrong, the api refuses to start and its log names the problem: `deploy/compose.sh logs api`.

The model then appears in Settings. To hide one, set `"enabled": false`. Don't delete or rename a model that articles were created with: those articles can't run again without it.

## Shape

```json
{
  "models": [
    { "id": "...", "label": "...", "provider": "...", "model": "...", ... },
    ...
  ]
}
```

The order matters: when nothing is chosen in Settings, each dropdown defaults to the first `local` model listed for it (or the first model listed for it if none is local).

## Fields

| Field | Type | Required | Default | Possible values | Notes |
|---|---|---|---|---|---|
| `id` | string | yes | | any unique string, e.g. `local-qwen` | Stored in Settings and on each article's run. Don't rename an `id` that's in use. |
| `label` | string | yes | | free text | Shown in the Settings dropdowns. Say where it runs, e.g. `Qwen 3.8 27B · local GPU`. |
| `provider` | string | yes | | `openai_compatible`, `anthropic` | `openai_compatible`: any local OpenAI-compatible server (llama.cpp / llama-swap, vLLM, Ollama, LM Studio, ...) or OpenAI itself. `anthropic`: Claude through the Anthropic SDK. |
| `model` | string | yes | | the model name the server expects | Local servers: the name the server lists (e.g. `Qwen3.8-27B-AWQ-INT4`). OpenAI: the OpenAI model id. Claude API: e.g. `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`. Bedrock: a cross-region inference profile id, e.g. `global.anthropic.claude-opus-5-5` (routes worldwide) or a geography profile such as `us.anthropic.claude-opus-5-5` (stays in that geography). The bare `anthropic.claude-opus-5-5` id is rejected (no on-demand throughput). |
| `base_url` | string | `openai_compatible`: yes. `anthropic`: no | none | a URL ending in `/v1` for OpenAI-compatible servers | Usually `${LOCAL_LLM_URL}`. OpenAI: `https://api.openai.com/v1`. Leave out for Claude unless you go through a proxy. |
| `platform` | string | no | `api` | `api`, `bedrock` | `anthropic` only. `api` = the Claude API with an API key. `bedrock` = Claude on AWS Bedrock through the Bedrock runtime endpoint (Messages API via InvokeModel): authenticates with the Bedrock API key named in `api_key_env` (normally `AWS_BEARER_TOKEN_BEDROCK`). Without `api_key_env` it uses the default AWS credential chain instead (`AWS_BEARER_TOKEN_BEDROCK`, `AWS_PROFILE` with an AWS CLI login, or access keys); that suits a dev machine, not a container. |
| `aws_region` | string | with `platform: bedrock` | none | an AWS region, e.g. `us-east-1` | `anthropic` + `bedrock` only. The region whose runtime endpoint receives the calls; the inference profile in `model` must be available there. |
| `api_key_env` | string | no | none | the **name** of an env var, e.g. `LOCAL_LLM_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `AWS_BEARER_TOKEN_BEDROCK` | If set, that variable must exist in `.env` when the model is enabled. Leave out for local servers without a key. |
| `local` | boolean | no | `false` | `true`, `false` | `true` = runs on your own hardware. Used for the default choice and the "may cause model reloads on the GPU" note. Cloud models are marked as such in Settings, because choosing one sends sources and drafts to that provider. |
| `use_for` | list | no | `["thinking", "fast"]` | any of `thinking`, `fast` | Which dropdowns list this model. |
| `enabled` | boolean | no | `true` | `true`, `false` | `false` hides the model and skips its checks (its key doesn't need to be set). |
| `thinking_control` | string | no | `none` | `chat_template_kwargs`, `reasoning_effort`, `anthropic_effort`, `none` | How "thinking on / off" is sent. See the table below. |
| `effort_thinking` | string | no | `medium` | `low`, `medium`, `high`, `xhigh`, `max` | Effort used when thinking is on. Only for `reasoning_effort` and `anthropic_effort`. Claude accepts all five; OpenAI models usually accept `low`, `medium`, `high` (check the model). |
| `effort_fast` | string | no | `low` | same as above | Effort used when thinking is off. |
| `price_in_per_mtok` | number | cloud models (`local: false`): yes | none | `>= 0`, USD per million input tokens | Used for the per-article cost. Take it from the provider's pricing page. Leave out for `local: true` (cost 0). |
| `price_out_per_mtok` | number | cloud models: yes | none | `>= 0`, USD per million output tokens | As above, for output tokens (thinking tokens count as output). |
| `max_tokens_thinking` | integer | no | `30000` | positive integer | Output limit when thinking is on (thinking counts against it on local models). |
| `max_tokens_fast` | integer | no | `10000` | positive integer | Output limit when thinking is off. |
| `max_tokens_field` | string | no | `max_tokens` | `max_tokens`, `max_completion_tokens` | `openai_compatible` only. The request field that carries the output limit. Local servers (vLLM, llama.cpp, Ollama, LM Studio) want `max_tokens`. **OpenAI needs `max_completion_tokens`**: its newer models answer 400 "Unsupported parameter: 'max_tokens'". Ignored for Claude. |
| `timeout_s` | number | no | `1800` | seconds | One call's time limit. Local long-form writing can take many minutes. |
| `temperature_thinking` | number | no | server default | usually `0`–`2` | `openai_compatible` only. Ignored for Claude (current Claude models reject it). |
| `temperature_fast` | number | no | server default | usually `0`–`2` | As above. |

### `thinking_control` values

| Value | Thinking on | Thinking off | Use with | Allowed `provider` |
|---|---|---|---|---|
| `chat_template_kwargs` | `enable_thinking: true` | `enable_thinking: false` | llama.cpp / llama-swap, vLLM, SGLang serving Qwen-style models | `openai_compatible` |
| `reasoning_effort` | `reasoning_effort = effort_thinking` | `reasoning_effort = effort_fast` | OpenAI reasoning models; servers that copy that field | `openai_compatible` |
| `anthropic_effort` | adaptive thinking, effort `effort_thinking` | adaptive thinking, effort `effort_fast` (current Claude models can't turn thinking fully off) | Claude | `anthropic` |
| `none` | nothing sent | nothing sent | models with one mode; servers without a switch | both |

For Ollama and LM Studio, which value works depends on the server version and the model; try `chat_template_kwargs` first, then `none`.

## Prices and cost

The cost of one call is `(input_tokens * price_in_per_mtok + output_tokens * price_out_per_mtok) / 1,000,000` USD. Local models have no prices and cost 0. For Claude, cache tokens (not used today) count as input.

The prices in `deploy/models.example.json` are unverified starting points as of 2026-12, not authoritative. The owner must check them against the provider's pricing page (and, for Bedrock, the on-demand price for your region) before relying on the cost figures.

## Rules checked at startup

- `id` must be unique.
- `openai_compatible` needs `base_url` and can't use `anthropic_effort`.
- `anthropic` can only use `anthropic_effort` or `none`.
- `platform: bedrock` needs `aws_region`.
- A model with `local: false` needs both `price_in_per_mtok` and `price_out_per_mtok`.
- Every `${VAR}` and every `api_key_env` of an enabled model must be set in `.env`.

## Example

`deploy/models.example.json` (copy to the path in `MODELS_FILE` and edit):

```json
{
  "models": [
    {
      "id": "local-qwen",
      "label": "Qwen 3.8 27B 4-bit · local GPU",
      "provider": "openai_compatible",
      "base_url": "${LOCAL_LLM_URL}",
      "model": "Qwen3.8-27B-AWQ-INT4",
      "api_key_env": "LOCAL_LLM_KEY",
      "local": true,
      "thinking_control": "chat_template_kwargs",
      "max_tokens_thinking": 30000,
      "max_tokens_fast": 10000,
      "timeout_s": 1800
    },
    {
      "id": "openai",
      "label": "OpenAI · cloud",
      "enabled": false,
      "provider": "openai_compatible",
      "base_url": "https://api.openai.com/v1",
      "model": "<model id>",
      "api_key_env": "OPENAI_API_KEY",
      "thinking_control": "reasoning_effort",
      "max_tokens_field": "max_completion_tokens"
    },
    {
      "id": "claude",
      "label": "Claude Opus 5.5 · cloud",
      "enabled": false,
      "provider": "anthropic",
      "model": "claude-opus-5-5",
      "api_key_env": "ANTHROPIC_API_KEY",
      "thinking_control": "anthropic_effort",
      "effort_thinking": "high",
      "effort_fast": "low"
    },
    {
      "id": "claude-bedrock",
      "label": "Claude Opus 5.5 · Bedrock",
      "enabled": false,
      "provider": "anthropic",
      "platform": "bedrock",
      "aws_region": "us-east-1",
      "api_key_env": "AWS_BEARER_TOKEN_BEDROCK",
      "model": "global.anthropic.claude-opus-5-5",
      "thinking_control": "anthropic_effort",
      "effort_thinking": "high",
      "effort_fast": "low"
    }
  ]
}
```
