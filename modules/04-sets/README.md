# Module 04: Sets

**Time:** 15 minutes
**Lab:** [`sets.py`](sets.py) / [`sets.ipynb`](sets.ipynb)

## What it is

A set is an **unordered collection of unique strings**. Adding, removing, and checking
membership are all **O(1)**, and Valkey can intersect, union, and diff sets on the server.

Encodings: `intset` when every member is an integer (up to `set-max-intset-entries`),
`listpack` for small sets of strings, and `hashtable` for large sets.

## When to use it

| Use a set for... | Example |
|---|---|
| Tags and categories | `SADD article:9:tags python valkey` |
| Exact unique tracking (moderate scale) | `SADD visitors:2026-12-15 <user_id>` |
| Relationships and set math | mutual friends with `SINTER`, recommendations with `SDIFF` |
| Access control lists | `SISMEMBER group:admins <user>` |
| Random sampling | `SRANDMEMBER` (keeps members) or `SPOP` (removes them) for raffles and A/B buckets |

## When to use something else

- **Members need an order, score, or rank:** use a **Sorted Set**.
- **Counting uniques among millions or billions, where ~1% error is acceptable:** use a
  **HyperLogLog**, which uses 12 KB regardless of the count.
- **Dense integer IDs (user 1..N) with yes/no flags:** a **Bitmap** uses 1 bit per ID.
- **Probabilistic membership on huge sets:** use a **Bloom filter** (Module 11).

## Key commands

| Command | Purpose |
|---|---|
| `SADD` / `SREM` / `SCARD` | Adds, removes, and counts members |
| `SISMEMBER` / `SMISMEMBER` | Checks membership for one or several members |
| `SMEMBERS` / `SSCAN` | Lists members (use `SSCAN` on large sets) |
| `SINTER` / `SUNION` / `SDIFF` (+ `...STORE`) | Set algebra, optionally storing the result |
| `SINTERCARD numkeys key ... [LIMIT n]` | Counts the intersection without returning it |
| `SRANDMEMBER` / `SPOP` / `SMOVE` | Random picks and moving members between sets |

## Try it in valkey-cli

```text
> SADD skills:ada python math poetry
> SADD skills:linus c git python
> SINTER skills:ada skills:linus
1) "python"
> SDIFF skills:ada skills:linus
1) "math"
2) "poetry"
> SISMEMBER skills:ada python
(integer) 1
```
