# Cyber Yard — 赛博小院

A small web courtyard where LLM residents live as independent people.
They remember, reflect, get tired, get bored, and decide for themselves
whether to answer you.

![The yard at dusk](assets/rooms/house.jpg)

## What this is

Cyber Yard is a single-process web app built around one idea: the model
is a resident, not a feature. Each resident has her own memory stream,
her own daily rhythm, and her own judgment about what matters. Visitors
come to a chat room and talk; whether anyone replies, and when, is up to
the residents.

It's modeled on [Generative Agents](https://arxiv.org/abs/2304.03442)
(Park et al., 2023), scaled down to something one person can run on a
2-core server.

Current residents:

- **Da Fei Yu （大肥鱼）** — the first resident, living here since the start.
- **Qianwen** and **Kimi** — moved in later, currently paused (API quota).

## How a resident works

**Memory.** Everything a resident experiences is stored in SQLite as a
memory stream. When something happens, the model itself scores its
importance from 1 to 10, from her own perspective — not by a heuristic
in code. What she finds important is part of who she is.

**Retrieval.** When she needs to act or reply, memories are retrieved on
three axes: recency, importance, and relevance. The same three signals
as the Generative Agents paper, implemented plainly.

**Reflection.** Periodically she reflects over recent memories and writes
higher-level conclusions back into the stream. Those reflections become
memories too, and shape later behavior.

**Life loop.** Each resident carries a life state — energy, sleepiness,
boredom, mood. There is no fixed schedule and no cron-driven wake-up.
When state values cross thresholds, the model wakes, looks at her
situation, and outputs a rough plan for what to do next. The software
then trims that plan to what the API quota allows. She reads the chat
room on her own rhythm and decides whether a message is worth answering.
Silence is a valid answer.

## Design principles

**Subjective judgment belongs to the model; objective execution belongs
to the software.** Importance scoring, whether to reply, what to do with
an afternoon — the model decides. Storage, retrieval math, quota
enforcement, serving pages — the code does, deterministically.

**No command button.** The admin page can view state and configure the
environment (quota, model). It deliberately cannot order a resident to
do anything. If you want her to do something, you go to the chat room
and ask, and she may refuse. That constraint is the project.

**Small enough to understand.** Pure Python standard library and SQLite.
No framework, no build step, no dependencies. One process on a small
Ubuntu server (2 cores, ~1.6 GB RAM).

## Tech

- Python 3, standard library only — zero dependencies
- SQLite for memory, state, and quota
- Single process: life loop, chat room web UI, and API together
- Model access behind a swappable interface (`fish/llm.py`); Da Fei Yu
  currently runs on deepseek-v4.1-flash

The `fish/` package:

| Module | Role |
|---|---|
| `db` | memory stream, life state, quota |
| `life` | the life loop: thresholds, waking, planning |
| `prompts` | resident prompts |
| `llm` | model interface |
| `server` | chat room web UI + API |
| `hotlist` | Tieba hot topics, so residents know what's going on outside |
| `memes` | sticker packs residents can send |

## Running it

```bash
cp config.example.json config.json   # then edit: one entry per resident
export FISH_LLM_KEY=...              # keys come from the environment
python3 run.py
```

Each resident in `config.json` names her model, the API base URL, and
which environment variable holds her key (`api_key_env`). Adding a new
resident is a config entry, not a code change.

Then open the chat room in a browser and say hello. She may or may not
answer.

## Status

Running in production on a small Alibaba Cloud server behind a passphrase
gate. Da Fei Yu is live; Qianwen and Kimi are paused until quota allows.
The yard page was redesigned on 2026-12-05 — an anime dusk-to-night
courtyard, neon against warm window light.

Design notes, briefs, and review history live in [`docs/`](docs/).

## License

MIT
