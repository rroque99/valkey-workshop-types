# Tanzu Valkey Data Types Workshop

A hands-on workshop covering **every data type in Tanzu Valkey 9.2**: what each one is,
when to choose it, and how to use it from Python. The workshop includes the bundled
**JSON, Bloom, and Search** modules and the new **Path Hash** type.

Every module has:

- a **README** covering the concept, when to use it, when to avoid it, its commands, and `valkey-cli` examples
- a **fully worked Python lab**, provided as both a plain script (`.py`) and a Jupyter notebook (`.ipynb`) with identical content

## Agenda (about 5 hours)

| # | Module | Highlights | Lab |
|---|---|---|---|
| 00 | [Setup and Orientation](modules/00-setup/) | Tanzu Valkey OCI image, keyspace basics, `TYPE`/`OBJECT ENCODING`/`MEMORY USAGE` | `setup` |
| **Part 1: Core types** ||||
| 01 | [Strings](modules/01-strings/) | cache-aside, counters, safe locks (`DELEX`), `INCREX` rate limiter, `SET IFEQ` | `strings` |
| 02 | [Hashes](modules/02-hashes/) | objects, **per-field TTL** sessions, `HGETEX`/`HGETDEL`, the KEEPTTL gotcha | `hashes` |
| 03 | [Lists](modules/03-lists/) | blocking work queue, reliable queue with `BLMOVE`, latest-N feed | `lists` |
| 04 | [Sets](modules/04-sets/) | tags, social graph math, unique visitors, raffles | `sets` |
| 05 | [Sorted Sets](modules/05-sorted-sets/) | leaderboard, priority queue, time index, sliding-window limiter, autocomplete | `sorted_sets` |
| **Part 2: Specialized types** ||||
| 06 | [Bitmaps and Bitfields](modules/06-bitmaps-bitfields/) | daily active users, retention with `BITOP`, packed counters | `bitmaps` |
| 07 | [HyperLogLog](modules/07-hyperloglog/) | unique counts in 12 KB, accuracy vs memory | `hyperloglog` |
| 08 | [Geospatial](modules/08-geospatial/) | store locator, driver dispatch | `geospatial` |
| 09 | [Streams](modules/09-streams/) + Pub/Sub sidebar | consumer groups, `XAUTOCLAIM`, `XACKDEL`/`XDELEX` (9.2); Pub/Sub vs Streams | `streams`, `pubsub` |
| **Part 3: Tanzu Valkey modules** ||||
| 10 | [JSON](modules/10-json/) | nested documents, JSONPath partial updates and queries | `json_docs` |
| 11 | [Bloom](modules/11-bloom/) | username pre-checks, measured false-positive rate, feed de-dup | `bloom` |
| 12 | [Search](modules/12-search/) | **LLM semantic cache**, hybrid vector + filter queries, secondary indexes | `search` |
| **Part 4: New in Valkey 9.2** ||||
| 13 | [Path Hash](modules/13-path-hash/) | API routing, config inheritance, subtree ops; **LLM KV-cache prefix routing** | `path_hash`, `llm_kv_cache` |
| **Part 5: Putting it together** ||||
| — | [Decision guide and cheat sheet](cheatsheet.md) | flowchart, "use X when / avoid X when", quick lookup | — |
| — | [Capstone: URL shortener](capstone/) | 8 data types working together | `url_shortener` |

## Prerequisites

- Docker (Docker Desktop, Podman, or another OCI runtime)
- Access to the Broadcom artifact repository for the **Tanzu Valkey OCI image**
  (a Broadcom Support Portal account and a registry token)
- Optional: Python 3.10+ to run the labs outside the Jupyter container

## Quick start

```bash
# 1. Log in to the Tanzu Valkey registry (Broadcom Support Portal email + registry token)
docker login tanzu-valkey.packages.broadcom.com

# 2. Start Tanzu Valkey (with the JSON, Bloom, and Search modules) and JupyterLab
cp .env.example .env
docker compose up -d --build

# 3. Open the labs
open http://localhost:8888          # JupyterLab -> modules/00-setup/setup.ipynb

#    ...or run the plain scripts locally
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python modules/00-setup/setup.py

# valkey-cli is in the Tanzu Valkey container
docker exec -it workshop-valkey valkey-cli
```

[Module 00](modules/00-setup/) has the details, including troubleshooting for
registries blocked by your Docker organization and for Apple Silicon.

## Configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `TANZU_VALKEY_TAG` | `9.2.0` | Tanzu Valkey OCI image tag |
| `VALKEY_PORT` | `6379` | Host port for Valkey (bound to 127.0.0.1) |
| `JUPYTER_PORT` | `8888` | Host port for JupyterLab (bound to 127.0.0.1) |
| `VALKEY_MODULES` | `json bloom search` | Bundled modules to load at startup |

## Repository layout

```
.
├── docker-compose.yml          # Tanzu Valkey + JupyterLab
├── config/start-valkey.sh      # loads the bundled modules from /etc/tanzu-valkey/valkey-modules
├── docker/jupyter/Dockerfile
├── requirements.txt
├── modules/NN-<type>/          # README.md + <lab>.py + <lab>.ipynb
├── capstone/
├── cheatsheet.md
├── maintainers.md              # how to edit labs and regenerate notebooks
└── tools/build_notebooks.py    # regenerates every .ipynb from its .py
```

Notes for maintaining the workshop content are in [maintainers.md](maintainers.md).
