# Module 12: Search and Vector Similarity (module)

**Time:** 30 minutes
**Lab:** [`search.py`](search.py) / [`search.ipynb`](search.ipynb)

## What it is

The **Valkey Search** module, which ships with Tanzu Valkey, adds **secondary indexes**
over your existing Hash and JSON keys:

- **Vector fields** for similarity search (k-nearest neighbors, or KNN), using HNSW
  (approximate, fast) or FLAT (exact) indexes
- **TAG** fields for exact-match filters (category, tenant, status)
- **NUMERIC** fields for range filters (price, timestamp, rating)

Indexes are maintained **automatically**: any `HSET` or `JSON.SET` to a key matching the
index prefix updates the index in real time. There's no separate ingest pipeline.

Search isn't a new data type. Your data stays in hashes or JSON documents, and the index
is an extra structure over them.

Loading on Tanzu Valkey:

```conf
loadmodule /etc/tanzu-valkey/valkey-modules/valkey_search.so
```

> **Apple Silicon:** The Tanzu Valkey image is `linux/amd64`. Under Docker Desktop's QEMU
> emulation, the Search module can crash during load. Enable Rosetta emulation in Docker
> Desktop, or run this module against a Tanzu Valkey VM or x86 host. See Module 00.

## When to use it

| Use Search for... | Example |
|---|---|
| **Semantic caching for LLM apps** | Reuse an answer when a new prompt *means* the same thing as a cached one |
| **RAG retrieval** | Find the top-k document chunks closest to a question embedding |
| Recommendations ("more like this") | KNN over product or content embeddings |
| Filtered similarity (hybrid queries) | "Similar products, in stock, under $50" |
| Secondary indexes on hashes | "All orders with status=shipped and total between 100 and 500" |

## When to use something else

- **You only look things up by key:** you don't need an index.
- **A single ranking dimension:** a **Sorted Set** is simpler.
- **Hierarchical or prefix lookups:** **Path Hash** (Module 13).

## Key commands

```text
FT.CREATE <index> [ON HASH | ON JSON] [PREFIX <n> <prefix> ...]
  SCHEMA <field> [AS <alias>] VECTOR HNSW|FLAT <nargs> TYPE FLOAT32 DIM <d> DISTANCE_METRIC COSINE|L2|IP [M ..] [EF_CONSTRUCTION ..]
         <field> TAG [SEPARATOR c] [CASESENSITIVE]
         <field> NUMERIC

FT.SEARCH <index> "<filter>=>[KNN <k> @<vecfield> $<param> AS <score_alias>]"
  PARAMS 2 <param> <float32-bytes> [RETURN n f ...] [LIMIT off n] DIALECT 2

FT.INFO <index>      FT._LIST      FT.DROPINDEX <index>
```

| Query piece | Meaning |
|---|---|
| `*=>[KNN 3 @vec $q AS dist]` | Top 3 nearest to vector `$q`, with the distance returned as `dist` |
| `@category:{shoes \| boots}` | TAG filter (OR inside the braces) |
| `@price:[10 50]`, `@price:[(10 +inf]` | NUMERIC range (`(` makes a bound exclusive) |
| `@category:{shoes} @price:[0 50]=>[KNN 5 ...]` | **Hybrid**: filter first, then rank by similarity |
| `-@status:{deleted}` | NOT |

### Vectors are raw float32 bytes

A vector is stored as a hash field holding **DIM × 4 bytes** of little-endian float32.
In Python, that's `array.array("f", values).tobytes()`, or `numpy.asarray(v, dtype=np.float32).tobytes()`.
With `COSINE`, the returned distance is `1 - cosine_similarity`: **0 means identical**,
and larger means less similar.

## About the embeddings in this lab

Real applications get embeddings from a model, such as a sentence-transformer or an
LLM provider's embedding API, with 384 to 3,072 dimensions. To keep the lab free of
dependencies and deterministic, it uses a **tiny toy embedder** that maps words to 12
"concept" dimensions. The Valkey commands are exactly the same with real embeddings;
only `DIM` changes.
