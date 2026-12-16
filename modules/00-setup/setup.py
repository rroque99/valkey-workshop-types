"""Module 00 - Setup and orientation. Run: python modules/00-setup/setup.py"""

# %% [markdown]
# # Module 00 - Setup and Orientation
#
# This lab checks that you can reach Tanzu Valkey from Python and introduces the
# commands that work on every data type: `TYPE`, `OBJECT ENCODING`,
# `MEMORY USAGE`, `EXPIRE`/`TTL`, and `SCAN`.

# %% [markdown]
# ## Connect
#
# `decode_responses=True` makes the client return Python `str` values instead of `bytes`.
# Every lab in this workshop uses the same connection code. The host and port come from
# environment variables, so the code works both locally and inside the Jupyter container.

# %%
import os
import time

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)

print("PING ->", r.ping())
info = r.info("server")
print("Valkey version:", info["valkey_version"])
print("Server mode:   ", info.get("server_mode", "standalone"))

# %% [markdown]
# ## Which modules are loaded?
#
# Tanzu Valkey ships JSON, Bloom, and Search modules inside the image. The workshop's
# `docker compose` setup loads them at startup.

# %%
modules = {m["name"]: m["ver"] for m in r.module_list()}
for name, label in [("json", "Valkey JSON"), ("bf", "Valkey Bloom"), ("search", "Valkey Search")]:
    status = f"loaded (version {modules[name]})" if name in modules else "NOT loaded"
    print(f"{label:<14} {status}")

# %% [markdown]
# ## Start clean
#
# Each lab deletes its own keys under `workshop:<module>:*` before it starts.
# `scan_iter` walks the keyspace incrementally, which is safe to run on a busy server.
# `KEYS *` blocks the server while it runs, so never use it in production.

# %%
PREFIX = "workshop:setup:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)

# %% [markdown]
# ## TYPE, OBJECT ENCODING, MEMORY USAGE
#
# Every value has a **type**, which decides the commands you can use on it, and an
# **encoding**, which is how Valkey stores it in memory. Valkey picks a compact encoding
# for small values and switches to a scalable encoding as they grow.

# %%
r.set(PREFIX + "greeting", "hello")
r.set(PREFIX + "counter", 42)
r.hset(PREFIX + "user:1", mapping={"name": "Ada", "lang": "python"})
r.rpush(PREFIX + "queue", "job-1", "job-2")
r.sadd(PREFIX + "tags", "fast", "open-source")
r.zadd(PREFIX + "scores", {"ada": 100, "linus": 90})

print(f"{'key':<28}{'TYPE':<8}{'ENCODING':<12}{'BYTES':>6}")
for key in sorted(r.scan_iter(match=PREFIX + "*")):
    print(f"{key:<28}{r.type(key):<8}{r.object('encoding', key):<12}{r.memory_usage(key):>6}")

# %% [markdown]
# Notice that `counter` is stored as `int` and `greeting` as `embstr`. Small hashes, sets,
# and sorted sets use the compact `listpack` encoding. Later modules show the point where
# each type converts to a larger encoding.

# %% [markdown]
# ## Expiration works on every key
#
# `EXPIRE` sets a time-to-live in seconds. `TTL` returns the seconds remaining, `-1` for a
# key with no TTL, or `-2` for a key that doesn't exist. `SET ... EX` sets the value and
# the TTL in a single command.

# %%
r.set(PREFIX + "otp", "731904", ex=2)
print("TTL right after SET EX 2:", r.ttl(PREFIX + "otp"))
r.persist(PREFIX + "otp")
print("TTL after PERSIST:      ", r.ttl(PREFIX + "otp"))
r.pexpire(PREFIX + "otp", 300)
time.sleep(0.4)
print("EXISTS after 400ms:     ", r.exists(PREFIX + "otp"))
print("TTL of missing key:     ", r.ttl(PREFIX + "otp"))

# %% [markdown]
# ## Wrong type errors
#
# Commands are type-specific. Running a list command on a string fails with a clear
# `WRONGTYPE` error, and Valkey never silently converts one type to another.

# %%
try:
    r.lpush(PREFIX + "greeting", "oops")
except valkey.ResponseError as err:
    print("ResponseError:", err)

# %% [markdown]
# ## Clean up

# %%
deleted = sum(r.unlink(k) for k in r.scan_iter(match=PREFIX + "*"))
print(f"Deleted {deleted} keys. You're ready for Module 01.")
