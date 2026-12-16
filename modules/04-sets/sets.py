"""Module 04 - Sets. Run: python modules/04-sets/sets.py"""

# %% [markdown]
# # Module 04 - Sets
#
# This lab covers:
#
# 1. **Tagging** with automatic de-duplication
# 2. **Social graph math**: mutual follows and "people you may know"
# 3. **Unique daily visitors** and retention with `SINTERCARD`
# 4. **Random sampling** for a raffle
# 5. How the encoding changes as a set grows

# %%
import os

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)

PREFIX = "workshop:sets:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)

# %% [markdown]
# ## 1. Tagging
#
# `SADD` returns the number of members that were **new**. Duplicates are ignored, so you
# don't need to check whether a tag exists before adding it.

# %%
tags = PREFIX + "article:42:tags"
print("added:", r.sadd(tags, "python", "valkey", "caching"))
print("added again (dupes ignored):", r.sadd(tags, "python", "tutorial"))
print("tags:", sorted(r.smembers(tags)))
print("is tagged 'valkey'?", bool(r.sismember(tags, "valkey")))
print("check several:", dict(zip(["python", "java"], map(bool, r.smismember(tags, ["python", "java"])))))

# %% [markdown]
# ## 2. Social graph math
#
# Each user has a `following` set. Set algebra on the server answers graph questions
# without moving whole sets to the client.

# %%
follows = {
    "ada": {"linus", "grace", "guido", "margaret"},
    "linus": {"ada", "guido", "ken"},
    "grace": {"ada", "margaret", "ken", "barbara"},
}
for user, targets in follows.items():
    r.sadd(f"{PREFIX}following:{user}", *targets)

ada, linus, grace = (f"{PREFIX}following:{u}" for u in ("ada", "linus", "grace"))

print("ada & linus both follow:  ", sorted(r.sinter(ada, linus)))
print("followed by ada OR linus: ", sorted(r.sunion(ada, linus)))

# "People you may know" for ada: who grace follows that ada doesn't (excluding ada herself)
suggestions = set(r.sdiff(grace, ada)) - {"ada"}
print("suggestions for ada:      ", sorted(suggestions))

# Store the result server-side for later reuse
r.sinterstore(PREFIX + "mutual:ada:grace", ada, grace)
print("stored mutual follows:    ", sorted(r.smembers(PREFIX + "mutual:ada:grace")))

# %% [markdown]
# ## 3. Unique visitors and retention
#
# Add each visitor's ID to a per-day set. `SCARD` gives the exact unique count, and
# `SINTERCARD` counts users who visited on **both** days (retention) without returning
# the members.

# %%
r.sadd(PREFIX + "visitors:2026-12-14", *[f"u{i}" for i in range(0, 60)])
r.sadd(PREFIX + "visitors:2026-12-15", *[f"u{i}" for i in range(40, 120)])
r.sadd(PREFIX + "visitors:2026-12-15", "u40", "u41")  # repeat visits don't count twice

d1, d2 = PREFIX + "visitors:2026-12-14", PREFIX + "visitors:2026-12-15"
print("unique visitors 12-14:", r.scard(d1))
print("unique visitors 12-15:", r.scard(d2))
print("returning visitors:   ", r.sintercard(2, [d1, d2]))
print("new on 12-15:         ", len(r.sdiff(d2, d1)))

# %% [markdown]
# > At millions of visitors per day, these sets would use tens of megabytes.
# > Module 07 solves the same problem with a HyperLogLog in 12 KB.

# %% [markdown]
# ## 4. Random sampling: a raffle
#
# `SRANDMEMBER` picks members without removing them, which suits previews and sampling.
# `SPOP` picks **and removes** them, so nobody can win twice.

# %%
raffle = PREFIX + "raffle:entrants"
r.sadd(raffle, *[f"attendee-{i}" for i in range(1, 51)])
print("sample (not removed):", r.srandmember(raffle, 3))
winners = r.spop(raffle, 3)
print("winners (removed):   ", winners)
print("entrants left:       ", r.scard(raffle))

# %% [markdown]
# ## 5. Encodings
#
# Valkey picks the most compact representation for the set's contents and size:
#
# - `intset`: every member is an integer
# - `listpack`: a small set of strings
# - `hashtable`: a large set
#
# The thresholds come from `set-max-intset-entries`, `set-max-listpack-entries`, and
# `set-max-listpack-value`.

# %%
limits = r.config_get("set-max-*")
print("thresholds:", limits)

ints = PREFIX + "enc:ints"
r.sadd(ints, *range(100))
print("100 integers      ->", r.object("encoding", ints))

words = PREFIX + "enc:words"
r.sadd(words, *[f"w{i}" for i in range(100)])
print("100 strings       ->", r.object("encoding", words))

r.sadd(words, *[f"w{i}" for i in range(100, int(limits["set-max-listpack-entries"]) + 1)])
print(f"{r.scard(words)} strings       ->", r.object("encoding", words))

# %% [markdown]
# ## Clean up

# %%
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done.")
