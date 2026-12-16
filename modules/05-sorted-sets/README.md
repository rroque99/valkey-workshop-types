# Module 05: Sorted Sets

**Time:** 25 minutes
**Lab:** [`sorted_sets.py`](sorted_sets.py) / [`sorted_sets.ipynb`](sorted_sets.ipynb)

## What it is

A sorted set (`zset`) is a set of unique members where **each member has a floating-point
score**. Members are always kept ordered by score (ties are broken lexicographically), so
you can query by **rank**, by **score range**, or by **lexicographic range** in
O(log N + M).

Encodings: `listpack` for small sorted sets (up to `zset-max-listpack-entries` members, 128
by default), and a scalable ordered index for large ones. **New in Valkey 9.2:** large sorted
sets are backed by a **B+ tree** (`OBJECT ENCODING` reports `btree`) instead of the older
`skiplist`. This reduces per-member memory overhead by roughly 36–43%.

## When to use it

| Use a sorted set for... | Score | Example |
|---|---|---|
| Leaderboards | points | `ZINCRBY lb:game 10 player:7` / `ZRANGE lb:game 0 9 REV WITHSCORES` |
| Priority queues | priority | `ZPOPMIN tasks` / `BZPOPMIN tasks 5` |
| Time-ordered indexes | Unix timestamp | "events between 9:00 and 10:00" with `ZRANGE ... BYSCORE` |
| Sliding-window rate limiting | request timestamp | `ZREMRANGEBYSCORE` old entries, then `ZCARD` |
| Delayed jobs and scheduling | run-at time | poll `ZRANGE ... BYSCORE -inf <now>` |
| Autocomplete (lexicographic) | all `0` | `ZRANGE names [ab "[ab\xff" BYLEX` |

## When to use something else

- **No ordering needed:** a **Set** is cheaper.
- **Approximate distinct counts:** **HyperLogLog**.
- **Longest-prefix or hierarchical lookups:** **Path Hash** (Module 13).
- **Geo proximity:** **Geospatial** commands, which are themselves built on sorted sets.

## Key commands

| Command | Purpose |
|---|---|
| `ZADD key [NX\|XX] [GT\|LT] [CH] [INCR] score member ...` | Adds or updates members |
| `ZINCRBY key delta member` | Atomically adjusts a score |
| `ZRANGE key start stop [BYSCORE\|BYLEX] [REV] [LIMIT off n] [WITHSCORES]` | The unified range query |
| `ZRANK` / `ZREVRANK key member [WITHSCORE]` | Returns a member's position |
| `ZSCORE` / `ZMSCORE` | Reads scores |
| `ZCOUNT` / `ZLEXCOUNT` | Counts members in a range |
| `ZREM` / `ZREMRANGEBYSCORE` / `ZREMRANGEBYRANK` | Removes members |
| `ZPOPMIN` / `ZPOPMAX` / `BZPOPMIN` / `BZPOPMAX` | Pops the lowest or highest, with blocking variants |
| `ZUNIONSTORE` / `ZINTERSTORE` / `ZDIFFSTORE` (+ `WEIGHTS`, `AGGREGATE`) | Combines sorted sets |

### ⚠️ 9.2 behavior change

Score-range commands (`ZRANGEBYSCORE`, `ZCOUNT`, `ZRANGE ... BYSCORE`, and similar) now
**reject a bare `(` or an empty string** as a bound. Use `-inf`, `+inf`, `(5`, and so on.

## Try it in valkey-cli

```text
> ZADD lb 1200 ada 950 linus 1430 grace
(integer) 3
> ZINCRBY lb 300 linus
"1250"
> ZRANGE lb 0 -1 REV WITHSCORES
1) "grace"  2) "1430"  3) "linus"  4) "1250"  5) "ada"  6) "1200"
> ZRANK lb ada WITHSCORE
1) (integer) 0
2) "1200"
> ZRANGE lb 1000 1300 BYSCORE
1) "ada"  2) "linus"
```
