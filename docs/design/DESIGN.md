# Chromeye X · Blog Agent — UI design (Phase 1)

First design draft, approved as a starting point on 2026-12-07. Light mode only.

- **Live canvas (source of truth for visuals):** https://claude.ai/artifact/4RhPufNFcfPp8WitPpzcZ3
- **Wireframe (layout intent only):** Penpot file "The Inhouse Blog Writer", page `main-list`
- **Mockup sources:** `docs/design/mockups/*.dc.html`. These are design-canvas files: plain HTML with inline styles plus a small template syntax (`<x-dc>`, `<sc-for>`, `{{holes}}`, a `DCLogic` class). They need the canvas runtime (`support.js`) to render, so don't open them in a browser or port them verbatim. Use them as the reference for exact markup, spacing, colours and copy. Build the real UI in the chosen stack.

## Brand

- Product name: **Chromeye X** / subheading **Blog Agent**. X = eXperimental / eXploration. Chromeye X is the AI-products offshoot of Chromeye.
- Wordmark is typed, no logotype: "Chromeye" in ink + "X" in brand orange, Space Grotesk Bold, letter-spacing -0.02 to -0.03em. Subheading in Source Sans 3 SemiBold, uppercase, letter-spacing 0.12em (nav) to 0.32em (large lockup), muted grey.
- Standalone mark: a bold "X" on a rounded square (orange tile with white X, or ink tile with orange X). Used for favicon, app icon and the agent avatar. Corner radius ≈ 21% of the tile size.
- Not final. The product is internal for now and may go open source under Chromeye X later.

## Tokens

| Token | Value | Use |
|---|---|---|
| `color.brand` | `#FF5A36` | X mark, current-stage bar, accents. **Not for text on white or as a background behind white text** (3.1:1) |
| `color.action` | `#D93D17` | Primary buttons (white text, 4.5:1) |
| `color.action.tint` | `#FFF1ED` (border `#FFD2C5`, text `#A12C0E`) | Active nav item, user chat bubbles, in-progress badge |
| `color.link` | `#0077A6` (hover `#005A7E`) | Links, article titles in lists, "Plan"/"Agent" labels |
| `color.info.tint` | `#E6F3F9` (text `#005A7E`) | Running/researching badge, agent "working…" bubble |
| `color.success.tint` | `#E7F5EC` (border `#B9E0C6`, text `#1C6B3A`) | Completed badge and banner |
| `color.warning.tint` | `#FFF6DB` / `#FFFBEE` (border `#F2D98A`, text `#7A5400`) | Needs-input badge, failure banner, validator feedback box |
| `color.ink` | `#1E242B` | Body text, dark lockup background, completed-stage bar |
| `color.text.muted` | `#5A6573` | Secondary text (5.9:1 on white) |
| `color.text.body2` | `#3E4752` | Long-form secondary text |
| `color.bg` | `#F7F8FA` | App background |
| `color.surface` | `#FFFFFF` | Panels, cards, nav |
| `color.surface.subtle` | `#F1F3F5` / `#EEF0F3` | Agent chat bubbles, placeholders, Phase 2 tag |
| `color.border` | `#E3E6EA` | Panel and card borders, dividers, upcoming-stage bar |
| `color.border.input` | `#C9CED4` | Inputs, selects, secondary buttons |
| `color.decor` | `#B1B2B5` | Dashed placeholder borders, disabled outlines only |

Type:
- Headings and wordmark: **Space Grotesk** 500/700. Page H1 36px with a trailing period ("Articles.", "Settings."), matching Chromeye's short declarative headline tone. Panel H1 24px, section H2 18–22px.
- Body and UI: **Source Sans 3** 400/600/700 (the wireframe used Source Sans). Body 15–17px, labels 13px SemiBold muted, chat role labels 12px Bold uppercase.
- Both from Google Fonts.

Shape and spacing: radius 8px for controls, 10–12px for panels and cards, 999px for badges and pills. Minimum touch target 44px (40px for inline chat actions). Page padding 32–48px, panel padding 20–28px, gaps 8 / 12 / 16 / 24px.

Icons: inline stroke SVG, 1.6–2px stroke, `currentColor`. No emoji.

## Layout shell (every screen)

- Left nav, 220–260px, white, right border: wordmark (links home) → **Start Article** (primary) → **Start Research** (disabled, dashed, "PHASE 2" tag) → nav links **Articles**, **Settings** (active item uses `action.tint`) → footer "Internal tool · a Chromeye X experiment".
- Content area fluid. On narrow screens the nav stacks above the content (flex-wrap), so there's no fixed sidebar height.
- **Budget banner** (Plan 4a) at the top of the content area, every screen, from `GET /api/budget`: nothing below 80% or with no cap; at 80% a `warning` banner "80% of this month's budget used ($41.30 of $50.00)."; at the cap an `action.tint` banner (no error colour exists) "Monthly budget reached. Articles using cloud models are paused until next month; local-model articles still work." At the cap, for an article with a paid model, Start, Reply/Submit, the option buttons (except Cancel) and Retry are disabled with the note "Monthly budget reached. Articles using only local models still work."

## Screens

### Home — Articles (`Main.dc.html`)
- Header image placeholder (~1100×160), to be filled with the user's image.
- H1 "Articles." + "One shared pool. Everyone sees every article." Counters as pills: total, in progress.
- Filter (search: title, author, company) + Sort select (date latest/oldest, title A–Z/Z–A).
- Article rows, newest first: title (link colour), meta line `date · author · words · company`, status badge:
  - Completed (success), Waiting: approve plan (action tint), Researching topic… (info), Needs input: <stage> (warning), plus Failed at <stage> and Cancelled (not drawn yet: use warning/neutral).
  - An article that has finished before (`completed_at` set) and is editing, failed or needs input offers **Keep previous version**, not Cancel; Delete stays.
- A row opens Article View if completed, otherwise the New Article screen for that run.

### New Article (`NewArticle-*.dc.html`) — one screen, several states
Two columns: **Progress Panel** (main) and a right column with the **article form** (title/topic, company select Chromeye/Streameye, author) and the **chat**.

Progress Panel header: article title, started/paused/completed timestamp, and a **stage bar** with the six stages from CLAUDE.md: Researching topic · Approve plan · Writing the article · Feeding back (agent) · Feedback by agent · Finished article. Done = ink bar, current = brand bar + bold label, upcoming = border grey. Show "round N" when research loops.

Chat: agent messages left (subtle grey bubble, blue "AGENT" label), user messages right (action-tint bubble, name label). The reply textarea + send button sit at the bottom of the chat column. HITL options are buttons inside the agent's message, and free text is always allowed too. The chat history is kept per article and passed to the writer.

States drawn:
1. **Approve plan** (`NewArticle-Plan`): plan rendered from Markdown with "Draft N · X sources · target N words". Chat buttons: **Approve plan**, **Cancel article**. Feedback is typed in the reply box and regenerates the plan.
2. **Recoverable failure** (`NewArticle-Failure`): warning banner in the Progress Panel explaining what happened (e.g. 1 of 14 results above cutoff 0.50), the queries used, the best results with scores. Chat buttons: **Change topic and retry** (emphasised), **Retry the same search**, **Lower the relevance cutoff and retry**, **Cancel article**. The same pattern is used for every recoverable failure in CLAUDE.md, each with its own option set.
3. **Completed** (`NewArticle-Completed`): success banner ("Completed · N words · validator stopped after 2 of 2 feedback cycles") + "Open in Article View" link, collapsed approved plan, **Last validator feedback (not applied)** box when max cycles was hit, then the finished article. The chat says it's completed and invites more feedback, which triggers write_with_feedback → validator.

Not drawn yet, same layout: Researching (live stage + sources found so far), Writing, the validator empty-output HITL (buttons: Retry without thinking / I'll write the feedback / Finish as is, with the last draft and feedback shown below the plan), Failed at <stage> with **Retry from last checkpoint**.

### Article View (`ArticleView.dc.html`)
- "← All articles", **Download .md**, **Edit article** (toggle, pressed when the chat is open).
- Cover image placeholder (~900×220), status badge (e.g. "Editing · round 1"), H1 title, meta line, article body rendered from Markdown.
- Edit chat on the right (closable). The agent opens with "completed, tell me what to change". While the agent works, its bubble shows a spinner with "Revising… then validator check (cycle 1 of 2)". When done, the article is marked completed again.

### Settings (`Settings.dc.html`)
Shared for the whole office, applies to new runs.
- Models: Thinking model (planning, writing, validating), Non-thinking/fast model (queries, selection, routing). Default for both: Qwen 3.8 27B 4-bit on the local RTX 4090. Cloud options to come.
- Article: word target (default 2 000).
- Research and review (maps to `ConfigParams`): relevance cutoff, max research rounds, max validator feedback cycles, search results per query. The numbers in the mockup are placeholders: take the real defaults from `ConfigParams`.
- Save / Reset to defaults.
- Monthly budget (read-only card above Spend): "$41.30 of $50.00 this month" and "Set by the administrator (MONTHLY_SPEND_CAP_USD)", or "No monthly cap set".

### Logo mockup (`Logo.dc.html`)
Light and dark lockups, the X mark at 112/56/32/16px, and the palette swatches.

## Accessibility baseline
Text contrast ≥ 4.5:1 (all tokens above are checked against white and `#F7F8FA`). Use real `<button>`, `<a>`, `<label>` + inputs. Icon-only buttons need `aria-label`. Status isn't shown by colour alone: badges always carry text.
