"""Module 01 - Strings. Run: python modules/01-strings/strings.py"""

# %% [markdown]
# # Module 01 - Strings
#
# This lab works through four practical patterns:
#
# 1. **Cache-aside** with a TTL
# 2. **Atomic counters**
# 3. **A safe distributed lock** using `SET NX` and the conditional delete commands `DELIFEQ` and `DELEX`
# 4. **A fixed-window rate limiter** using the 9.2 `INCREX` command
#
# It finishes with optimistic concurrency using `SET ... IFEQ`.

# %%
import json
import os
import time
import uuid

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)

PREFIX = "workshop:strings:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)
print("Connected to Valkey", r.info("server")["valkey_version"])

# %% [markdown]
# ## 1. Cache-aside
#
# Check the cache first. On a miss, compute the value from the slow source, then store it
# with a TTL so stale entries age out on their own.

# %%
def slow_product_lookup(product_id: int) -> dict:
    time.sleep(0.5)  # stands in for a database or API call
    return {"id": product_id, "name": f"Widget {product_id}", "price": 9.99}


def get_product(product_id: int) -> dict:
    key = f"{PREFIX}cache:product:{product_id}"
    cached = r.get(key)
    if cached is not None:
        return json.loads(cached)
    product = slow_product_lookup(product_id)
    r.set(key, json.dumps(product), ex=60)  # cache for 60 seconds
    return product


for attempt in (1, 2):
    start = time.perf_counter()
    product = get_product(42)
    print(f"attempt {attempt}: {product} in {(time.perf_counter() - start) * 1000:.1f} ms")

print("TTL remaining:", r.ttl(f"{PREFIX}cache:product:42"), "seconds")

# %% [markdown]
# The second call returns in under a millisecond because it never reaches the slow source.

# %% [markdown]
# ## 2. Atomic counters
#
# `INCR` is atomic, so many clients can increment the same key concurrently without
# losing updates and without a read-modify-write cycle. Valkey stores the counter with the
# compact `int` encoding.

# %%
views = PREFIX + "views:home"
for _ in range(5):
    r.incr(views)
r.incrby(views, 10)
print("views:", r.get(views), "| encoding:", r.object("encoding", views))

price = PREFIX + "price:btc"
r.set(price, "100.50")
print("after INCRBYFLOAT 0.25:", r.incrbyfloat(price, 0.25))

# MSET / MGET read and write several keys in one round trip
r.mset({PREFIX + "cfg:theme": "dark", PREFIX + "cfg:lang": "en"})
print("MGET:", r.mget(PREFIX + "cfg:theme", PREFIX + "cfg:lang", PREFIX + "cfg:missing"))

# %% [markdown]
# ## 3. A safe distributed lock
#
# **Acquire:** `SET lock <unique-token> NX EX 30` succeeds only if the lock key doesn't
# exist. The TTL guarantees the lock is released even if the holder crashes.
#
# **Release:** delete the key **only if it still holds your token**. If your work ran past
# the TTL, the lock may have expired and another worker may now hold it. A plain `DEL`
# would delete *their* lock.
#
# This check used to require a Lua script. Valkey 9.0 added `DELIFEQ`, and 9.2 added the
# more general `DELEX key IFEQ|IFNE value`.

# %%
lock_key = PREFIX + "lock:monthly-report"


def acquire(owner: str, ttl: int = 30) -> str | None:
    token = f"{owner}:{uuid.uuid4()}"
    return token if r.set(lock_key, token, nx=True, ex=ttl) else None


def release(token: str) -> bool:
    # DELEX deletes only if the current value equals our token (9.2)
    return r.execute_command("DELEX", lock_key, "IFEQ", token) == 1


token_a = acquire("worker-a")
token_b = acquire("worker-b")
print("worker-a acquired:", bool(token_a))
print("worker-b acquired:", bool(token_b), "(lock is already held)")

# worker-b cannot release a lock it doesn't own
print("worker-b release with a forged token:", release("worker-b:forged"))
print("worker-a release:", release(token_a))
print("lock exists after release:", bool(r.exists(lock_key)))

# %% [markdown]
# `DELIFEQ` (Valkey 9.0+) is equivalent to `DELEX ... IFEQ`:

# %%
token = acquire("worker-c")
print("DELIFEQ with the right token ->", r.execute_command("DELIFEQ", lock_key, token))

# %% [markdown]
# ## 4. Fixed-window rate limiter with INCREX (Valkey 9.2)
#
# The goal: allow **3 requests per 10-second window** per user.
#
# A single `INCREX` command handles everything:
#
# - `BYINT 1` increments by one
# - `UBOUND 3` refuses increments that would exceed 3
# - `EX 10 ENX` sets a 10-second TTL only if the key has none yet, so the window starts at
#   the first request and doesn't slide
#
# The reply is `[current_value, applied_increment]`. An applied increment of `0` means the
# request was over the limit.

# %%
def allow_request(user: str, limit: int = 3, window_s: int = 10) -> tuple[bool, int]:
    key = f"{PREFIX}rl:{user}"
    value, applied = r.execute_command(
        "INCREX", key, "EX", window_s, "ENX", "BYINT", 1, "UBOUND", limit
    )
    return int(applied) > 0, int(value)


for i in range(1, 6):
    allowed, count = allow_request("alice")
    print(f"request {i}: {'ALLOWED' if allowed else 'REJECTED (429)'}  count={count}")

print("window resets in", r.ttl(f"{PREFIX}rl:alice"), "seconds")

# %% [markdown]
# `SATURATE` clamps the value to the bound instead of rejecting the increment. That's
# useful for capped values such as a usage meter that should never pass 100%.

# %%
meter = PREFIX + "usage:percent"
print(r.execute_command("INCREX", meter, "BYINT", 70, "UBOUND", 100, "SATURATE"))
print(r.execute_command("INCREX", meter, "BYINT", 70, "UBOUND", 100, "SATURATE"))

# %% [markdown]
# ## 5. Optimistic concurrency with `SET ... IFEQ`
#
# `IFEQ` turns `SET` into compare-and-swap: the write happens only if the current value
# is the one you read. If another client changed the value in the meantime, you get
# `None` and can retry.

# %%
doc = PREFIX + "doc:readme"
r.set(doc, "v1: hello")

seen = r.get(doc)
r.set(doc, "v2: edited by someone else")  # a concurrent writer

result = r.execute_command("SET", doc, "v2: my edit", "IFEQ", seen)
print("my compare-and-swap succeeded?", result is not None)
print("current value:", r.get(doc))

# IFNE (9.2): write only if the value is NOT the given value (also matches a missing key)
print("SET IFNE same value ->", r.execute_command("SET", doc, "x", "IFNE", r.get(doc)))

# %% [markdown]
# ## Encodings at a glance

# %%
samples = {"int": 12345, "embstr": "short text", "raw": "x" * 100}
for name, value in samples.items():
    key = f"{PREFIX}enc:{name}"
    r.set(key, value)
    print(f"{name:<7} -> OBJECT ENCODING = {r.object('encoding', key)}")

# %% [markdown]
# ## Clean up

# %%
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done.")
