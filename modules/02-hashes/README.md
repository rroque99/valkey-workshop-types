# Module 02: Hashes

**Time:** 25 minutes
**Lab:** [`hashes.py`](hashes.py) / [`hashes.ipynb`](hashes.ipynb)

## What it is

A hash is a key that holds a flat map of **field → value** pairs, similar to a Python
`dict` whose values are strings. You can read, write, increment, or delete individual
fields without touching the rest of the object.

Since **Valkey 9.0**, each field can have **its own TTL**. In **9.2**, small hashes with
field TTLs stay in the compact `listpack` encoding instead of converting to a hashtable,
which cuts memory use for this pattern by about two-thirds.

Encodings: `listpack` while small, and `hashtable` once either limit is exceeded. The limits
are `hash-max-listpack-entries` (512 fields in the Tanzu Valkey `valkey.conf`) and
`hash-max-listpack-value` (64 bytes per value).

## When to use it

| Use a hash for... | Example |
|---|---|
| Objects and records | `HSET user:1001 name Ada plan pro` |
| Sessions whose parts expire separately | `HSETEX session:abc EX 900 FIELDS 1 csrf <tok>` |
| Grouped counters | `HINCRBY stats:2026-12-15 signups 1` |
| Many small values under one key (memory-efficient) | per-user feature overrides |

## When to use something else

- **You need nested structures, arrays, or typed numbers:** use **JSON** (Module 10).
- **You need to sort or range-query by a field's value:** keep a **Sorted Set** index
  next to the hash, or use **Search** (Module 12).
- **The whole value is always read and written together:** a **String** holding
  serialized data works just as well.

## Key commands

| Command | Purpose |
|---|---|
| `HSET key field value [field value ...]` | Sets one or more fields |
| `HGET` / `HMGET` / `HGETALL` / `HKEYS` / `HVALS` / `HLEN` | Reads fields |
| `HINCRBY` / `HINCRBYFLOAT` | Atomically increments a field |
| `HDEL` / `HEXISTS` / `HSETNX` / `HSCAN` | Deletes, tests, conditionally sets, and iterates over fields |
| **Field expiration (9.0+)** | |
| `HSETEX key [NX\|XX] [FNX\|FXX] [EX s\|PX ms\|EXAT\|PXAT\|KEEPTTL] FIELDS n f v ...` | Sets fields together with a TTL |
| `HGETEX key [EX\|PX\|EXAT\|PXAT\|PERSIST] FIELDS n f ...` | Reads fields and changes their TTL in the same command |
| `HEXPIRE` / `HPEXPIRE` / `HEXPIREAT` / `HPEXPIREAT key secs FIELDS n f ...` | Sets a TTL on existing fields |
| `HTTL` / `HPTTL` / `HEXPIRETIME` / `HPEXPIRETIME key FIELDS n f ...` | Reads field TTLs |
| `HPERSIST key FIELDS n f ...` | Removes a field's TTL |
| `HGETDEL key FIELDS n f ...` *(9.1)* | Reads and deletes fields in one command |

### ⚠️ Field-TTL gotchas

1. **A plain `HSET` clears a field's TTL.** Overwriting a volatile field with `HSET` makes
   it permanent. To update the value and keep the TTL, use
   `HSETEX key KEEPTTL FIELDS ...`.
2. **The key-level `EXPIRE` and field TTLs are independent.** The key expires as a whole
   at its own TTL, whatever its fields' TTLs are. The key is also deleted automatically
   once its last field expires.
3. `HTTL` returns `-1` for a field with no TTL and `-2` for a field that doesn't exist.

## Try it in valkey-cli

```text
> HSET user:1001 name "Ada" plan "pro" logins 0
(integer) 3
> HINCRBY user:1001 logins 1
(integer) 1
> HSETEX session:abc EX 900 FIELDS 2 user_id 1001 csrf 9f8e7d
(integer) 1
> HEXPIRE session:abc 60 FIELDS 1 csrf
1) (integer) 1
> HTTL session:abc FIELDS 2 user_id csrf
1) (integer) 900
2) (integer) 60
> HGETDEL session:abc FIELDS 1 csrf
1) "9f8e7d"
```

## Python client note

`r.hset`, `r.hgetall`, `r.hincrby`, and `r.hsetex` are built into the `valkey` client.
The other field-expiration commands (`HGETEX`, `HEXPIRE`, `HTTL`, `HPERSIST`, `HGETDEL`)
go through `r.execute_command(...)`.
