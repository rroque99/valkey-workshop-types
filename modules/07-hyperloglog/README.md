# Module 07: HyperLogLog

**Time:** 15 minutes
**Lab:** [`hyperloglog.py`](hyperloglog.py) / [`hyperloglog.ipynb`](hyperloglog.ipynb)

## What it is

A HyperLogLog (HLL) is a **probabilistic data structure for counting distinct elements**.
It answers "roughly how many unique things have I seen?" using **at most 12 KB of memory**,
whether you add a thousand items or a billion. The trade-off is a standard error of
**0.81%**. Small HLLs use a sparse encoding and take only a few hundred bytes.

You can't list or test individual members of an HLL. It only counts.

## When to use it

| Use a HyperLogLog for... | Example |
|---|---|
| Unique visitors per page, day, or campaign | `PFADD uv:page:home:2026-12-15 <visitor_id>` |
| Unique search queries, IPs, or devices | `PFADD uniq:ips <ip>` |
| Rolling up uniques across time windows | `PFMERGE uv:week uv:mon uv:tue ...` |
| Cardinality at a scale where a Set is too big | billions of events |

## When to use something else

- **You need exact counts:** use a **Set** (moderate scale) or a **Bitmap** (dense integer IDs).
- **You need to know whether a *specific* item was seen:** use a **Set** or a **Bloom filter**.
- **You need the members themselves:** use a **Set**.

## Key commands

| Command | Purpose |
|---|---|
| `PFADD key element [element ...]` | Adds elements. Returns 1 if the estimate changed |
| `PFCOUNT key [key ...]` | Returns the estimated cardinality. With several keys, returns the estimated size of their union |
| `PFMERGE dest src [src ...]` | Merges HLLs into `dest`, which is the union of the inputs |

HLLs are stored as strings, so `GET`/`SET` can copy them between servers.

## Try it in valkey-cli

```text
> PFADD uv:mon alice bob carol
(integer) 1
> PFADD uv:tue bob dave
(integer) 1
> PFCOUNT uv:mon uv:tue
(integer) 4
> PFMERGE uv:week uv:mon uv:tue
OK
> PFCOUNT uv:week
(integer) 4
```
