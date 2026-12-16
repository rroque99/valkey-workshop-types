# Module 03: Lists

**Time:** 20 minutes
**Lab:** [`lists.py`](lists.py) / [`lists.ipynb`](lists.ipynb)

## What it is

A list is an ordered sequence of strings in insertion order, implemented as a linked list
of compact listpack nodes (the `quicklist` encoding). Pushing or popping at either end is
**O(1)**. Reaching an element in the middle is O(N).

```
LPUSH →  [ head ... ... ... tail ]  ← RPUSH
LPOP  ←                              → RPOP
```

Encodings: `listpack` for short lists and `quicklist` for longer ones. The node size is
controlled by `list-max-listpack-size`.

## When to use it

| Use a list for... | Pattern |
|---|---|
| Work and job queues | producer `LPUSH`, consumer `BRPOP` (blocking pop) |
| A reliable queue (no lost jobs) | `BLMOVE queue processing RIGHT LEFT` + `LREM` when done |
| "Latest N" feeds and recent activity | `LPUSH` + `LTRIM 0 N-1` |
| Stacks (LIFO) | `LPUSH` + `LPOP` |
| Simple inter-service messaging | blocking pops have no polling cost |

## When to use something else

- **Multiple consumer groups, replay, or acknowledgement tracking:** use a **Stream**
  (Module 09).
- **Ordering by priority or time instead of insertion order:** use a **Sorted Set**.
- **Uniqueness:** use a **Set**. Lists allow duplicates.
- **Random access by index on large data:** `LINDEX` is O(N). Use a hash or sorted set.

## Key commands

| Command | Purpose |
|---|---|
| `LPUSH` / `RPUSH` / `LPUSHX` / `RPUSHX` | Adds to the head or tail |
| `LPOP` / `RPOP key [count]` | Removes from the head or tail |
| `BLPOP` / `BRPOP key [key ...] timeout` | **Blocking** pop that waits for data |
| `LMOVE` / `BLMOVE src dst LEFT\|RIGHT LEFT\|RIGHT` | Pops from one list and pushes to another atomically |
| `LMPOP` / `BLMPOP numkeys key ... LEFT\|RIGHT [COUNT n]` | Pops from the first non-empty list |
| `LRANGE key start stop` | Reads a range (`0 -1` returns everything) |
| `LTRIM key start stop` | Keeps only a range, which is how you cap a list |
| `LLEN` / `LINDEX` / `LSET` / `LINSERT` / `LREM` / `LPOS` | Inspects and edits elements |

## Try it in valkey-cli

```text
> RPUSH jobs "resize:img1" "resize:img2"
(integer) 2
> BLMOVE jobs jobs:processing LEFT RIGHT 5
"resize:img1"
> LREM jobs:processing 1 "resize:img1"      # done: remove from the processing list
(integer) 1
> LPUSH feed:user:7 "liked post 9"
> LTRIM feed:user:7 0 99                     # keep only the latest 100
```
