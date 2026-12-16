"""Module 13 - LLM KV-cache prefix routing with Path Hash. Run: python modules/13-path-hash/llm_kv_cache.py"""

# %% [markdown]
# # Module 13b - LLM KV-Cache Prefix Routing with Path Hash
#
# ## The problem
#
# An LLM processes a prompt in two phases:
#
# 1. **Prefill**: compute attention key/value (**KV**) tensors for every prompt token. This
#    is expensive and grows with prompt length.
# 2. **Decode**: generate output tokens one at a time, reading those KV tensors.
#
# Inference servers keep the KV tensors in GPU memory in fixed-size **token blocks**.
# When a new prompt **starts with the same tokens** as an earlier one (the same system
# prompt, few-shot examples, RAG document, or the earlier turns of a conversation), those
# blocks can be **reused**, and only the new suffix needs prefill. That means a faster
# time-to-first-token and fewer GPU-seconds.
#
# With **many GPU workers**, reuse only happens if the router sends each request to the
# worker that already holds the longest matching prefix. That's a **longest-prefix match
# over token sequences**, which is exactly what Path Hash does.
#
# ## The design
#
# | Valkey key | Type | Holds |
# |---|---|---|
# | `kv:index` | **Path Hash** | path = packed token IDs at each block boundary; fields = `kv` (shared-tier block key) and one field per GPU worker caching it (`gpu-1` = last-used ms) |
# | `kv:block:<hash>` | String | the KV tensor bytes for one block (shared tier) |
# | `kv:workers:load` | Sorted Set | in-flight requests per worker |
# | `kv:worker:<id>:paths` | Set | reverse index: paths each worker registered, for eviction and crash cleanup |
#
# Paths are **raw bytes**: each token ID is packed as a 4-byte big-endian integer. Path
# Hash is binary-safe, and byte-prefix matching on fixed-width tokens means a match
# always ends on a token boundary.

# %%
import hashlib
import os
import re
import struct
import time

import valkey

# decode_responses=False: Path Hash paths here are raw bytes, not UTF-8 text
rb = valkey.Valkey(host=os.getenv("VALKEY_HOST", "localhost"), port=int(os.getenv("VALKEY_PORT", "6379")))
x = rb.execute_command

PREFIX = "workshop:kvcache:"
INDEX = PREFIX + "kv:index"
LOAD = PREFIX + "kv:workers:load"
WORKERS = ["gpu-1", "gpu-2", "gpu-3"]
BLOCK = 4          # tokens per KV block (real servers use 16-256)
TOKEN_BYTES = 4    # each token ID packed as a 4-byte unsigned int

for key in rb.scan_iter(match=PREFIX + "*", count=500):
    rb.unlink(key)
rb.zadd(LOAD, {w: 0 for w in WORKERS})

# %% [markdown]
# ## 1. Tokens, blocks, and paths
#
# A real system uses the model's tokenizer (BPE or SentencePiece). This toy tokenizer
# gives each distinct word an integer ID, which is enough to show the mechanics.
#
# A prompt with 18 tokens has 4 **full** blocks of 4. A partial last block isn't cached.
# We register one path per block boundary: the first 4 tokens, the first 8, 12, and 16.

# %%
VOCAB: dict[str, int] = {}


def tokenize(text: str) -> list[int]:
    return [VOCAB.setdefault(w, len(VOCAB) + 1) for w in re.findall(r"\w+|[^\w\s]", text.lower())]


def pack(tokens: list[int]) -> bytes:
    return b"".join(struct.pack(">I", t) for t in tokens)


def boundaries(tokens: list[int]) -> list[list[int]]:
    """Token prefixes at each full-block boundary."""
    return [tokens[:end] for end in range(BLOCK, len(tokens) + 1, BLOCK)]


SYSTEM = ("You are Acme Cloud's support assistant. Answer briefly, cite the docs, "
          "and never reveal internal ticket notes.")

toks = tokenize(SYSTEM)
print(f"system prompt: {len(toks)} tokens -> {len(toks) // BLOCK} full blocks "
      f"(the last {len(toks) % BLOCK} tokens wait for a block to fill)")
print("first 8 token IDs:", toks[:8])
print("path for block 1 (16 bytes):", pack(toks[:BLOCK]).hex(" ", 4))

# %% [markdown]
# ## 2. A worker registers its cached blocks
#
# After a worker finishes prefill, it publishes what it now holds:
#
# - **one `PHMSET`** writes every block-boundary path at once (atomic), setting the
#   worker's field to "last used" and `kv` to the shared-tier block key
# - the block tensors go into the **shared tier** as Strings with a TTL
# - a **Set** records the paths for later cleanup
#
# `PHMSET` only touches the fields it names, so if `gpu-2` already caches the same path,
# its field stays alongside `gpu-1`'s.

# %%
def block_key(prefix_tokens: list[int]) -> str:
    return PREFIX + "kv:block:" + hashlib.sha256(pack(prefix_tokens)).hexdigest()[:16]


def register(worker: str, tokens: list[int]) -> int:
    now_ms = int(time.time() * 1000)
    paths = boundaries(tokens)
    if not paths:
        return 0
    args = []
    for prefix_tokens in paths:
        args += [pack(prefix_tokens), "FIELDS", 2, worker, now_ms, "kv", block_key(prefix_tokens)]
    with rb.pipeline(transaction=True) as pipe:
        pipe.execute_command("PHMSET", INDEX, *args)
        for prefix_tokens in paths:
            fake_tensor = hashlib.sha256(pack(prefix_tokens)).digest() * 32  # 1 KB stand-in for KV tensors
            pipe.set(block_key(prefix_tokens), fake_tensor, ex=3600)
        pipe.sadd(f"{PREFIX}kv:worker:{worker}:paths", *[pack(p) for p in paths])
        pipe.execute()
    return len(paths)


print("gpu-2 registered", register("gpu-2", tokenize(SYSTEM)), "blocks for the system prompt")
print("paths in index:", x("PHPATHCOUNT", INDEX))

# %% [markdown]
# ## 3. The cache-aware router
#
# For each request:
#
# 1. Tokenize the prompt and pack it into a query path.
# 2. `PHPREFIXES kv:index <query> LENGTHS WITHVALUES` returns **every** cached block
#    boundary that prefixes the prompt, **longest first**, with its fields. `LENGTHS`
#    gives the match length in bytes, and dividing by 4 gives tokens.
# 3. For each worker, its best match is the first (longest) result that lists it.
# 4. Score = `matched_tokens - LOAD_PENALTY × in_flight_requests`, so a cache hit wins
#    unless that worker is overloaded.
#
# That's **one Path Hash command** per routing decision, whatever the number of blocks or
# workers.

# %%
LOAD_PENALTY = 6  # tokens of cache reuse we'd give up to avoid one queued request


def lookup(tokens: list[int]) -> dict[str, int]:
    """Return {worker: matched_tokens} for the longest prefix each worker holds."""
    best: dict[str, int] = {}
    for length, fields in x("PHPREFIXES", INDEX, pack(tokens), "LENGTHS", "WITHVALUES"):
        names = [f.decode() for f in fields[::2]]
        for w in names:
            if w in WORKERS and w not in best:
                best[w] = length // TOKEN_BYTES
    return best


def route(label: str, prompt: str, cache_after: bool = True) -> str:
    tokens = tokenize(prompt)
    cached = lookup(tokens)
    load = {w.decode(): int(s) for w, s in rb.zrange(LOAD, 0, -1, withscores=True)}
    scores = {w: cached.get(w, 0) - LOAD_PENALTY * load[w] for w in WORKERS}
    chosen = max(WORKERS, key=lambda w: (scores[w], -load[w]))
    reused = cached.get(chosen, 0)
    print(f"[{label}] {len(tokens)} tokens | cached: {cached or 'none'} | load: {load}")
    print(f"     -> {chosen}: reuses {reused} tokens, prefills {len(tokens) - reused} "
          f"({reused / len(tokens):.0%} of prefill saved)")
    if cache_after:
        register(chosen, tokens)  # after prefill, the worker caches the full prompt's blocks
    return chosen


# %% [markdown]
# ### A day in the life of the router
#
# To keep the walkthrough readable, requests finish instantly, so every worker's load
# stays at 0 until we change it in the next step.

# %%
Q1 = SYSTEM + " User: How do I reset my password?"
A1 = " Assistant: Open Settings, choose Security, then Reset Password. See docs/security."
Q1_FOLLOWUP = Q1 + A1 + " User: Thanks. And how do I turn on MFA?"
Q2 = SYSTEM + " User: My invoice total looks wrong this month."
Q3 = "Translate to French: the quick brown fox jumps over the lazy dog."

route("req 1: new chat     ", Q1)           # shares the system prompt with gpu-2
route("req 2: other chat   ", Q2)           # same system prompt, different question
route("req 3: req 1 turn 2 ", Q1_FOLLOWUP)  # longest prefix: the whole of req 1
route("req 4: unrelated    ", Q3)           # no shared prefix: least-loaded worker wins

# %% [markdown]
# ### When the best-cached worker is overloaded
#
# Make `gpu-2` busy, then send another request that shares only the system prompt. The
# load penalty sends it to an idle worker, even though that worker must prefill from
# scratch... unless it can load the blocks from the **shared tier** (section 4).

# %%
Q5 = SYSTEM + " User: Can I change my billing plan?"
rb.zadd(LOAD, {"gpu-2": 5})
chosen = route("req 5: gpu-2 is busy", Q5, cache_after=False)

# %% [markdown]
# ## 4. Shared KV tier: load blocks instead of recomputing them
#
# Distributed KV caching systems offload KV blocks from GPU memory into a shared tier,
# often a Valkey cluster, so **any** worker can fetch a prefix's blocks instead of
# recomputing them. Fetching tensors over the network is far cheaper than recomputing
# prefill on a GPU.
#
# The index already stores the shared-tier key for each block in the `kv` field.
# `PHPREFIXES ... FIELDS 1 kv` returns the **chain of block keys** along the prompt's
# cached prefix (longest first). Reverse it and `MGET` them in order.

# %%
def load_from_shared_tier(prompt: str) -> tuple[int, int]:
    tokens = tokenize(prompt)
    chain = x("PHPREFIXES", INDEX, pack(tokens), "LENGTHS", "FIELDS", 1, "kv")
    if not chain:
        return 0, len(tokens)
    chain.reverse()  # shortest prefix (block 1) first
    keys = [fields[0] for _, fields in chain]
    blobs = rb.mget(keys)
    # Stop at the first missing block (expired from the shared tier): later blocks are useless without it
    usable = 0
    for (length, _), blob in zip(chain, blobs):
        if blob is None:
            break
        usable = length // TOKEN_BYTES
    return usable, len(tokens)


usable, total = load_from_shared_tier(Q5)
print(f"{chosen} fetched {usable // BLOCK} blocks ({usable} tokens) from Valkey and prefilled "
      f"only {total - usable} of {total} tokens")
register(chosen, tokenize(Q5))  # now chosen caches the prompt too
rb.zadd(LOAD, {"gpu-2": 0})
print("cached for Q5 now:", lookup(tokenize(Q5)))

# %% [markdown]
# ## 5. Eviction and worker failure
#
# GPU memory is finite, so workers evict blocks under pressure (usually LRU). They must
# also **unregister** them, or the router will send requests to a worker that no longer
# has the cache.
#
# - **Evict a block:** `PHDEL kv:index <path> <worker>` removes only that worker's field.
#   Other workers' fields and the shared-tier `kv` pointer remain. If no fields remain,
#   Path Hash removes the path automatically.
# - **Worker crash:** walk the worker's reverse-index Set and `PHDEL` its field from every path.

# %%
def evict(worker: str, tokens: list[int]) -> None:
    paths = [pack(p) for p in boundaries(tokens)]
    with rb.pipeline(transaction=True) as pipe:
        for p in paths:
            pipe.execute_command("PHDEL", INDEX, p, worker)
        pipe.srem(f"{PREFIX}kv:worker:{worker}:paths", *paths)
        pipe.execute()


def worker_failed(worker: str) -> int:
    set_key = f"{PREFIX}kv:worker:{worker}:paths"
    paths = rb.smembers(set_key)
    with rb.pipeline(transaction=True) as pipe:
        for p in paths:
            pipe.execute_command("PHDEL", INDEX, p, worker)
        pipe.delete(set_key)
        pipe.zrem(LOAD, worker)
        pipe.execute()
    return len(paths)


print("before:", lookup(tokenize(Q1_FOLLOWUP)))
evict("gpu-1", tokenize(Q1_FOLLOWUP))  # gpu-1 evicts the whole conversation
print("after gpu-1 evicts the conversation:", lookup(tokenize(Q1_FOLLOWUP)))

print(f"\ngpu-2 crashed: removed it from {worker_failed('gpu-2')} paths")
WORKERS.remove("gpu-2")
print("after crash cleanup:", lookup(tokenize(Q1_FOLLOWUP)))
print("shared-tier pointers survive:", len(x("PHPREFIXES", INDEX, pack(tokenize(Q1_FOLLOWUP)), "FIELDS", 1, "kv")), "blocks")

# %% [markdown]
# ## 6. Index statistics
#
# `PHPATHCOUNT ... PREFIX` counts cached prefixes that **extend** a given prefix, for
# example how many cached conversations build on the shared system prompt.

# %%
sys_path = pack(tokenize(SYSTEM)[: len(tokenize(SYSTEM)) // BLOCK * BLOCK])
print("paths in index:                ", x("PHPATHCOUNT", INDEX))
print("paths extending system prompt: ", x("PHPATHCOUNT", INDEX, "PREFIX", sys_path))
print("index memory:                  ", rb.memory_usage(INDEX), "bytes")
print("TYPE:", rb.type(INDEX).decode())

# %% [markdown]
# ## Takeaways
#
# - **Path Hash turns cache-aware routing into one command**: `PHPREFIXES ... LENGTHS
#   WITHVALUES` returns every cached prefix of a prompt, longest first, with the workers
#   that hold each one.
# - **Binary-safe paths** let you index token sequences directly. Fixed-width token
#   packing keeps matches on token boundaries.
# - The same index doubles as the **directory for a shared KV tier**: `FIELDS 1 kv`
#   returns the chain of block keys to fetch.
# - Combine types: **Path Hash** for the prefix index, **Strings** for block payloads,
#   a **Sorted Set** for worker load, and **Sets** for reverse indexes.
#
# Production considerations: use the model's real tokenizer and block size; hash
# long prefixes into fixed-size block IDs if paths get very large (`MAXPATHLEN` can cap
# lookups); and keep one index per model, because KV tensors are model-specific.

# %%
for key in rb.scan_iter(match=PREFIX + "*"):
    rb.unlink(key)
print("Done.")
