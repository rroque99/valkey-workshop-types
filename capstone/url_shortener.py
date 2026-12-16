"""Capstone - URL shortener with analytics. Run: python capstone/url_shortener.py"""

# %% [markdown]
# # Capstone - "snip", a URL Shortener with Analytics
#
# Each feature uses the data type that fits it best. The README explains the
# architecture, the key layout, and why each data type was chosen.

# %%
import os
import random
import secrets
import string
import time

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)
x = r.execute_command

if "bf" not in {m["name"] for m in r.module_list()}:
    raise SystemExit("The capstone uses the Bloom module. See modules/00-setup/README.md")

P = "workshop:snip:"
for key in r.scan_iter(match=P + "*", count=500):
    r.unlink(key)

CODES_BLOOM = P + "codes:bloom"
CLICKS = P + "clicks"
TOP = P + "top-links"
TODAY = "2026-12-15"

r.bf().create(CODES_BLOOM, 0.001, 1_000_000)
r.xgroup_create(CLICKS, "analytics", id="$", mkstream=True)

# %% [markdown]
# ## Creating short links
#
# 1. **Rate limit** with `INCREX`: at most 5 creations per user per minute
# 2. Generate a random code and **pre-check it with the Bloom filter**. "Probably taken" means
#    we just generate another code; "definitely free" means it is worth trying to claim
# 3. `SET code url NX` claims the code atomically. It is the source of truth: if another
#    request claimed the code first, `SET NX` fails and we try another code
# 4. Store metadata in a **Hash**, and index the link under its owner in a **Sorted Set**

# %%
class RateLimited(Exception):
    pass


def new_code(n: int = 6) -> str:
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(n))


def shorten(owner: str, url: str, title: str) -> str:
    _, applied = x("INCREX", f"{P}rl:create:{owner}", "EX", 60, "ENX", "BYINT", 1, "UBOUND", 5)
    if int(applied) == 0:
        raise RateLimited(f"{owner} exceeded 5 links/minute")

    for _ in range(10):
        code = new_code()
        if x("BF.EXISTS", CODES_BLOOM, code):  # "maybe taken": skip without touching the DB
            continue
        if r.set(f"{P}link:{code}", url, nx=True):  # atomic claim
            break
    else:
        raise RuntimeError("could not allocate a code")

    now = time.time()
    with r.pipeline(transaction=True) as pipe:
        pipe.execute_command("BF.ADD", CODES_BLOOM, code)
        pipe.hset(f"{P}meta:{code}", mapping={"owner": owner, "title": title, "url": url,
                                              "created": int(now), "clicks": 0})
        pipe.zadd(f"{P}owner:{owner}:links", {code: now})
        pipe.execute()
    return code


links = {}
for owner, url, title in [
    ("ada", "https://valkey.io/topics/path-hashes/", "Path Hash docs"),
    ("ada", "https://valkey.io/blog/valkey-9.2-release/", "Valkey 9.2 release"),
    ("ada", "https://techdocs.broadcom.com/", "Tanzu docs"),
    ("linus", "https://valkey.io/commands/", "Command reference"),
]:
    code = shorten(owner, url, title)
    links[code] = title
    print(f"snip.ly/{code}  ->  {title}")

# The rate limit in action
try:
    for i in range(10):
        shorten("spammer", f"https://example.com/{i}", "spam")
except RateLimited as err:
    print(f"\nrate limited after {i} links: {err}")

print("\nada's links, newest first:", r.zrange(f"{P}owner:ada:links", 0, -1, desc=True))

# %% [markdown]
# ## Redirects: the hot path
#
# A redirect is one `GET` plus one `XADD` (pipelined into a single round trip). Analytics
# are **not** computed here.

# %%
def redirect(code: str, visitor_id: int, country: str) -> str | None:
    with r.pipeline(transaction=False) as pipe:
        pipe.get(f"{P}link:{code}")
        pipe.xadd(CLICKS, {"code": code, "visitor": visitor_id, "country": country, "ts": int(time.time())},
                  maxlen=100_000, approximate=True)
        url, _ = pipe.execute()
    return url


random.seed(42)
codes = list(links)
weights = [8, 5, 2, 1]  # make some links more popular than others
for _ in range(2_000):
    code = random.choices(codes, weights)[0]
    redirect(code, visitor_id=random.randint(1, 600), country=random.choice(["US", "DE", "IN", "BR", "JP"]))

print("click events queued in the stream:", r.xlen(CLICKS))

# %% [markdown]
# ## The analytics worker (consumer group)
#
# The worker reads batches from the stream and updates:
#
# - the **top-links** Sorted Set (`ZINCRBY`)
# - a **HyperLogLog** of unique visitors per link (`PFADD`)
# - a **Bitmap** of daily active visitors (`SETBIT` on the visitor's integer ID)
# - the click counter in each link's **Hash** (`HINCRBY`)
#
# Then it acknowledges **and deletes** processed events with `XACKDEL` (9.2), so the
# stream doesn't grow without bound.

# %%
def analytics_worker(consumer: str, batch: int = 200) -> int:
    processed = 0
    while True:
        resp = r.xreadgroup("analytics", consumer, {CLICKS: ">"}, count=batch, block=200)
        if not resp:
            return processed
        entries = resp[0][1]
        with r.pipeline(transaction=False) as pipe:
            for _, ev in entries:
                pipe.zincrby(TOP, 1, ev["code"])
                pipe.pfadd(f"{P}uniques:{ev['code']}", ev["visitor"])
                pipe.setbit(f"{P}dau:{TODAY}", int(ev["visitor"]), 1)
                pipe.hincrby(f"{P}meta:{ev['code']}", "clicks", 1)
            ids = [eid for eid, _ in entries]
            pipe.execute_command("XACKDEL", CLICKS, "analytics", "IDS", len(ids), *ids)
            pipe.execute()
        processed += len(entries)


print("events processed:", analytics_worker("worker-1"))
print("stream length after XACKDEL:", r.xlen(CLICKS))

# %% [markdown]
# ## The dashboard

# %%
print(f"{'rank':<5}{'link':<22}{'clicks':>7}{'uniques':>9}")
for rank, (code, clicks) in enumerate(r.zrange(TOP, 0, -1, desc=True, withscores=True), start=1):
    print(f"#{rank:<4}{links[code]:<22}{int(clicks):>7}{r.pfcount(f'{P}uniques:{code}'):>9}")

print(f"\ndaily active visitors ({TODAY}):", r.bitcount(f"{P}dau:{TODAY}"))
top_code = r.zrange(TOP, 0, 0, desc=True)[0]
print(f"metadata for the top link:", r.hgetall(f"{P}meta:{top_code}"))

# %% [markdown]
# ## Memory by data type

# %%
rows = []
for key in r.scan_iter(match=P + "*"):
    rows.append((r.type(key), r.memory_usage(key) or 0))
by_type: dict[str, list[int]] = {}
for t, mem in rows:
    by_type.setdefault(t, []).append(mem)
for t, mems in sorted(by_type.items()):
    print(f"{t:<10} keys={len(mems):<4} bytes={sum(mems):>9,}")

# %% [markdown]
# ## Clean up

# %%
for key in r.scan_iter(match=P + "*"):
    r.unlink(key)
print("Done.")
