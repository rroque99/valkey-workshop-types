# Module 06: Bitmaps and Bitfields

**Time:** 20 minutes
**Lab:** [`bitmaps.py`](bitmaps.py) / [`bitmaps.ipynb`](bitmaps.ipynb)

## What it is

Bitmaps and bitfields aren't separate types. They are **bit-level commands on a String
value**, which Valkey treats as an array of up to 2³² bits (512 MB).

- **Bitmap:** a single bit per offset, so `SETBIT key <user_id> 1` records "user did X".
  You can count set bits and combine bitmaps with AND, OR, XOR, and NOT.
- **Bitfield:** packs many small integers of any width (`u4`, `i8`, `u16`, ...) at
  arbitrary offsets into one string, with overflow control.

## When to use it

| Use a bitmap or bitfield for... | Example |
|---|---|
| Daily active users, keyed by integer user ID | `SETBIT dau:2026-12-15 1001 1` + `BITCOUNT` |
| Retention and cohorts ("active every day this week") | `BITOP AND` over daily bitmaps |
| Feature flags or permissions per user | one bitmap per flag |
| Compact presence (seat maps, sensors online) | bit per seat or device |
| Many small counters in one key | `BITFIELD key INCRBY u8 #3 1` |

**Memory math:** 10 million users take 10,000,000 bits, which is **~1.2 MB** per bitmap.
The same data in a Set of IDs needs tens of megabytes.

## When to use something else

- **IDs are sparse or not integers** (UUIDs, emails): a bitmap would need huge, mostly
  empty offsets. Use a **Set**, or a **HyperLogLog** for counting only.
- **You need the members back as a list:** bitmaps answer counts and yes/no checks, not
  "list everyone", although `BITPOS` can find the first set or clear bit.

## Key commands

| Command | Purpose |
|---|---|
| `SETBIT key offset 0\|1` / `GETBIT key offset` | Writes or reads one bit |
| `BITCOUNT key [start end [BYTE\|BIT]]` | Counts set bits |
| `BITOP AND\|OR\|XOR\|NOT dest key [key ...]` | Combines bitmaps (`NOT` takes a single source key) |
| `BITPOS key 0\|1 [start [end [BYTE\|BIT]]]` | Finds the first 0 or 1 bit |
| `BITFIELD key [GET type off] [SET type off val] [INCRBY type off n] [OVERFLOW WRAP\|SAT\|FAIL]` | Reads and writes packed integers |
| `BITFIELD_RO` | Read-only `BITFIELD`, which is safe on replicas |

Offsets in `BITFIELD` can be absolute bit positions (`100`) or type-multiples (`#3`, which
means "the 4th integer of this width").

## Try it in valkey-cli

```text
> SETBIT dau:2026-12-15 1001 1
> SETBIT dau:2026-12-15 1002 1
> SETBIT dau:2026-12-16 1001 1
> BITOP AND active:both dau:2026-12-15 dau:2026-12-16
> BITCOUNT active:both
(integer) 1
> BITFIELD counters INCRBY u8 #0 250 INCRBY u8 #0 10
1) (integer) 250
2) (integer) 4                      # u8 wrapped around (default OVERFLOW WRAP)
> BITFIELD counters OVERFLOW SAT INCRBY u8 #1 300
1) (integer) 255                    # saturated at the max
```
