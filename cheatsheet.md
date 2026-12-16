# Tanzu Valkey Data Types: Decision Guide and Cheat Sheet

## Decision flowchart

```mermaid
flowchart TD
    A[What does the value look like?] --> B{One value per key?}
    B -->|yes| S[String<br/>cache, counter, lock, rate limit]
    B -->|no| C{Named fields?}
    C -->|flat fields| H[Hash<br/>objects, sessions, per-field TTL]
    C -->|nested document| J[JSON module]
    C -->|hierarchical paths<br/>longest-prefix lookup| PH[Path Hash 9.2]
    C -->|no, a collection| D{Ordered?}
    D -->|insertion order| E{Need replay, acks,<br/>consumer groups?}
    E -->|no| L[List<br/>queue, latest-N]
    E -->|yes| X[Stream]
    D -->|by score / time / rank| Z[Sorted Set]
    D -->|by location| G[Geospatial]
    D -->|unordered| F{Exact or approximate?}
    F -->|exact, unique members| SET[Set]
    F -->|exact, dense integer IDs| BM[Bitmap]
    F -->|approx count of uniques| HLL[HyperLogLog]
    F -->|approx membership test| BF[Bloom filter module]
    A --> Q{Query by attribute<br/>or vector similarity?}
    Q -->|yes| SR[Search module<br/>over Hash / JSON]
```

## One-line summary per type

| Type | Think of it as | Best for | Avoid when | Encodings |
|---|---|---|---|---|
| **String** | a value | cache, counters, locks, `INCREX` rate limits | you update parts of an object | `int`, `embstr`, `raw` |
| **Hash** | a flat dict | objects, sessions with per-field TTL | you need nesting or sorting | `listpack`, `hashtable` |
| **List** | a deque | queues, latest-N feeds | you need replay or random access | `listpack`, `quicklist` |
| **Set** | a Python `set` | tags, membership, set math | you need order or huge-scale counting | `intset`, `listpack`, `hashtable` |
| **Sorted Set** | a set ordered by score | leaderboards, time indexes, priority queues | no ordering is needed | `listpack`, `btree` (9.2) |
| **Bitmap / Bitfield** | a bit array on a string | DAU, flags, packed counters | IDs are sparse or non-integer | string |
| **HyperLogLog** | an approximate distinct counter | unique visitors at scale | you need exact counts or the members | string (sparse or dense) |
| **Geospatial** | a sorted set of geohashes | near-me, dispatch | you need polygons or routing | `zset` |
| **Stream** | an append-only log | events, jobs with acks, fan-out | fire-and-forget is enough | `stream` |
| **Pub/Sub** | a broadcast channel (not a type) | invalidation, live signals | every message must be processed | — |
| **JSON** *(module)* | a document tree | nested docs, partial updates | the data is flat (use Hash) | `ReJSON-RL` |
| **Bloom** *(module)* | a probabilistic set | "seen before?" at scale | you need exact answers or deletes | `bloomfltr` |
| **Search** *(module)* | a secondary and vector index | semantic cache, RAG, filtered KNN | key lookups are all you need | index over Hash/JSON |
| **Path Hash** *(9.2)* | a radix tree of field maps | routing, KV-cache prefix match, config inheritance | there's no hierarchy | `pathhash` |

## "I want to..." quick lookup

| I want to... | Use |
|---|---|
| Cache an API response for 5 minutes | `SET key val EX 300` |
| Count page views | `INCR` |
| Rate limit to N requests per window | `INCREX ... EX w ENX BYINT 1 UBOUND N` (fixed window) or a Sorted Set (sliding window) |
| Take a lock and release it safely | `SET lock tok NX EX 30` + `DELEX lock IFEQ tok` |
| Update a value only if nobody else changed it | `SET key new IFEQ old` |
| Store a user profile | Hash, or JSON if nested |
| Expire one field of a session | `HSETEX ... FIELDS` / `HEXPIRE` |
| Process background jobs reliably | List + `BLMOVE`, or a Stream with a consumer group |
| Let several services consume the same events | Stream, one consumer group per service |
| Show the top 10 players | `ZRANGE lb 0 9 REV WITHSCORES` |
| Find everything between two timestamps | Sorted Set + `ZRANGE ... BYSCORE` |
| Count unique visitors per day | HyperLogLog (approximate) or Set (exact) |
| Track which users were active today | Bitmap (`SETBIT dau:<day> <uid> 1`) |
| Find stores within 5 km | `GEOSEARCH ... BYRADIUS 5 km` |
| Avoid DB lookups for keys that don't exist | Bloom filter |
| Cache LLM answers for similar prompts | Search (vector KNN) semantic cache |
| Route a URL to the most specific handler | `PHPREFIXES routes <path> COUNT 1 WITHVALUES` |
| Route LLM requests to the GPU with the longest cached prompt prefix | Path Hash over packed token IDs |
| Delete a whole subtree of hierarchical keys | `PHPATHDEL key prefix WITHSUBPATHS` |

## Commands that work on every key

```text
TYPE key            OBJECT ENCODING key     MEMORY USAGE key
EXISTS key ...      DEL / UNLINK key ...    RENAME key new
EXPIRE / PEXPIRE / EXPIREAT key t           TTL / PTTL key        PERSIST key
SCAN cursor MATCH pattern COUNT n TYPE type     (never KEYS * in production)
```

## What's new by version (in this workshop)

| Version | Additions covered |
|---|---|
| 8.1 | `SET ... IFEQ` |
| 9.0 | Hash field expiration (`HSETEX`, `HGETEX`, `HEXPIRE`, `HTTL`, `HPERSIST`, ...), `DELIFEQ` |
| 9.1 | `HGETDEL` |
| 9.2 | **Path Hash** type (`PH*`), `DELEX`, `SET ... IFNE`, `INCREX`, `EXEC` conditions, `XACKDEL`, `XDELEX`, B+ tree sorted sets (`btree`), listpack hashes with field TTLs, stricter score-bound parsing |
