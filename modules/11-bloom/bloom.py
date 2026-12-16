"""Module 11 - Bloom filter module. Run: python modules/11-bloom/bloom.py"""

# %% [markdown]
# # Module 11 - Bloom Filters
#
# This lab covers:
#
# 1. **Username availability**: skip the database for names that are definitely free
# 2. **Measure the false-positive rate** against what you configured
# 3. **Feed de-duplication**: don't show users posts they've already seen
# 4. **Memory**: Bloom filter vs Set
# 5. **Scaling vs non-scaling** filters

# %%
import os

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)

if "bf" not in {m["name"] for m in r.module_list()}:
    raise SystemExit("The Bloom module isn't loaded. See modules/00-setup/README.md")

bf = r.bf()  # Bloom filter command helper
PREFIX = "workshop:bloom:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)

# %% [markdown]
# ## 1. Username availability
#
# Every sign-up form asks "is this username taken?" Most attempted names are **free**,
# and for those the Bloom filter answers "definitely not taken" from memory, so the
# database isn't queried. Only a "maybe" falls through to the database.

# %%
taken = PREFIX + "usernames"
bf.create(taken, 0.001, 100_000)  # 0.1% false positives, sized for 100k names

existing = ["ada", "linus", "grace", "guido", "ken", "barbara", "margaret", "dennis"]
bf.madd(taken, *existing)

db_queries = 0


def database_has(name: str) -> bool:
    global db_queries
    db_queries += 1
    return name in existing  # stands in for SELECT 1 FROM users WHERE name = ?


def is_available(name: str) -> bool:
    if not bf.exists(taken, name):
        return True  # Bloom says "definitely not seen", so no DB call is needed
    return not database_has(name)  # "maybe": confirm with the source of truth


for name in ["ada", "valkey_fan", "grace", "new_user_123", "tanzu_dev"]:
    print(f"{name:<14} available={is_available(name)}")
print(f"\ndatabase queries: {db_queries} of 5 checks")

# %% [markdown]
# ## 2. Measure the false-positive rate
#
# Create a filter with a 1% error rate for 10,000 items, add 10,000 items, then test
# 10,000 items that were **never** added. Roughly 1% should wrongly return "maybe".

# %%
fp_filter = PREFIX + "fp-test"
bf.create(fp_filter, 0.01, 10_000)
for start in range(0, 10_000, 1_000):
    bf.madd(fp_filter, *[f"member-{i}" for i in range(start, start + 1_000)])

false_positives = 0
for start in range(0, 10_000, 1_000):
    results = bf.mexists(fp_filter, *[f"stranger-{i}" for i in range(start, start + 1_000)])
    false_positives += sum(results)

print(f"configured error rate: 1.00%")
print(f"measured false-positive rate: {false_positives / 10_000:.2%}")
print("false negatives: impossible (every added member returns 1)")
print("all members found:", all(bf.mexists(fp_filter, *[f"member-{i}" for i in range(1_000)])))

# %% [markdown]
# ## 3. Feed de-duplication
#
# Keep one filter per user, holding the post IDs they've seen. When building the feed,
# skip anything the filter says they've seen. An occasional false positive only means
# one fresh post gets skipped, which is acceptable for a feed.

# %%
seen = PREFIX + "seen:user:7"
bf.insert(seen, ["post:1", "post:2", "post:3"], capacity=10_000, error=0.01)

candidates = ["post:2", "post:4", "post:3", "post:5", "post:6"]
flags = bf.mexists(seen, *candidates)
fresh = [p for p, was_seen in zip(candidates, flags) if not was_seen]
print("fresh posts to show:", fresh)
bf.madd(seen, *fresh)  # now mark them as seen
print("items recorded:", bf.card(seen))

# %% [markdown]
# ## 4. Memory: Bloom filter vs Set
#
# Load the same 100,000 URLs into a Set and into a Bloom filter with a 1% error rate.

# %%
urls_set, urls_bf = PREFIX + "urls:set", PREFIX + "urls:bf"
bf.create(urls_bf, 0.01, 100_000)
for start in range(0, 100_000, 5_000):
    batch = [f"https://example.com/articles/{i}?ref=newsletter" for i in range(start, start + 5_000)]
    with r.pipeline(transaction=False) as pipe:
        pipe.sadd(urls_set, *batch)
        pipe.execute_command("BF.MADD", urls_bf, *batch)
        pipe.execute()

print(f"Set:   {r.memory_usage(urls_set):>12,} bytes (exact)")
print(f"Bloom: {r.memory_usage(urls_bf):>12,} bytes (1% false positives)")

# %% [markdown]
# ## 5. Scaling vs non-scaling filters
#
# By default, a full filter **adds a sub-filter**, each `EXPANSION` times larger, so
# writes never fail. A `NONSCALING` filter has a fixed size and rejects adds once it's
# full. Use it when you need strictly bounded memory.

# %%
scaling = PREFIX + "scaling"
bf.create(scaling, 0.01, 1_000, expansion=2)
bf.madd(scaling, *[f"i{i}" for i in range(5_000)])  # 5x the initial capacity
info = bf.info(scaling)
print(f"scaling filter: capacity={info.capacity} sub-filters={info.filterNum} "
      f"items={info.insertedNum} bytes={info.size}")

fixed = PREFIX + "fixed"
r.execute_command("BF.RESERVE", fixed, 0.01, 100, "NONSCALING")
try:
    for i in range(200):
        bf.add(fixed, f"i{i}")
except valkey.ResponseError as err:
    print(f"non-scaling filter rejected item #{i}: {err}")

# %% [markdown]
# Notice that `items` in the scaling filter is slightly **below** 5,000. A few adds
# returned "already present" because of false positives. A Bloom filter counts
# *probably-new* items, not exact ones.

# %% [markdown]
# ## Clean up

# %%
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done.")
