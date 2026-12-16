# Module 01: Strings

**Time:** 25 minutes
**Lab:** [`strings.py`](strings.py) / [`strings.ipynb`](strings.ipynb)

## What it is

A string is the simplest Valkey value: one key mapped to one binary-safe blob of up
to 512 MB. "String" is a slight misnomer, because a string can hold text, JSON, serialized
objects, image bytes, or an integer or float that Valkey can increment atomically.

Internal encodings: `int` (integers that fit in 64 bits), `embstr` (short strings), and
`raw` (everything else).

## When to use it

| Use a string for... | Example |
|---|---|
| Caching a computed or fetched value | `SET cache:product:42 '<json>' EX 300` |
| Atomic counters | `INCR page:views:home` |
| Feature flags and configuration values | `SET flag:new-checkout on` |
| Distributed locks | `SET lock:invoice:7 <token> NX EX 30` |
| Rate limiting | `INCREX rl:user:9 EX 60 ENX BYINT 1 UBOUND 100` |
| One-time tokens with expiry | `SET otp:user:9 731904 EX 120 NX` |

## When to use something else

- **You read or update individual fields of an object:** use a **Hash** so you don't
  rewrite the whole blob every time.
- **The data is a nested document with partial updates:** use **JSON** (Module 10).
- **You need many independent flags:** use a **Bitmap** (Module 06). One bit per ID is far
  smaller than one key per ID.

## Key commands

| Command | Purpose |
|---|---|
| `SET key value [NX \| XX \| IFEQ v \| IFNE v] [GET] [EX s \| PX ms \| EXAT \| PXAT \| KEEPTTL]` | Writes a value, with an optional condition and TTL |
| `GET` / `MGET` / `MSET` / `GETDEL` / `GETEX` | Reads and bulk operations |
| `INCR` / `INCRBY` / `INCRBYFLOAT` / `DECR` | Atomic numeric updates |
| `APPEND` / `STRLEN` / `GETRANGE` / `SETRANGE` | Byte-level edits |
| `DELIFEQ key value` *(9.0)* | Deletes the key only if its value equals `value` |
| `DELEX key IFEQ\|IFNE value` *(9.2)* | Conditional delete, with either equal or not-equal matching |
| `INCREX key ... [BYINT n \| BYFLOAT f] [LBOUND] [UBOUND] [SATURATE] [EX ...] [ENX]` *(9.2)* | Atomic increment with bounds and expiration in a single command |

### Conditional writes: compare-and-set without Lua

Valkey 8.1 through 9.2 added server-side conditions that replace common Lua scripts and
`WATCH`/`MULTI` patterns:

- `SET key new IFEQ old` writes only when the current value equals `old`. This is
  compare-and-swap.
- `SET key new IFNE old` *(9.2)* writes only when the current value is **not** `old`. It
  also matches when the key doesn't exist.
- `DELIFEQ key token` *(9.0)* deletes only when the value matches. This is the classic
  "release my lock, but only if I still own it" operation.
- `DELEX key IFEQ|IFNE value` *(9.2)* generalizes `DELIFEQ` to both conditions.
- `EXEC` *(9.2)* accepts `IFEQ key value | IFNE key value | NX key | XX key` conditions,
  which gives optimistic multi-key transactions without `WATCH`.

### INCREX: bounded counters with a TTL in one command *(9.2)*

`INCREX` increments a key and manages its expiration atomically:

- `EX 60 ENX` sets a 60-second TTL **only if the key has no TTL yet**. This is a fixed
  window that doesn't slide on every hit.
- `UBOUND 100` rejects increments that would pass 100. The reply tells you the increment
  that was actually applied (`[value, applied]`), and `applied = 0` means the request was
  over the limit.
- `SATURATE` clamps to the bound instead of rejecting.

Without `INCREX`, a rate limiter needs `INCR` followed by `EXPIRE`, which creates a race
if the client crashes between the two commands, or it needs a Lua script.

## Try it in valkey-cli

```text
> SET page:views 0
OK
> INCRBY page:views 10
(integer) 10
> SET lock:report "worker-a" NX EX 30
OK
> SET lock:report "worker-b" NX EX 30          # someone else holds the lock
(nil)
> DELIFEQ lock:report "worker-b"               # B can't release A's lock
(integer) 0
> DELEX lock:report IFEQ "worker-a"            # A releases its own lock
(integer) 1
> INCREX rl:ip:10.0.0.1 EX 60 ENX BYINT 1 UBOUND 3
1) (integer) 1
2) (integer) 1
```

## Python client note

The `valkey` Python client has helpers such as `r.set(..., nx=True, ex=30)`, but it
doesn't yet have keyword arguments for the newest commands and options (`IFEQ`, `IFNE`,
`DELIFEQ`, `DELEX`, `INCREX`). The lab calls those through `r.execute_command(...)`, which
sends any command exactly as you would type it in `valkey-cli`.
