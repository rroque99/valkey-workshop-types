"""Module 12 - Search and vector similarity. Run: python modules/12-search/search.py"""

# %% [markdown]
# # Module 12 - Search and Vector Similarity
#
# This lab covers:
#
# 1. A **semantic cache for LLM responses**: reuse an answer when a new prompt means the
#    same thing as a cached one
# 2. **Hybrid queries** for product recommendations: vector similarity plus TAG and NUMERIC filters
# 3. **Secondary indexes** without vectors: query hashes by tag and range
#
# The toy embedder below stands in for a real embedding model. The Valkey side is identical.

# %%
import hashlib
import math
import os
import re
import time
from array import array

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)
# Vector bytes must not be decoded as UTF-8, so a second client returns raw bytes
rb = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
)

if "search" not in {m["name"] for m in r.module_list()}:
    raise SystemExit("The Search module isn't loaded. See modules/00-setup/README.md (Apple Silicon note).")

PREFIX = "workshop:search:"
for idx in r.execute_command("FT._LIST"):
    if idx.startswith("workshop_"):
        r.execute_command("FT.DROPINDEX", idx)
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)

# %% [markdown]
# ## A toy embedding model
#
# Each of the 12 dimensions is a "concept". Words that mean similar things map to the same
# concept, so paraphrases produce nearby vectors. **Replace `embed()` with a real model in
# production**, for example `SentenceTransformer("all-MiniLM-L6-v2").encode(text)` with `DIM 384`.

# %%
CONCEPTS = {
    "password":   ["password", "passcode", "login", "credentials"],
    "reset":      ["reset", "forgot", "recover", "lost"],
    "refund":     ["refund", "money", "reimburse", "return"],
    "order":      ["order", "purchase", "package", "shipment", "delivery"],
    "late":       ["late", "delayed", "slow", "arrive"],
    "cancel":     ["cancel", "stop", "terminate"],
    "plan":       ["plan", "subscription", "tier", "membership"],
    "waterproof": ["waterproof", "rain", "dry"],
    "outdoor":    ["hiking", "trail", "outdoor", "camping"],
    "footwear":   ["boots", "shoes", "sneakers", "socks"],
    "shelter":    ["tent", "tarp", "shelter"],
    "clothing":   ["jacket", "shirt", "pants"],
}
DIM = len(CONCEPTS)
WORD_TO_DIM = {w: i for i, words in enumerate(CONCEPTS.values()) for w in words}


def embed(text: str) -> list[float]:
    vec = [0.0] * DIM
    for word in re.findall(r"[a-z]+", text.lower()):
        if word in WORD_TO_DIM:
            vec[WORD_TO_DIM[word]] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def to_bytes(vec: list[float]) -> bytes:
    """Little-endian float32, the format Valkey Search expects."""
    return array("f", vec).tobytes()


print("embed('I forgot my password'):", [round(v, 2) for v in embed("I forgot my password")])

# %% [markdown]
# ## 1. Semantic cache for LLM responses
#
# Calling an LLM is slow and costs money. A **semantic cache** stores
# `(prompt embedding, response)` pairs. For a new prompt, run a KNN search. If the
# nearest cached prompt is within a distance threshold, return the cached response
# instead of calling the model.
#
# ### Create the index
#
# The index covers every hash whose key starts with `workshop:search:llmcache:`.

# %%
r.execute_command(
    "FT.CREATE", "workshop_llmcache",
    "ON", "HASH",
    "PREFIX", 1, PREFIX + "llmcache:",
    "SCHEMA",
    "embedding", "VECTOR", "HNSW", 6, "TYPE", "FLOAT32", "DIM", DIM, "DISTANCE_METRIC", "COSINE",
    "model", "TAG",
)
print("indexes:", r.execute_command("FT._LIST"))

# %% [markdown]
# ### Cache lookup and fill

# %%
DISTANCE_THRESHOLD = 0.15  # COSINE distance: 0 = identical meaning
llm_calls = 0


def fake_llm(prompt: str) -> str:
    global llm_calls
    llm_calls += 1
    time.sleep(0.3)  # pretend this is a slow model call
    return f"[LLM answer to: {prompt!r}]"


def parse_search(reply) -> list[tuple[str, dict]]:
    """FT.SEARCH reply: [total, key1, [f1, v1, ...], key2, [...], ...]"""
    docs = []
    for i in range(1, len(reply), 2):
        fields = reply[i + 1]
        docs.append((reply[i], dict(zip(fields[::2], fields[1::2]))))
    return docs


def ask(prompt: str, model: str = "gpt-x") -> tuple[str, str]:
    qvec = to_bytes(embed(prompt))
    reply = r.execute_command(
        "FT.SEARCH", "workshop_llmcache",
        f"@model:{{{model}}}=>[KNN 1 @embedding $q AS dist]",
        "PARAMS", 2, "q", qvec,
        "RETURN", 3, "prompt", "response", "dist",
        "DIALECT", 2,
    )
    hits = parse_search(reply)
    if hits and float(hits[0][1]["dist"]) <= DISTANCE_THRESHOLD:
        h = hits[0][1]
        return h["response"], f"HIT  (dist={float(h['dist']):.3f}, cached prompt={h['prompt']!r})"

    answer = fake_llm(prompt)
    key = f"{PREFIX}llmcache:{hashlib.sha1(prompt.encode()).hexdigest()[:16]}"
    rb.hset(key, mapping={"prompt": prompt, "response": answer, "model": model, "embedding": qvec})
    rb.expire(key, 3600)  # cached answers age out after an hour
    return answer, "MISS (called the LLM and cached the answer)"


for prompt in [
    "How do I reset my password?",
    "I forgot my password, how can I recover it?",  # paraphrase -> hit
    "Where is my order? It is late",
    "my package delivery is delayed",               # paraphrase -> hit
    "How do I cancel my subscription?",             # different intent -> miss
]:
    start = time.perf_counter()
    _, status = ask(prompt)
    print(f"{(time.perf_counter() - start) * 1000:6.1f} ms  {status}\n           prompt={prompt!r}")

print(f"\nLLM calls: {llm_calls} for 5 prompts")

# %% [markdown]
# Tuning the threshold is the key design decision. Too loose, and users get answers to a
# *different* question. Too strict, and the cache rarely hits. The `model` TAG filter
# keeps answers from different models apart.

# %% [markdown]
# ## 2. Hybrid queries: recommendations with filters
#
# Product hashes include an embedding plus filterable attributes. A **hybrid query**
# applies TAG and NUMERIC filters first, then ranks what remains by vector similarity.

# %%
r.execute_command(
    "FT.CREATE", "workshop_products",
    "ON", "HASH",
    "PREFIX", 1, PREFIX + "product:",
    "SCHEMA",
    "embedding", "VECTOR", "FLAT", 6, "TYPE", "FLOAT32", "DIM", DIM, "DISTANCE_METRIC", "COSINE",
    "category", "TAG",
    "in_stock", "TAG",
    "price", "NUMERIC",
)

products = [
    ("p1", "Waterproof hiking boots for trail and camping", "footwear", "yes", 129.0),
    ("p2", "Lightweight trail running shoes", "footwear", "yes", 89.0),
    ("p3", "Outdoor camping tent, waterproof", "gear", "yes", 199.0),
    ("p4", "Hiking socks for the trail", "footwear", "no", 15.0),
    ("p5", "Office sneakers", "footwear", "yes", 59.0),
    ("p6", "Waterproof camping jacket for hiking", "apparel", "yes", 149.0),
]
for pid, desc, cat, stock, price in products:
    rb.hset(f"{PREFIX}product:{pid}", mapping={
        "description": desc, "category": cat, "in_stock": stock, "price": price,
        "embedding": to_bytes(embed(desc)),
    })


def recommend(text: str, filters: str = "*", k: int = 3):
    reply = r.execute_command(
        "FT.SEARCH", "workshop_products",
        f"{filters}=>[KNN {k} @embedding $q AS dist]",
        "PARAMS", 2, "q", to_bytes(embed(text)),
        "RETURN", 4, "description", "price", "in_stock", "dist",
        "DIALECT", 2,
    )
    # KNN returns the k nearest matches, but the reply isn't guaranteed to be ordered by
    # distance (especially for hybrid queries), so sort by distance on the client.
    for key, f in sorted(parse_search(reply), key=lambda doc: float(doc[1]["dist"])):
        print(f"   {float(f['dist']):.3f}  ${float(f['price']):>6.2f}  stock={f['in_stock']:<3}  {f['description']}")


query = "something waterproof for hiking"
print(f"Query: {query!r}\n\n1) pure vector search (any product):")
recommend(query)
print("\n2) footwear only, in stock:")
recommend(query, "@category:{footwear} @in_stock:{yes}")
print("\n3) in stock and under $150:")
recommend(query, "@in_stock:{yes} @price:[0 (150]")

# %% [markdown]
# ## 3. Secondary index without vectors
#
# Search is also a plain secondary index. Here we index order hashes by status and total,
# then query them like a database table. Writes to matching keys update the index
# automatically.

# %%
r.execute_command(
    "FT.CREATE", "workshop_orders", "ON", "HASH", "PREFIX", 1, PREFIX + "order:",
    "SCHEMA", "status", "TAG", "total", "NUMERIC", "customer", "TAG",
)
orders = [(1, "shipped", 120, "ada"), (2, "pending", 35, "linus"), (3, "shipped", 480, "grace"),
          (4, "cancelled", 99, "ada"), (5, "shipped", 75, "ada")]
for oid, status, total, cust in orders:
    r.hset(f"{PREFIX}order:{oid}", mapping={"status": status, "total": total, "customer": cust})

time.sleep(0.2)  # indexing is asynchronous; give the background indexer a moment


def query_orders(q: str) -> list[str]:
    reply = r.execute_command("FT.SEARCH", "workshop_orders", q, "RETURN", 0, "DIALECT", 2)
    return sorted(k.rsplit(":", 1)[-1] for k in reply[1:] if isinstance(k, str))


print("shipped, total 100-500:      ", query_orders("@status:{shipped} @total:[100 500]"))
print("ada's orders, not cancelled: ", query_orders("@customer:{ada} -@status:{cancelled}"))

r.hset(f"{PREFIX}order:2", "status", "shipped")  # the index updates automatically
time.sleep(0.2)
print("shipped (after order 2 ships):", query_orders("@status:{shipped}"))

info = r.execute_command("FT.INFO", "workshop_orders")
info = dict(zip(info[::2], info[1::2]))
print("FT.INFO num_docs:", info.get("num_docs"))

# %% [markdown]
# ## Clean up
#
# `FT.DROPINDEX` removes the index. The hashes are untouched until we delete them.

# %%
for idx in ("workshop_llmcache", "workshop_products", "workshop_orders"):
    r.execute_command("FT.DROPINDEX", idx)
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done.")
