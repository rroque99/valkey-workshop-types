"""Module 05 - Sorted Sets. Run: python modules/05-sorted-sets/sorted_sets.py"""

# %% [markdown]
# # Module 05 - Sorted Sets
#
# This lab covers:
#
# 1. A **game leaderboard**: top N, a player's rank, and "players around me"
# 2. A **priority queue** with `ZPOPMIN`
# 3. A **time index**: events in a time window, and delayed jobs
# 4. A **sliding-window rate limiter**
# 5. **Lexicographic autocomplete** with `BYLEX`
# 6. Combining leaderboards with `ZUNIONSTORE`
# 7. Encodings and the 9.2 score-bound change

# %%
import os
import time
import uuid

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)

PREFIX = "workshop:zsets:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)

# %% [markdown]
# ## 1. A game leaderboard

# %%
lb = PREFIX + "leaderboard:weekly"
r.zadd(lb, {"ada": 1200, "linus": 950, "grace": 1430, "guido": 1100, "ken": 870, "barbara": 1310})

# A player scores points: ZINCRBY is atomic, so concurrent updates are safe
r.zincrby(lb, 300, "linus")

print("Top 3:")
for pos, (player, score) in enumerate(r.zrange(lb, 0, 2, desc=True, withscores=True), start=1):
    print(f"  #{pos} {player:<8} {score:>6.0f}")

rank = r.zrevrank(lb, "ada")  # 0-based rank, highest score first
print(f"\nada is #{rank + 1} of {r.zcard(lb)} with {r.zscore(lb, 'ada'):.0f} points")

# "Players around me": two above and two below ada
around = r.zrange(lb, max(rank - 2, 0), rank + 2, desc=True, withscores=True)
print("around ada:", [(p, int(s)) for p, s in around])

print("players with 1000-1300 points:", r.zrange(lb, 1000, 1300, byscore=True))
print("count with >= 1200:", r.zcount(lb, 1200, "+inf"))

# %% [markdown]
# ### Only update when the score improves: `ZADD GT`
#
# `GT` updates a member only if the new score is **greater** than the current one, which
# is how you keep a "personal best" leaderboard. `LT` is the opposite.

# %%
best = PREFIX + "personal-best"
r.zadd(best, {"ada": 500})
r.zadd(best, {"ada": 420}, gt=True)  # ignored: lower than 500
r.zadd(best, {"ada": 610}, gt=True)  # applied
print("ada's personal best:", r.zscore(best, "ada"))

# %% [markdown]
# ## 2. A priority queue
#
# The score is the priority, where a lower score is more urgent. `ZPOPMIN` always takes
# the most urgent task. `BZPOPMIN` is the blocking version for workers.

# %%
tasks = PREFIX + "tasks"
r.zadd(tasks, {"send-newsletter": 5, "page-oncall": 0, "resize-images": 3, "rebuild-index": 5})
while (item := r.zpopmin(tasks)):
    (task, priority), = item
    print(f"priority {priority:.0f}: {task}")

# %% [markdown]
# ## 3. A time index and delayed jobs
#
# When the score is a Unix timestamp, the sorted set becomes a time-ordered index.
# `ZRANGE ... BYSCORE` returns everything inside a time window.

# %%
events = PREFIX + "events"
base = 1_765_800_000  # a fixed timestamp keeps the output repeatable
r.zadd(events, {f"event:{i}": base + i * 600 for i in range(12)})  # one event every 10 minutes

window_start, window_end = base + 3600, base + 5400  # minutes 60-90
print("events in window:", r.zrange(events, window_start, window_end, byscore=True))

# Delayed jobs: the score is "run at". A scheduler pops jobs whose time has come.
delayed = PREFIX + "delayed-jobs"
now = time.time()
r.zadd(delayed, {"send-reminder": now - 5, "retry-webhook": now - 1, "nightly-report": now + 3600})
due = r.zrange(delayed, "-inf", now, byscore=True)
print("due now:", due)
r.zrem(delayed, *due)
print("still scheduled:", r.zrange(delayed, 0, -1))

# %% [markdown]
# ## 4. A sliding-window rate limiter
#
# Allow at most **5 requests in any rolling 2-second window**. Each request adds a member
# scored by its timestamp. Old entries are trimmed with `ZREMRANGEBYSCORE`, and `ZCARD`
# counts what's left. Running everything in a `MULTI`/`EXEC` pipeline makes it atomic.
#
# Compare this with the *fixed*-window `INCREX` limiter in Module 01. The sliding window
# is smoother but stores one entry per request.

# %%
def sliding_allow(user: str, limit: int = 5, window_s: float = 2.0) -> bool:
    key = f"{PREFIX}rl:{user}"
    now = time.time()
    with r.pipeline(transaction=True) as pipe:
        pipe.zremrangebyscore(key, "-inf", now - window_s)
        pipe.zadd(key, {f"{now}-{uuid.uuid4().hex[:6]}": now})
        pipe.zcard(key)
        pipe.expire(key, int(window_s) + 1)
        _, _, count, _ = pipe.execute()
    if count > limit:
        r.zremrangebyrank(key, -1, -1)  # don't count the rejected request
        return False
    return True


results = []
for i in range(8):
    results.append("ok" if sliding_allow("bob") else "429")
    time.sleep(0.1)
print("burst of 8:", results)
time.sleep(2.0)
print("after the window slides:", "ok" if sliding_allow("bob") else "429")

# %% [markdown]
# ## 5. Lexicographic autocomplete
#
# When every member has the **same score**, members are ordered lexicographically, and
# `BYLEX` ranges act as prefix queries. `[` means inclusive and `(` means exclusive.
# `\xff` is a byte that sorts after any ASCII character, so `[pre` to `[pre\xff` covers
# everything that starts with `pre`.

# %%
names = PREFIX + "autocomplete:cities"
r.zadd(names, {c: 0 for c in ["boston", "boulder", "bozeman", "brooklyn", "buffalo", "berlin", "bogota"]})


def complete(prefix: str, limit: int = 5) -> list[str]:
    return r.zrange(names, f"[{prefix}", f"[{prefix}\xff", bylex=True, offset=0, num=limit)


print("bo  ->", complete("bo"))
print("bou ->", complete("bou"))
print("lex count b..c:", r.zlexcount(names, "[b", "(c"))

# %% [markdown]
# > For hierarchical paths (`/api/v2/...`) and **longest**-prefix matching, Module 13's
# > Path Hash type is purpose-built and much simpler.

# %% [markdown]
# ## 6. Combining leaderboards
#
# `ZUNIONSTORE` merges several sorted sets and sums scores by default (`AGGREGATE MAX`
# and `MIN` are also available). `WEIGHTS` scales each input set before merging.

# %%
r.zadd(PREFIX + "lb:mon", {"ada": 100, "linus": 80})
r.zadd(PREFIX + "lb:tue", {"ada": 50, "grace": 120})
r.zunionstore(PREFIX + "lb:week", [PREFIX + "lb:mon", PREFIX + "lb:tue"])
print("weekly total:", r.zrange(PREFIX + "lb:week", 0, -1, desc=True, withscores=True))

r.zunionstore(PREFIX + "lb:weighted", {PREFIX + "lb:mon": 1, PREFIX + "lb:tue": 2})
print("tue counts double:", r.zrange(PREFIX + "lb:weighted", 0, -1, desc=True, withscores=True))

# %% [markdown]
# ## 7. Encodings and the 9.2 score-bound change
#
# Small sorted sets use `listpack`. Past `zset-max-listpack-entries` members, they switch
# to the scalable encoding. Before 9.2, that encoding was a skiplist. **Valkey 9.2 uses a
# B+ tree**, which `OBJECT ENCODING` reports as `btree`.

# %%
limit = int(r.config_get("zset-max-listpack-entries")["zset-max-listpack-entries"])
big = PREFIX + "enc:big"
r.zadd(big, {f"m{i}": i for i in range(limit)})
print(f"{limit} members ->", r.object("encoding", big), f"({r.memory_usage(big)} bytes)")
r.zadd(big, {"one-more": limit})
print(f"{limit + 1} members ->", r.object("encoding", big), f"({r.memory_usage(big)} bytes)")

# 9.2: a bare "(" or an empty string is no longer accepted as a score bound
try:
    r.zcount(lb, "(", "+inf")
except valkey.ResponseError as err:
    print("ZCOUNT with bare '(':", err)
print("ZCOUNT with '(1000':  ", r.zcount(lb, "(1000", "+inf"))

# %% [markdown]
# ## Clean up

# %%
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done.")
