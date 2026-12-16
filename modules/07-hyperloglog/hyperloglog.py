"""Module 07 - HyperLogLog. Run: python modules/07-hyperloglog/hyperloglog.py"""

# %% [markdown]
# # Module 07 - HyperLogLog
#
# This lab covers:
#
# 1. Counting **unique visitors** with `PFADD` / `PFCOUNT`
# 2. **Accuracy vs memory**: HyperLogLog compared with an exact Set at increasing scale
# 3. **Weekly rollups** with `PFMERGE`

# %%
import os

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)

PREFIX = "workshop:hll:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)

# %% [markdown]
# ## 1. Unique visitors
#
# `PFADD` returns `1` if adding the element changed the estimate, which normally means the
# element is new, and `0` otherwise. Repeat visits don't inflate the count.

# %%
uv = PREFIX + "uv:home:2026-12-15"
print("PFADD alice:", r.pfadd(uv, "alice"))
print("PFADD bob, carol:", r.pfadd(uv, "bob", "carol"))
print("PFADD alice again:", r.pfadd(uv, "alice"))
print("unique visitors:", r.pfcount(uv))

# %% [markdown]
# ## 2. Accuracy vs memory
#
# Add the same visitor IDs to an exact **Set** and to a **HyperLogLog**, then compare the
# counts and memory use at increasing scale. A pipeline batches the writes into a few
# round trips.

# %%
def load(n: int) -> tuple[str, str]:
    hll, exact = f"{PREFIX}cmp:hll:{n}", f"{PREFIX}cmp:set:{n}"
    batch = 5_000
    for start in range(0, n, batch):
        ids = [f"visitor-{i}" for i in range(start, min(start + batch, n))]
        with r.pipeline(transaction=False) as pipe:
            pipe.pfadd(hll, *ids)
            pipe.sadd(exact, *ids)
            pipe.execute()
    return hll, exact


print(f"{'actual':>9} | {'HLL estimate':>12} {'error':>7} {'HLL bytes':>10} | {'Set bytes':>11}")
for n in (1_000, 10_000, 100_000, 300_000):
    hll, exact = load(n)
    est = r.pfcount(hll)
    err = abs(est - n) / n * 100
    print(f"{n:>9,} | {est:>12,} {err:>6.2f}% {r.memory_usage(hll):>10,} | {r.memory_usage(exact):>11,}")

# %% [markdown]
# The HyperLogLog stays at **about 12 KB** while the Set grows linearly, and the error
# stays around 1%. At a billion visitors, a Set would need tens of gigabytes, while the
# HyperLogLog still needs 12 KB.

# %% [markdown]
# ## 3. Weekly rollups with PFMERGE
#
# Keep one HyperLogLog per day. `PFCOUNT` over several keys estimates the **union** on the
# fly, and `PFMERGE` stores the union for reuse. A visitor who came every day is counted
# once, which you can't get by adding up the daily counts.

# %%
days = ["mon", "tue", "wed", "thu", "fri"]
for i, day in enumerate(days):
    # each day: 2,000 visitors, overlapping heavily with the previous day
    r.pfadd(f"{PREFIX}uv:{day}", *[f"v{j}" for j in range(i * 500, i * 500 + 2_000)])

daily = {d: r.pfcount(f"{PREFIX}uv:{d}") for d in days}
print("daily uniques:", daily)
print("sum of daily (double counts!):", sum(daily.values()))

r.pfmerge(PREFIX + "uv:week", *[f"{PREFIX}uv:{d}" for d in days])
print("true weekly uniques (approx):", r.pfcount(PREFIX + "uv:week"), " (exact answer: 4,000)")

# %% [markdown]
# ## Clean up

# %%
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done.")
