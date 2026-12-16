# Module 13: Path Hash (new in Valkey 9.2)

**Time:** 40 minutes
**Labs:**
- [`path_hash.py`](path_hash.py) / [`path_hash.ipynb`](path_hash.ipynb): fundamentals: API routing, config inheritance, and prefix browsing
- [`llm_kv_cache.py`](llm_kv_cache.py) / [`llm_kv_cache.ipynb`](llm_kv_cache.ipynb): **LLM KV-cache prefix routing**

## What it is

**Path Hash** is a native data type introduced in **Valkey 9.2**. It is supported in
**Tanzu for Valkey 9.2**. One Path Hash key holds many **records**, and each record is:

```
path  →  { field: value, field: value, ... }
```

The records are stored in a **radix tree** keyed by path. That makes three kinds of
lookup fast:

| Lookup | Question it answers | Command |
|---|---|---|
| **Exact** | "What's stored at exactly this path?" | `PHGET`, `PHGETALL`, `PHPATHEXISTS` |
| **Ancestors** (longest-prefix match) | "Which stored paths are prefixes of my query, from most to least specific?" | `PHPREFIXES` |
| **Descendants** (prefix traversal) | "Which stored paths start with these bytes?" | `PHPATHSCAN`, `PHPATHCOUNT`, `PHPATHDEL ... WITHSUBPATHS` |

`TYPE` and `OBJECT ENCODING` report `pathhash`. The ACL category is `@pathhash`.

### Rules worth knowing

- **Paths, fields, and values are binary-safe.** A path can be text (`/api/v2/`) or raw
  bytes, such as a sequence of packed token IDs. The KV-cache lab relies on this.
- **Matching is byte-based, with no separator logic.** `app` is a prefix of both
  `app/api` and `apple`. If you want directory semantics, include the separator and
  store `app/`.
- **Only paths with fields exist.** Storing `/a/b/c` doesn't create `/a` or `/a/b`.
  Removing the last field at a path removes the path, and removing the last path removes
  the key.
- **The empty path is valid.** If you store it, it's an ancestor of every query, which
  makes it a natural catch-all default.

## When to use it

| Use Path Hash for... | Example |
|---|---|
| **API gateway and URL routing** | longest-prefix match picks the most specific route |
| **LLM KV-cache prefix routing** | send a prompt to the GPU worker caching the longest token prefix |
| Hierarchical config with inheritance | `tenant/acme/` → `tenant/acme/eu/` overrides |
| IP or CIDR-style longest-prefix tables | binary paths of address bits |
| Autocomplete and tree browsing | "every path under `docs/guides/`" |
| File-system-like metadata | per-directory and per-file attributes in one key |

## When to use something else

- **Flat objects with no hierarchy:** use a **Hash**.
- **Ranking or scores:** use a **Sorted Set**.
- **Semantic similarity rather than exact prefixes:** use **Search** with vectors (Module 12).

### Before Path Hash

Longest-prefix matching used to mean one of these:

- **N round trips:** check `/a/b/c/d`, then `/a/b/c`, then `/a/b`, and so on, possibly in a Lua script.
- **A sorted set with `BYLEX` tricks**, which handles "starts with" but not "longest stored ancestor".
- **App-side tries** that have to be kept in sync with the data store.

`PHPREFIXES` does it in **one O(path length) command**.

## Commands

| Command | Purpose |
|---|---|
| `PHSET key path [FNX\|FXX] FIELDS n field value ...` | Sets fields at a path. `FNX` and `FXX` make the whole write conditional |
| `PHMSET key path FIELDS n f v ... [path FIELDS n f v ...]` | Atomic write to several paths |
| `PHGET key path field [field ...]` | Reads fields at an exact path |
| `PHGETALL key path` | Reads all fields at an exact path |
| `PHMGET key path FIELDS n f ... [path FIELDS n f ...]` | Reads from several exact paths |
| `PHDEL key path [field ...]` | Deletes fields, or the whole path if no fields are given |
| `PHPATHEXISTS key path` | Tests whether an exact path exists |
| `PHPATHCOUNT key [PREFIX p]` | Counts paths, optionally only those under a prefix |
| `PHPATHDEL key path [WITHSUBPATHS]` | Deletes a path, or a whole subtree |
| `PHPATHSCAN key cursor [PREFIX p] [COUNT n]` | Iterates over paths in byte order |
| `PHSCAN key path cursor [MATCH pat] [COUNT n]` | Iterates over the fields at one path |
| `PHPREFIXES key query [LENGTHS] [WITHVALUES \| FIELDS n f ...] [COUNT n] [MAXPATHLEN bytes] [EXCLUDESELF]` | **Stored ancestors of `query`, longest first** |

`PHPREFIXES` options:

- `COUNT 1`: only the nearest (longest) match
- `WITHVALUES`: return every field and value with each match
- `FIELDS n f ...`: return only the listed fields' values
- `LENGTHS`: return the matched **length in bytes** instead of the path itself
- `MAXPATHLEN b`: ignore stored paths longer than `b` bytes
- `EXCLUDESELF`: don't count an exact match of `query` itself

## Try it in valkey-cli

```text
> PHMSET routes /api/ FIELDS 1 backend gateway /api/v2/ FIELDS 1 backend api-v2 /api/v2/billing/ FIELDS 2 backend billing timeout 30
OK
> PHPREFIXES routes /api/v2/billing/invoices/123 COUNT 1 WITHVALUES
1) 1) "/api/v2/billing/"
   2) 1) "backend"
      2) "billing"
      3) "timeout"
      4) "30"
> PHPREFIXES routes /api/v2/users/7
1) "/api/v2/"
2) "/api/"
> PHPATHSCAN routes 0 PREFIX /api/v2/
1) "0"
2) 1) "/api/v2/"
   2) "/api/v2/billing/"
> TYPE routes
pathhash
```

## The LLM KV-cache use case, in brief

When an LLM processes a prompt, the expensive *prefill* step computes attention
**key/value (KV) tensors** for every token. Inference servers cache these tensors in
fixed-size **token blocks**. If a new prompt starts with the same tokens (a shared system
prompt, few-shot examples, a RAG document, or the earlier turns of a chat), the cached
blocks can be reused and only the new suffix needs computing. That cuts time-to-first-token
and GPU cost.

In a fleet of GPU workers, the router should send each request to **the worker that holds
the longest matching prefix**. That is a longest-prefix match over **token sequences**:

```
path   = packed token IDs at each block boundary (binary-safe!)
fields = { "kv": <key of KV block in shared Valkey tier>, "gpu-1": <last-used ms>, "gpu-3": ... }

PHPREFIXES kvindex <prompt tokens> COUNT 1 WITHVALUES  →  longest cached prefix + which GPUs hold it
PHPREFIXES kvindex <prompt tokens> FIELDS 1 kv         →  the chain of KV blocks to load from the shared tier
```

[`llm_kv_cache.py`](llm_kv_cache.py) builds this router step by step.

## Python client note

The `valkey` Python client doesn't have helpers for `PH*` commands yet, so the labs use
`r.execute_command(...)`. The KV-cache lab connects with `decode_responses=False`, because
its paths are raw bytes rather than UTF-8 text.
