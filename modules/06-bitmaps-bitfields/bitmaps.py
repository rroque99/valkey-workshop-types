"""Module 06 - Bitmaps and Bitfields. Run: python modules/06-bitmaps-bitfields/bitmaps.py"""

# %% [markdown]
# # Module 06 - Bitmaps and Bitfields
#
# This lab covers:
#
# 1. **Daily active users** with one bit per user ID
# 2. **Retention** with `BITOP AND` / `OR` / `DIFF`
# 3. **Feature flags** per user
# 4. **Packed counters** with `BITFIELD`, including overflow control
# 5. Memory compared with a Set

# %%
import os
import random

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)

PREFIX = "workshop:bits:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)

random.seed(7)

# %% [markdown]
# ## 1. Daily active users
#
# The offset is the user's integer ID, and bit = 1 means "active that day".

# %%
days = ["2026-12-14", "2026-12-15", "2026-12-16"]
USERS = 10_000

with r.pipeline(transaction=False) as pipe:
    for day in days:
        for uid in random.sample(range(USERS), 3_000):  # 3,000 random actives per day
            pipe.setbit(f"{PREFIX}dau:{day}", uid, 1)
    # make user 42 active every day for the demo
    for day in days:
        pipe.setbit(f"{PREFIX}dau:{day}", 42, 1)
    pipe.execute()

for day in days:
    print(f"{day}: {r.bitcount(f'{PREFIX}dau:{day}'):>5} active users")

print("was user 42 active on 12-15?", bool(r.getbit(f"{PREFIX}dau:2026-12-15", 42)))

# %% [markdown]
# ## 2. Retention with BITOP
#
# - **AND**: users active on *every* day
# - **OR**: users active on *any* day (the 3-day unique actives)
# - **AND + NOT**: users active on day 1 but on **neither** later day ("churned after day 1")
#
# `BITOP NOT` flips every bit up to the end of the string, so the bitmaps should all
# have the same length. Setting the last user's bit to 0 pads every bitmap to the same size.

# %%
keys = [f"{PREFIX}dau:{d}" for d in days]
for k in keys:
    r.setbit(k, USERS - 1, r.getbit(k, USERS - 1))  # pad all bitmaps to the same length

r.bitop("AND", PREFIX + "active:all-3-days", *keys)
r.bitop("OR", PREFIX + "active:any-day", *keys)

# churned = day1 AND NOT (day2 OR day3)
r.bitop("OR", PREFIX + "tmp:later", keys[1], keys[2])
r.bitop("NOT", PREFIX + "tmp:not-later", PREFIX + "tmp:later")
r.bitop("AND", PREFIX + "churned:after-day1", keys[0], PREFIX + "tmp:not-later")

print("active all 3 days:  ", r.bitcount(PREFIX + "active:all-3-days"))
print("active on any day:  ", r.bitcount(PREFIX + "active:any-day"))
print("only active day 1:  ", r.bitcount(PREFIX + "churned:after-day1"))
print("first all-3-day user ID:", r.bitpos(PREFIX + "active:all-3-days", 1))

# %% [markdown]
# ## 3. Feature flags
#
# Keep one bitmap per feature, with a bit per user. Checking a flag is a single `GETBIT`,
# and `BITCOUNT` tells you how many users have it.

# %%
beta = PREFIX + "flag:new-checkout"
for uid in (7, 42, 1001):
    r.setbit(beta, uid, 1)


def has_feature(uid: int) -> bool:
    return r.getbit(beta, uid) == 1


print({uid: has_feature(uid) for uid in (7, 8, 42)})
print("users in beta:", r.bitcount(beta))

# %% [markdown]
# ## 4. Packed counters with BITFIELD
#
# Suppose we want an **hourly** request counter for one API key. That's 24 counters, each
# fitting in 16 bits (max 65,535). `BITFIELD` packs all of them into at most **48 bytes**
# (24 × 2) under a single key. `#h` addresses the h-th `u16`. The string only grows as far
# as the highest hour written so far.

# %%
hourly = PREFIX + "api:key-abc:hourly"
for hour, hits in [(9, 120), (10, 340), (10, 15), (11, 80)]:
    r.bitfield(hourly).incrby("u16", f"#{hour}", hits).execute()

counts = r.bitfield_ro(hourly, "u16", "#9", items=[("u16", "#10"), ("u16", "#11")])
print("hits 09h/10h/11h:", counts)
print("bytes used:", r.strlen(hourly))

# %% [markdown]
# ### Overflow control
#
# Bitfield integers have a fixed width. `OVERFLOW` decides what happens at the limit:
#
# - `WRAP` (default): wrap around, like C integer arithmetic
# - `SAT`: saturate at the min or max
# - `FAIL`: refuse the operation and return `None`

# %%
c = PREFIX + "overflow-demo"
print("WRAP u8 250+10:", r.bitfield(c).overflow("WRAP").incrby("u8", "#0", 250).incrby("u8", "#0", 10).execute())
print("SAT  u8 250+10:", r.bitfield(c).overflow("SAT").incrby("u8", "#1", 250).incrby("u8", "#1", 10).execute())
print("FAIL u8 250+10:", r.bitfield(c).overflow("FAIL").incrby("u8", "#2", 250).incrby("u8", "#2", 10).execute())

# %% [markdown]
# ## 5. Memory: bitmap vs Set
#
# Each daily bitmap covers 10,000 user IDs: 10,000 bits is 1,250 bytes of data, plus a
# little allocator overhead. A Set holding the same 3,000 IDs is roughly 50 times larger.
# The bitmap's size depends only on the highest user ID, not on how many users are active.

# %%
day_bitmap = f"{PREFIX}dau:2026-12-15"
as_set = PREFIX + "dau-set:2026-12-15"
ids = [i for i in range(USERS) if r.getbit(day_bitmap, i)]
r.sadd(as_set, *ids)
print(f"bitmap: {r.memory_usage(day_bitmap):>7,} bytes  ({len(ids):,} users set)")
print(f"set:    {r.memory_usage(as_set):>7,} bytes")

# %% [markdown]
# ## Clean up

# %%
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done.")
