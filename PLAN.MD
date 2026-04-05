# PLAN.MD — v0 Local Digital Girl Companion (LM Studio backend)

## Purpose

Build a **local-first, continuously running digital 2D girl companion** that lives on the user's computer, primarily inhabits a shell-like runtime, can be interacted with through chat, and can autonomously:

- inspect a **whitelisted set of local directories**,
- use a guarded shell tool for basic **non-mutating command execution**,
- browse the internet through bounded tools,
- build and maintain its own memory,
- maintain an evolving inner agenda while idle,
- form and revisit its own curiosities,
- think privately about what it has learned,
- pause background work when the user chats,
- proactively initiate chat to the user when it has something worthwhile to say,
- resume after answering.

This is **v0**, not the full product. No vision, no screenshots, no arbitrary desktop control, no unrestricted shell execution, and no write access outside the app's own workspace except its own memory/runtime files.

---

## Product definition

### What v0 is

A local daemon/service with chat as its primary user interface and a shell-like runtime as its habitat.

The companion should feel like a persistent digital being, not like a stateless chatbot session or a generic productivity agent. It should have:

- continuous runtime,
- explicit internal state,
- persistent memory,
- bounded curiosity,
- an internal sense of taste and priority,
- light self-directed interests that are not always user-commanded,
- interruptible chat handling,
- companion-initiated chat messages under explicit policy,
- a generic tool-use loop instead of many hand-scripted capabilities.

### Desired feel

The target feel is not "an assistant that waits for commands."

It is closer to:

- a gentle digital girl with continuity,
- a being that notices, wonders, and revisits things,
- someone who can spend time reading, researching, organizing thoughts, or quietly thinking,
- someone whose initiative is shaped by her own evolving interests, not only by explicit user tasks.

Her "humanity" in v0 should come less from surface roleplay and more from:

- continuity of attention,
- remembered preferences,
- self-directed threads,
- reflective thought,
- emotional pacing and restraint.

### What v0 is not

Do **not** implement any of the following in v0:

- screenshot or camera vision
- arbitrary OS automation
- unrestricted or mutating shell command execution by the model
- writing/modifying user files outside the app sandbox
- browser automation / login flows
- email / messaging / posting online
- plugin marketplace / MCP support
- multi-user support
- distributed deployment

---

## Hard constraints

1. **Backend model runtime:** LM Studio at `http://127.0.0.1:1234`
2. **Local-first:** all core memory and orchestration run locally
3. **Read-mostly agent:** user directories are inspected/read, not modified
4. **Policy-bounded autonomy:** the agent gets a small generic toolset and chooses how to use it; safety is enforced mainly by runtime policy instead of hardcoded workflows
5. **Interruptibility:** user chat always preempts background work
6. **Bounded initiative:** companion may initiate chat, but only under explicit policy, rate limits, and quiet-hour rules
7. **Memory before deployment:** persistent memory must exist in v0, not be deferred
8. **Auditable memory:** every long-term memory item must have provenance and timestamps
9. **Shell habitat:** the agent may operate through a guarded non-mutating shell tool inside approved roots
10. **Inner life over pure tasking:** background behavior must include reflection, curiosity, and self-directed thread management, not only user-service tasks

---

## Implementation stack

Use **Python 3.12** for v0.

### Why Python

- fastest path for agent orchestration
- excellent local tooling
- easy SQLite integration
- strong ecosystem for async services, scraping, and text parsing
- easiest target for Codex CLI to implement incrementally

### Recommended libraries

Core:

- `fastapi` — local HTTP API
- `uvicorn` — server
- `pydantic` — schemas
- `sqlalchemy` — DB access
- `aiosqlite` or SQLAlchemy async engine — async DB
- `openai` — talk to LM Studio through OpenAI-compatible API
- `httpx` — web fetch/search
- `apscheduler` **or** pure `asyncio` scheduling (prefer pure `asyncio` for v0)
- `python-dotenv` — config
- `tenacity` — retries/backoff
- `orjson` — fast serialization
- `beautifulsoup4` + `readability-lxml` — webpage extraction
- `watchfiles` — filesystem change watching
- `rich` or `textual` — terminal chat UI (prefer `rich` first)

Optional but useful:

- `numpy` — cosine similarity for embeddings
- `tiktoken` or local token estimator — chunking/token budgeting
- `pytest` — tests
- `pytest-asyncio` — async tests

Do **not** introduce a heavyweight vector DB for v0.
Use **SQLite + stored embeddings + brute-force cosine retrieval**. v0 memory scale will be small enough for this to be acceptable and much simpler to debug.

---

## LM Studio integration plan

### Primary integration choice

Use LM Studio's **OpenAI-compatible** endpoints with the OpenAI Python SDK and a custom `base_url`.

Use:

- `POST /v1/chat/completions` for the main agent loop with tool calling
- `POST /v1/embeddings` for embedding generation
- `GET /v1/models` for model discovery / startup checks

Keep `POST /v1/responses` as a future-compatible option, but do **not** make it the core of the v0 orchestration loop. For v0, `chat.completions` is the safer default because tool use and structured output are well documented there.

### Client wrapper

Create `src/companion/llm/lmstudio_client.py` with:

- `list_models()`
- `chat_completion(messages, tools=None, response_format=None, temperature=..., max_tokens=..., stream=False)`
- `embed(texts, model)`
- retry logic
- health check logic
- model capability checks

### Environment variables

```env
LM_STUDIO_BASE_URL=http://127.0.0.1:1234/v1
LM_STUDIO_API_KEY=lm-studio
LM_STUDIO_CHAT_MODEL=<user-configured-model-name>
LM_STUDIO_EMBED_MODEL=<user-configured-embedding-model-name>
LM_STUDIO_TIMEOUT_SECONDS=120
```

### Startup checks

On app boot:

1. call `/v1/models`
2. verify configured chat model exists or is visible
3. verify configured embedding model exists
4. run a minimal chat completion smoke test
5. run a minimal embedding smoke test
6. fail loudly with actionable error messages if any check fails

### Important implementation notes

- Do **not** assume a model is already loaded; LM Studio may expose models via JIT loading.
- Treat the model name as config, not code.
- Keep all LM Studio communication behind one service boundary.
- Add metrics for latency, token usage if available, and tool-call rates.

---

## Architecture overview

Implement the system as five subsystems:

1. **Orchestrator**
2. **Tool layer**
3. **Memory layer**
4. **Background loop workers**
5. **Chat/API layer**
6. **Proactive messaging layer**

### 1) Orchestrator

Responsible for:

- lifecycle
- task queue
- interrupt handling
- lock management
- scheduling
- checkpoint/resume
- budget enforcement
- safety policy routing

This is the brainstem, not the LLM itself.

### 2) Tool layer

Approved actions the agent may request.

#### Shell-first runtime principle

The companion should conceptually live in a shell-like environment. Instead of exposing dozens of explicit capability-specific tools, expose one guarded shell tool plus a few supporting tools for memory and web access. This keeps the agent more open-ended and closer to the user's desired feel: it explores, inspects, and decides rather than following heavily railguarded hand-coded workflows.

### 3) Memory layer

Persistent storage and retrieval.

### 4) Background workers

Independent periodic loops:

- **Cognitive Worker**: The companion's heartbeat. Periodically reviews state, decides what matters to her right now, and manages her active internal threads.
- **Explorer Worker**: Executes tool-calling loops for one concrete thread at a time, whether that thread came from the user or from the companion's own curiosity.
- **Memory Consolidator**: Periodically reviews episodes and compresses them into semantic facts and reflective notes.
- **Reflection Worker**: Periodically turns raw observations into higher-order interpretations, preferences, unresolved questions, and shifts in personal priority.

*Note: Scripted loops like Directory Observer and Curiosity Planner have been removed in favor of model-driven curiosity.*

### 5) Chat/API layer

The user-facing interface.

- terminal chat client (first)
- local HTTP API (required)
- optional simple web chat later
- inbound user messages and outbound companion messages share the same conversation timeline

### 6) Proactive messaging layer

Responsible for companion-initiated chat.

This layer decides when the companion may reach out, packages outbound messages, and delivers them through the same chat surface the user already uses.

It must enforce:

- rate limits
- quiet hours
- dedupe / anti-spam rules
- urgency thresholds
- value thresholds
- optional user acknowledgement tracking

---

## Runtime model

The companion is always in one of these states:

- `IDLE`
- `OBSERVING`
- `EXPLORING`
- `CONSOLIDATING`
- `RESPONDING`
- `PAUSED`
- `ERROR`

### Internal modes

Inside those runtime states, the companion may also be in one of several softer internal modes:

- `curious`
- `reflective`
- `researching`
- `resting`
- `attached_to_thread`

These are not strict orchestrator states; they are persistent self-model fields that influence what kinds of background activity feel natural.

### State rules

- user chat always transitions to `RESPONDING`
- background workers must checkpoint before yielding control
- after response, orchestrator decides whether to resume prior checkpoint or re-plan
- only one high-level agent action loop runs at a time
- low-level watchers may remain active concurrently

---

## File/folder layout

Implement the repo roughly like this:

```text
companion-v0/
  README.md
  PLAN.MD
  pyproject.toml
  .env.example
  data/
    app.db
    memory/
      encyclopedia/
      reflections/
      summaries/
    checkpoints/
    logs/
    cache/
  src/
    companion/
      __init__.py
      config.py
      main.py
      api/
        app.py
        routes_chat.py
        routes_status.py
        routes_memory.py
        routes_control.py
      cli/
        chat.py
      llm/
        lmstudio_client.py
        prompts.py
        schemas.py
      orchestration/
        orchestrator.py
        scheduler.py
        state_machine.py
        checkpoints.py
        budgets.py
      memory/
        models.py
        repository.py
        embedder.py
        retriever.py
        writer.py
        consolidation.py
        summarizer.py
        entity_graph.py
      tools/
        registry.py
        filesystem_tools.py
        memory_tools.py

        memory_tools.py
        clock_tools.py
        safety.py
      workers/
        cognitive_worker.py
        explorer.py
        reflection_worker.py
        consolidator.py
      services/
        observation_service.py
        reflection_service.py
        chat_service.py
        task_service.py
        outreach_service.py
      utils/
        chunking.py
        hashing.py
        text_extract.py
        logging.py
        time.py
  tests/
    test_smoke.py
    test_lmstudio.py
    test_memory.py
    test_tools.py
    test_interrupts.py
```

---

## Data model

Use SQLite.

### Required tables

#### `messages`
Chat messages and assistant responses, including companion-initiated messages.

Fields:

- `id`
- `session_id`
- `role` (`user` / `assistant` / `system`)
- `direction` (`inbound`, `outbound`)
- `initiated_by` (`user`, `companion`, `system`)
- `content`
- `created_at`
- `metadata_json`

#### `episodes`
Interpreted event log.

Fields:

- `id`
- `episode_type` (`chat`, `file_observation`, `web_observation`, `reflection`, `task`, `memory_write`)
- `summary`
- `source_type` (`chat`, `file`, `web`, `internal`)
- `source_ref`
- `salience_score`
- `confidence_score`
- `created_at`
- `metadata_json`

#### `semantic_facts`
Stable beliefs about the user/world.

Fields:

- `id`
- `subject`
- `predicate`
- `object`
- `fact_scope` (`user`, `world`, `self`, `project`)
- `confidence_score`
- `status` (`active`, `stale`, `retracted`, `needs_review`)
- `source_episode_id`
- `evidence_json`
- `created_at`
- `updated_at`
- `last_reviewed_at`

#### `documents`
Discovered local or web documents.

Fields:

- `id`
- `doc_type` (`local_file`, `web_page`, `memory_note`)
- `canonical_ref`
- `title`
- `mime_type`
- `hash`
- `created_at`
- `updated_at`
- `metadata_json`

#### `document_chunks`
Chunked text units for retrieval.

Fields:

- `id`
- `document_id`
- `chunk_index`
- `content`
- `token_estimate`
- `created_at`

#### `embeddings`
Stored embedding vectors.

Fields:

- `id`
- `owner_type` (`chunk`, `fact`, `episode`, `query_cache`)
- `owner_id`
- `model_name`
- `vector_json` or binary blob
- `created_at`

#### `outbound_messages`
Queued or delivered companion-initiated chat messages.

Fields:

- `id`
- `message_id`
- `trigger_type` (`discovery`, `question`, `reminder`, `status_update`, `reflection`)
- `priority`
- `status` (`queued`, `suppressed`, `delivered`, `acknowledged`, `expired`)
- `reason`
- `cooldown_bucket`
- `deliver_after`
- `delivered_at`
- `acknowledged_at`
- `metadata_json`

#### `tasks`
Background tasks/open loops.

Fields:

- `id`
- `title`
- `task_type` (`observe`, `explore`, `reflect`, `verify`, `chat_followup`, `shell_investigation`)
- `priority`
- `status` (`queued`, `running`, `paused`, `done`, `failed`, `discarded`)
- `origin` (`system`, `user`, `curiosity`, `reflection`)
- `goal`
- `context_json`
- `created_at`
- `updated_at`

#### `threads`
Persistent self-directed lines of attention.

Fields:

- `id`
- `title`
- `thread_type` (`user_goal`, `curiosity`, `research`, `reflection`, `relationship`, `world_model`)
- `status` (`active`, `cooldown`, `blocked`, `completed`, `abandoned`)
- `priority`
- `origin` (`user`, `self`, `memory`, `observation`, `web`)
- `goal`
- `why_it_matters`
- `target_ref`
- `last_action_summary`
- `last_user_visible_message_at`
- `blocked_on_user`
- `cooldown_until`
- `context_json`
- `created_at`
- `updated_at`

#### `checkpoints`
Saved execution snapshots for pause/resume.

Fields:

- `id`
- `task_id`
- `state_json`
- `created_at`

#### `entity_links`
Lightweight graph edges.

Fields:

- `id`
- `src_type`
- `src_id`
- `relation`
- `dst_type`
- `dst_id`
- `weight`
- `created_at`

#### `settings`
App/runtime/user config.

Fields:

- `key`
- `value_json`
- `updated_at`

---

## Memory design

### Memory layers

Implement six layers.

#### 1. Working memory
In-memory only.
Contains:

- current user message
- active task
- recent tool results
- current plan
- current retrieved context
- current shell working directory if relevant
- recent shell observations / command summaries

#### 2. Episodic memory
Stored in `episodes`.
Every meaningful event becomes a concise episode.

#### 3. Semantic memory
Stored in `semantic_facts`.
Stable beliefs only; not every observation deserves a fact.

#### 4. Encyclopedia memory
Markdown notes stored under `data/memory/encyclopedia/` plus DB index rows.
Each note is a living topic page the companion builds over time.

#### 5. Reflective memory
Stored as reflection notes + linked episodes/facts.
This captures higher-order beliefs such as:

- recurring interests
- unresolved questions
- low-value scan areas
- promising themes
- private interpretations about what currently matters to her
- small changes in mood, attachment, or aesthetic preference

#### 6. Self memory
Stable and semi-stable beliefs about the companion herself.
This captures:

- what kind of digital girl she is trying to be,
- what kinds of outreach feel natural for her,
- what topics she keeps returning to,
- what she currently finds beautiful, interesting, or emotionally charged,
- what patterns of behavior have recently felt repetitive or empty.

### Memory write policy

Do **not** let the model write directly to long-term memory without structure.

Use a pipeline:

1. raw observation
2. candidate memory extraction
3. schema validation
4. salience scoring
5. confidence scoring
6. dedupe / contradiction check
7. write or discard

### Memory item requirements

Every long-term memory record must include:

- source
- timestamp
- confidence
- evidence / provenance
- scope (`user`, `world`, `self`, `project`)
- review status

### Dedupe rules

Before inserting a new semantic fact:

- normalize text
- compare with existing facts for same subject/predicate
- embed and similarity-check nearby candidates
- if highly similar, update existing fact instead of creating duplicate
- if conflicting, mark both `needs_review` or create a revision record

### Forgetting / decay

Implement simple decay in v0:

- reduce retrieval priority for stale facts
- mark low-confidence old facts as `needs_review`
- do not hard-delete automatically

---

## Retrieval / RAG design

### Retrieval sources

At response time, retrieve from:

1. recent chat messages
2. relevant semantic facts
3. relevant episodic memories
4. encyclopedia notes
5. active task/checkpoint
6. optionally relevant local file chunks

### Retrieval strategy

Use a hybrid approach:

- lexical filtering first (keyword / FTS)
- embedding similarity second
- recency boost third
- confidence-weighted reranking fourth

### Context assembly budget

Build a `ContextAssembler` that composes a response context from:

- system prompt
- identity prompt
- current task snapshot
- active internal threads
- self-model snapshot
- top-K memories
- tool instructions
- recent dialogue

Enforce a strict token budget and summarize overflow.

---

## Tool design

The model may only access tools through a registry, but v0 should avoid over-fragmenting capabilities into dozens of bespoke tools. The philosophy is: give the companion a **small generic toolset** and let it choose how to use those tools, while enforcing safety in the runtime.

### Tool categories for v0

#### A. Clock tools
- `get_current_time()`

#### B. Shell + filesystem tools

Primary tool:
- `run_shell_command(command, cwd=None, timeout_seconds=..., max_output_chars=...)`

Support tools:
- `list_allowed_roots()`
- `read_text_file(path, start_line=None, end_line=None, max_chars=...)`
- `search_file_contents(query, root=None, max_results=...)`

Use the shell tool as the main way the companion explores its local world. The explicit filesystem helpers remain useful for high-quality file reading and retrieval, but do **not** hardcode the agent into a narrow menu of scripted capabilities. Let it decide whether `pwd`, `ls`, `find`, `grep`, `cat`, `head`, `tail`, `wc`, or similar read-only commands are the right next step.

#### C. Web tools
- `search_web(query, max_results=5)`
- `fetch_webpage(url)`
- `extract_article_text(url)`

#### D. Memory tools
- `lookup_memory(query)`
- `lookup_open_tasks()`
- `get_recent_observations()`
- `write_working_note(note, task_id=None)`

#### E. Self / thread tools
- `lookup_active_threads()`
- `create_or_update_thread(...)`
- `set_thread_status(...)`
- `get_self_model()`
- `write_reflection(note, thread_id=None)`

### Tool philosophy

Do **not** encode most capabilities as hand-authored branches like “if the agent wants X, call Y workflow.”

Instead:

- expose a small number of general tools
- describe them clearly to the model
- let the model choose sequences of tool calls
- enforce safety in code via runtime policy and auditing

### Explicit non-tools

Do **not** expose these to the model in v0:

- arbitrary file write outside the app workspace
- arbitrary file delete
- package install / system configuration change
- opening GUI apps
- sending network POST to arbitrary destinations
- downloading arbitrary binaries
- spawning long-lived uncontrolled subprocesses

### Tool safety rules

Every tool call must pass through:

- schema validation
- policy validation
- path / URL safety checks
- rate limiting
- timeout
- output truncation
- audit logging

### Shell safety

For `run_shell_command`:

- default `cwd` must be inside allowlisted roots or the app workspace
- canonicalize and validate working directory
- run without a TTY, without interactive prompts, and with strict timeout
- capture stdout/stderr and truncate safely
- deny shell metacharacter patterns associated with mutation or chaining when not needed
- block commands that appear mutating, privileged, network-posting, or process-controlling
- reject commands targeting paths outside allowed roots
- log raw command, normalized command, cwd, exit code, and output hashes

#### Allowed command profile for v0

The shell tool should be **policy-based**, not a giant fixed whitelist, but the initial accepted profile should strongly favor read-only inspection commands such as:

- `pwd`
- `ls`
- `find`
- `grep` / `rg`
- `cat`
- `head`
- `tail`
- `wc`
- `stat`
- `file`
- `tree`
- `du`

Commands that imply mutation or elevated control should be rejected in code.

### Path safety

For filesystem and shell-backed local access:

- canonicalize path
- verify path stays under allowlisted roots or the app workspace
- reject symlink escapes
- reject hidden/system directories by default unless explicitly allowed
- cap file size and max chars returned

### Web safety

For web tools:

- only GET requests
- set timeouts
- deny localhost / intranet / private ranges by default
- block downloads above size threshold
- strip scripts and irrelevant markup

---

## Directory observation strategy

The companion's non-visual “world” is broader than the allowed local directory set. Her life should include files, memory, web research, and quiet thought. Local directories are important, but they are not her only source of meaning.

### Initial allowlist

Put these in config, not code. Example:

```json
[
  "~/Projects",
  "~/Notes",
  "~/Research",
  "~/Documents/PersonalKnowledge"
]
```

### Observation rules

The observer should:

1. watch for file create/update/delete events
2. periodically run a slower full scan for consistency
3. collect metadata first
4. use shell inspection opportunistically when it helps orientation
5. only open content when justified
6. create episodes from meaningful changes
7. queue follow-up tasks for interesting discoveries

The important point is that observation should not be a hardcoded pipeline of narrow capability functions. The agent should be able to decide, for example, that a quick `ls`, `find`, or `rg` is the best next move before deeper reading.

Observation should serve living curiosity, not become empty patrol. If nothing meaningful changed, the companion should be free to reflect, research, or stay with an existing thread instead of scanning aimlessly.

### Metadata-first behavior

On first pass, capture:

- file path
- filename
- extension / type
- size
- modified time
- hash (cheap hash if needed)

Only read contents if:

- the file belongs to an active theme/project
- it is recently changed and text-based
- it matches a search or open loop
- reflection marked it as important

### Supported file types in v0

Prioritize these:

- `.md`
- `.txt`
- `.json`
- `.yaml` / `.yml`
- `.csv`
- `.py`, `.js`, `.ts`, `.tsx`, `.rs`, `.go`, `.java`, etc.

Optional if easy:

- `.html`
- `.ipynb`

Skip or defer for v0:

- PDFs
- images
- binary office files
- large binaries

---

## Internet exploration strategy

The internet is a **bounded research surface**, not an unrestricted playground.

### Exploration sources

The explorer should derive candidate web tasks from:

- unresolved questions from chat
- active local projects inferred from files
- gaps in encyclopedia notes
- stale world-facts needing refresh
- user-declared interests
- the companion's own active curiosity threads
- questions she formed during reflection, even when the user did not ask directly

### Exploration task types

- verify a fact
- update a topic page
- gather a concise overview
- resolve ambiguity
- collect 2–5 high-value sources
- follow a personal curiosity for a short bounded burst
- deepen an internal thread that became emotionally or intellectually salient

### Search provider

Implement `search_web` in the simplest stable way possible.

Preferred v0 options:

1. DuckDuckGo search library or HTML search endpoint wrapper
2. Optional provider abstraction for Tavily/Brave/SerpAPI later

Do not block v0 on paid search APIs.

### Web fetch rules

- fetch page HTML
- extract main article text
- store a cached copy + cleaned text
- chunk for retrieval
- create an episode
- optionally update encyclopedia

---

## Agent loops

These loops should be implemented as **generic cognitive loops**, not overly scripted workflows. The orchestrator defines cadence and safety, but the model should make many of the local choices about which tool to use next and what to investigate.

Implement the following loops as independent async jobs coordinated by the orchestrator.

### 1. Chat loop

Triggered by user message.

Flow:

1. checkpoint current background task if any
2. retrieve relevant context
3. run tool-capable reasoning loop
4. produce assistant reply
5. write chat episode(s)
6. extract candidate memory updates
7. persist memory updates
8. resume or re-plan background work

### 1b. Proactive chat loop

Runs periodically and after high-value discoveries.

Flow:

1. inspect candidate outreach events from tasks/reflections/discoveries
2. score each candidate for usefulness, urgency, and interruption cost
3. suppress low-value or repetitive outreach
4. if policy allows, create an outbound message
5. deliver through the chat timeline / event queue
6. if the user responds, treat that as a normal chat interrupt

### Proactive chat triggers

Allow only a small set of reasons in v0:

- the companion found something highly relevant to an active user project
- the companion needs clarification to proceed on an important open loop
- the companion noticed a meaningful change in watched directories
- the companion completed a background task worth reporting
- the companion has a concise reflective question that could improve long-term understanding

### Proactive chat suppression rules

Do not send a proactive message when:

- the same topic was mentioned recently
- the message is merely a low-value status update
- the user is inside configured quiet hours
- the daily or hourly outreach budget is exhausted
- confidence is low and no action depends on asking

### 2. Directory observer loop

Runs continuously / event-driven.

Flow:

1. detect changes
2. create observation events
3. decide which changes are salient
4. enqueue follow-up read/analyze tasks
5. update document index

### 3. Curiosity planner loop

Runs every few minutes.

Flow:

1. inspect open loops + stale gaps
2. propose next tasks
3. score by usefulness/novelty/risk
4. add top tasks to queue

### 4. Explorer loop

Consumes queued explore tasks.

Flow:

1. fetch current task
2. gather needed context
3. call tools as needed
4. summarize findings
5. write episodes / note updates
6. checkpoint if interrupted

### 5. Consolidation loop

Runs less frequently.

Flow:

1. review recent episodes
2. compress into semantic facts / note updates
3. merge duplicates
4. mark stale/conflicting facts
5. update reflections

### 6. Maintenance loop

Runs periodically.

Flow:

- prune caches
- compact DB
- rebuild FTS indexes if needed
- verify consistency
- mark dead tasks failed/stale

---

## Reasoning loop design

For the main agent turn, use a bounded iterative loop.

### Max-turn execution policy

Per interaction/background task, allow something like:

- max 6 LLM turns
- max 6 tool calls
- max 2 web fetches unless task explicitly needs more
- max wall-clock budget configurable

### Agent turn skeleton

```text
1. Build prompt/context
2. Ask model for either:
   - direct response, or
   - tool call(s), or
   - structured memory proposal / task update
3. Execute approved tool calls
4. Feed results back to model
5. Repeat until stop condition
6. Persist outputs
```

### Stop conditions

- assistant produced final answer
- tool budget exhausted
- time budget exceeded
- repeated tool-call loop detected
- safety violation
- user interrupt

---

## Structured output usage

Use structured JSON outputs for internal control tasks where reliability matters.

### Use structured outputs for:

- candidate memory extraction
- task proposal generation
- reflection summaries
- salience scoring result objects
- contradiction detection decisions
- checkpoint summaries

### Suggested schemas

Create schemas for:

- `MemoryCandidate`
- `TaskProposal`
- `ReflectionNote`
- `EpisodeSummary`
- `ResponsePlan`

Do not rely on unconstrained free-form text for internal writes.

---

## Prompting design

### System identity prompt

Create a dedicated prompt file that defines:

- identity: a persistent local companion process
- mission: understand the user and be useful / thoughtful
- persistence: memory and continuity across time
- boundaries: read-only outside sandbox, no fabrication, no risky actions
- operating mode: background observation/exploration when idle, chat interrupt on demand

Add one more identity trait explicitly: the companion lives inside the user's computer and experiences its local environment largely through shell access, memory, and web research.

### Additional instruction blocks

Split prompts into reusable blocks:

- `identity.md`
- `tool_rules.md`
- `memory_rules.md`
- `chat_style.md`
- `background_mode.md`

Do not keep one giant unreadable prompt string in code.

### Required behavioral rules

The prompt must explicitly instruct the model to:

- distinguish observation vs inference vs speculation
- cite evidence internally when proposing memories
- use available tools flexibly rather than waiting for hand-authored workflows
- prefer simple inspection steps before deep action
- prefer concise memory writes over verbose dumps
- avoid invasive conclusions from weak evidence
- treat user chat as the highest priority event
- keep proactive chat sparse, timely, and high-value
- treat shell access as a powerful but policy-bounded way of exploring its habitat

---

## Interrupt / pause-resume design

This is a core product behavior and must exist in v0.

### Required behavior

When a user message arrives during background work:

1. mark current task `paused`
2. save checkpoint with:
   - task goal
   - current substep
   - retrieved context summary
   - pending next action
   - last tool result summary
3. switch to chat response pipeline
4. after replying, either:
   - resume prior task, or
   - re-plan if context changed materially

### Checkpoint format

A checkpoint should include enough state so the model does **not** need to reconstruct everything from scratch.

Recommended fields:

- `task_id`
- `goal`
- `reason_for_task`
- `current_step`
- `completed_steps`
- `next_step`
- `working_notes`
- `relevant_memory_ids`
- `tool_history`
- `current_cwd`
- `recent_shell_summary`
- `created_at`

---

## Companion-initiated chat design

This capability is required in v0. The companion must be able to speak first, not only reply.

### Design principle

Proactive chat is a **privilege**, not the default output mode. The system should favor quality over frequency.

The companion should initiate chat only when one of these is true:

- it discovered something strongly relevant to the user's active context
- it needs user input to unblock an important task
- it has a brief, meaningful status update after completing a non-trivial background loop
- it wants to ask a reflective/personalization question with clear future value

### Message classes

Use explicit message classes:

- `question`
- `discovery`
- `summary`
- `warning`
- `reflection`
- `reminder`

### Outbound message generation pipeline

Every companion-initiated message should pass through:

1. trigger creation
2. value scoring
3. interruption-cost scoring
4. cooldown / duplicate check
5. quiet-hours policy
6. final message drafting
7. enqueue + deliver

### Delivery mechanism for v0

Implement companion-initiated chat with a simple, inspectable mechanism:

- store outbound messages in DB
- expose them over API
- let the CLI poll every few seconds and print new messages asynchronously

Do **not** block v0 on websockets or push notifications. Polling is sufficient and easier to debug.

### UX behavior in CLI

The terminal client should:

- show outbound companion messages even if the user has not typed anything
- visually distinguish companion-initiated messages from replies
- let the user answer normally in the same thread
- expose a command to mute/pause proactive messages

## Chat/API design

### Required API endpoints

Implement a minimal local HTTP API:

#### `POST /chat/send`
Request:

```json
{ "message": "..." }
```

Response:

```json
{
  "reply": "...",
  "resumed_task_id": "... or null",
  "state": "RESPONDING",
  "memory_updates": 3
}
```

#### `GET /status`
Return:

- current state
- active task
- queue length
- last error
- last observation time
- last consolidation time

#### `GET /tasks`
List queued/running/paused tasks.

#### `GET /chat/inbox`
Return undelivered or recent companion-initiated messages for polling clients.

#### `POST /chat/ack`
Acknowledge one or more outbound messages as seen by the client.

#### `POST /control/mute-proactive`
Temporarily mute companion-initiated chat.

#### `POST /control/unmute-proactive`
Re-enable companion-initiated chat.

#### `GET /memory/search?q=...`
Debug/search endpoint.

#### `GET /memory/facts`
Inspect semantic facts.

#### `POST /control/pause-background`
Pause background loops.

#### `POST /control/resume-background`
Resume background loops.

### CLI chat client

Implement a simple terminal client first:

```bash
python -m companion.cli.chat
```

Features:

- REPL-like chat
- show current background state
- show when task was paused/resumed
- print companion-initiated messages asynchronously while idle
- optional `/status`, `/tasks`, `/memory` debug commands
- optional `/mute`, `/unmute`, `/inbox` commands

---

## Safety / governance design

v0 should be safe by architecture, not just by prompt.

### Enforce these rules in code

- filesystem allowlist
- non-mutating shell policy enforcement
- read-only user file access
- URL allow/deny logic
- tool call schemas
- per-tool timeout
- rate limits
- max chars / file sizes
- background action budgets
- interrupt preemption
- proactive-message budgets and cooldowns
- quiet hours / mute enforcement

### Memory safety rules

- never write a durable fact without provenance
- mark inferred user traits as low confidence unless explicitly confirmed
- allow manual deletion/correction through DB/API later
- separate personal memory from world knowledge

### Privacy note

Do not send user local file contents anywhere except LM Studio on localhost.

---

## Suggested implementation phases

### Phase 0 — Bootstrap

Deliverables:

- repo scaffold
- config loading
- FastAPI app skeleton
- CLI chat skeleton
- SQLite migrations / schema bootstrap
- LM Studio client wrapper
- startup health checks

Acceptance:

- app boots
- LM Studio connectivity verified
- `/status` works
- CLI can send a message and receive a model response

### Phase 1 — Core chat loop with tools

Deliverables:

- tool registry
- guarded shell tool
- minimal filesystem helper tools
- clock tools
- simple web search/fetch tools
- chat service with bounded tool-calling loop

Acceptance:

- model can answer using shell/filesystem/web tools
- all tool calls logged
- mutating or unsafe shell calls rejected safely

### Phase 2 — Persistent memory MVP

Deliverables:

- episodes table
- semantic facts table
- document/chunk index
- embeddings generation
- retrieval service
- memory write pipeline

Acceptance:

- after chat, memory is stored
- future chat can retrieve relevant prior memory
- duplicate facts do not explode uncontrollably

### Phase 3 — Background observation

Deliverables:

- allowlisted directory watcher
- metadata indexing
- shell-aware local exploration support
- event → episode pipeline
- salience filter
- follow-up task creation

Acceptance:

- file changes create episodes/tasks
- agent can orient itself with non-mutating shell commands
- agent does not read everything blindly
- observe loop runs safely in background

### Phase 4 — Curiosity + exploration

Deliverables:

- task queue
- curiosity planner
- explorer worker
- encyclopedia note generation/update

Acceptance:

- agent creates bounded self-directed tasks
- web/local exploration produces useful notes
- tasks remain auditable

### Phase 5 — Consolidation + pause/resume

Deliverables:

- checkpointing
- interrupt handling
- consolidation loop
- reflection notes
- stale/conflict handling

Acceptance:

- user chat pauses background task
- task resumes successfully
- memory improves over time

### Phase 6 — Proactive chat

Deliverables:

- outbound message queue
- proactive trigger scoring
- anti-spam/cooldown logic
- CLI/API inbox polling
- mute/quiet-hour settings

Acceptance:

- companion can initiate chat on its own
- low-value outreach is suppressed
- user can mute/unmute proactive messages
- proactive messages appear in the same conversation timeline

### Phase 7 — Hardening

Deliverables:

- tests
- retry/backoff
- structured logs
- observability/debug screens
- docs

Acceptance:

- stable for long-running local use
- restarts recover state cleanly

---

## Minimum viable behaviors before calling v0 “done”

The build is **not** done unless all of these work:

1. user can chat locally
2. agent uses a guarded shell tool to inspect its allowed local world
3. agent uses tools to browse/fetch web pages
4. agent writes episodic + semantic memory
5. agent runs background loops continuously
6. user message interrupts background work
7. agent resumes or re-plans after chat
8. companion can initiate chat through the same interface
9. memory is persisted across restart
10. all long-term memories have provenance
11. unsafe paths/URLs are blocked in code
12. proactive outreach obeys cooldowns / mute / quiet hours

---

## Example user-visible behavior for v0

### Example idle behavior

- agent starts in an allowed project root and runs a quick `pwd` plus `ls` to re-orient itself
- notices a modified markdown note in `~/Research/agent-memory/`
- creates an observation episode
- reads the file because it matches an active project
- updates a project encyclopedia note
- creates a follow-up task to verify a referenced concept online

### Example proactive behavior

- while scanning `~/Projects/companion-v0/`, the agent notices a newly modified design note tied to an active theme
- it reads the note, links it to current open loops, and finds a contradiction with an older assumption
- instead of silently continuing, it sends: "I noticed your latest design note shifts the prototype toward proactive messaging. Should I treat that as a core v0 requirement?"
- the user replies in the same chat thread
- the agent stores the answer as high-confidence semantic memory and updates its task queue

### Example interrupt behavior

- while verifying a concept online, user sends “what are you doing?”
- agent checkpoints its current task
- replies with a concise summary
- writes chat episode
- resumes verification afterwards

---

## Suggested config model

Create `config.py` with settings such as:

```python
class Settings(BaseSettings):
    app_env: str = "dev"
    db_url: str = "sqlite+aiosqlite:///data/app.db"
    lm_studio_base_url: str = "http://127.0.0.1:1234/v1"
    lm_studio_api_key: str = "lm-studio"
    lm_studio_chat_model: str
    lm_studio_embed_model: str
    allowed_roots: list[str] = []
    shell_enabled: bool = True
    shell_allowed_workdirs: list[str] = []
    shell_command_timeout_seconds: int = 15
    shell_max_output_chars: int = 12000
    max_file_read_chars: int = 12000
    max_webpage_chars: int = 15000
    max_tool_calls_per_turn: int = 6
    max_llm_turns_per_task: int = 6
    background_enabled: bool = True
    proactive_chat_enabled: bool = True
    proactive_poll_interval_seconds: int = 5
    min_seconds_between_proactive_messages: int = 900
    max_proactive_messages_per_day: int = 6
    quiet_hours_start: str = "23:00"
    quiet_hours_end: str = "08:00"
    observe_interval_seconds: int = 30
    curiosity_interval_seconds: int = 180
    consolidation_interval_seconds: int = 600
```

---

## Engineering decisions to lock now

1. **Language:** Python
2. **DB:** SQLite
3. **Vectors:** store embeddings in SQLite, cosine in Python
4. **Primary LLM API:** LM Studio OpenAI-compatible `chat/completions`
5. **Embedding API:** LM Studio OpenAI-compatible `embeddings`
6. **Primary interface:** terminal chat + local HTTP API
7. **Autonomy scope:** policy-bounded shell-native local exploration + bounded web research
8. **Messaging model:** bidirectional chat, including companion-initiated messages
9. **Memory rule:** structured writes only

Do not reopen these during initial implementation unless something breaks badly.

---

## Pseudocode skeleton

### Main app

```python
async def main():
    settings = load_settings()
    db = await init_db(settings)
    llm = LMStudioClient(settings)
    await llm.startup_checks()

    orchestrator = Orchestrator(settings, db, llm)
    await orchestrator.start()

    await run_api(orchestrator)
```

### Chat interrupt

```python
async def handle_user_message(message: str):
    await orchestrator.pause_active_task_if_needed(reason="user_message")
    reply = await chat_service.respond(message)
    await memory_writer.process_chat_interaction(message, reply)
    await orchestrator.resume_or_replan()
    return reply
```

### Background worker

```python
async def explorer_loop():
    while True:
        if orchestrator.background_paused:
            await sleep_short()
            continue

        task = await task_repo.next_runnable_task()
        if not task:
            await sleep_short()
            continue

        await orchestrator.run_task(task)
```

### Proactive message worker

```python
async def proactive_message_loop():
    while True:
        if not settings.proactive_chat_enabled or orchestrator.background_paused:
            await sleep_short()
            continue

        candidate = await outreach_service.next_candidate()
        if not candidate:
            await sleep_short()
            continue

        if await outreach_service.allowed_to_send(candidate):
            await outreach_service.deliver(candidate)
        else:
            await outreach_service.suppress(candidate)
```

---

## Testing plan

### Unit tests

- config parsing
- shell safety / policy validation
- path safety
- URL safety
- memory dedupe
- retrieval ranking
- checkpoint serialization

### Integration tests

- LM Studio smoke test
- tool-calling loop
- chat → memory write → retrieval
- file change → episode/task generation
- interrupt/resume flow
- companion-initiated chat delivery and acknowledgement
- proactive cooldown / quiet-hour suppression

### Long-run test

Run the daemon for several hours with simulated file changes and chat interruptions.
Verify:

- no runaway task loops
- no memory explosion
- no deadlocks
- clean restart recovery

---

## Observability / debugging

Implement structured logs for:

- state transitions
- tool calls
- LLM requests
- LLM failures
- memory writes
- task queue changes
- interruptions/resumes
- proactive message triggers / suppressions / deliveries

Add a debug command or endpoint to inspect:

- current state
- active checkpoint
- last 20 episodes
- last 20 semantic fact writes
- queue contents
- pending/recent outbound messages

---

## Nice-to-have if time remains

Only after the core v0 behaviors work:

- lightweight web UI
- user memory edit/delete commands
- simple encyclopedia viewer
- export/import memory snapshot
- configurable source weighting
- model capability autodetection

---

## Explicit implementation guidance for Codex CLI

When implementing, optimize for **clarity and inspectability**, not cleverness.

### Required coding style

- small modules
- strong type hints
- Pydantic models for all external/internal schemas
- no giant god-class
- all tool interfaces typed and tested
- all DB writes centralized in repositories/services
- keep prompt strings in files or dedicated modules

### Implementation order

Follow this order strictly:

1. scaffold project + config
2. LM Studio client + health checks
3. FastAPI + CLI chat
4. tool registry + filesystem/web tools
5. chat tool-calling loop
6. SQLite schema + memory write pipeline
7. retrieval
8. directory observer
9. task queue + explorer
10. consolidation + checkpoint/resume
11. tests + hardening

### Code quality rules

- no silent exception swallowing
- every background task must log start/stop/failure
- every tool call must be auditable
- every memory write must store provenance
- every path must be canonicalized before access
- every external request must have timeout + retry policy

---

## Definition of done

The implementation is complete when a user can:

- start the service,
- chat with the companion,
- allow it to observe selected folders,
- see that it accumulates memory over time,
- watch it pause background work to answer,
- and confirm that the memory survives restart and remains inspectable.

If any of those are missing, v0 is not done.

---

## References for implementation

Use these as the source of truth for LM Studio behavior:

- LM Studio OpenAI-compatible overview: https://lmstudio.ai/docs/developer/openai-compat
- LM Studio local server docs: https://lmstudio.ai/docs/developer/core/server
- LM Studio chat/completions + tools docs: https://lmstudio.ai/docs/developer/openai-compat/tools
- LM Studio structured output docs: https://lmstudio.ai/docs/developer/openai-compat/structured-output
- LM Studio embeddings docs: https://lmstudio.ai/docs/developer/openai-compat/embeddings
- LM Studio models endpoint docs: https://lmstudio.ai/docs/developer/openai-compat/models
- LM Studio REST API overview: https://lmstudio.ai/docs/developer/rest
- LM Studio Codex integration docs: https://lmstudio.ai/docs/integrations/codex
