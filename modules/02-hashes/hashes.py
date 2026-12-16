"""Module 02 - Hashes. Run: python modules/02-hashes/hashes.py"""

# %% [markdown]
# # Module 02 - Hashes
#
# This lab covers:
#
# 1. Hashes as **objects**, with partial reads and updates
# 2. **Grouped counters** with `HINCRBY`
# 3. **Per-field expiration** (Valkey 9.0+), using a login session whose parts expire on different schedules
# 4. The **`HSET` clears the TTL** gotcha and how `KEEPTTL` avoids it
# 5. The 9.2 **listpack encoding for hashes with field TTLs**

# %%
import os
import time

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)
x = r.execute_command  # shorthand for commands the client has no helper for

PREFIX = "workshop:hashes:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)

# %% [markdown]
# ## 1. A hash as an object

# %%
user = PREFIX + "user:1001"
r.hset(user, mapping={"name": "Ada Lovelace", "email": "ada@example.com", "plan": "free", "logins": 0})

print("HGETALL:", r.hgetall(user))
print("HMGET name, plan:", r.hmget(user, "name", "plan"))

# Update a single field. The rest of the object is untouched.
r.hset(user, "plan", "pro")
r.hincrby(user, "logins", 1)
print("after upgrade + login:", r.hgetall(user))
print("HEXISTS phone:", r.hexists(user, "phone"), "| HLEN:", r.hlen(user))

# %% [markdown]
# ## 2. Grouped counters
#
# One hash per day holds every metric for that day, instead of one key per metric. Fewer
# keys mean less overhead, and `HGETALL` returns the whole dashboard in one round trip.

# %%
day = PREFIX + "stats:2026-12-15"
for event in ["signup", "login", "login", "purchase", "login"]:
    r.hincrby(day, event, 1)
r.hincrbyfloat(day, "revenue", 19.99)
print(r.hgetall(day))

# %% [markdown]
# ## 3. Per-field expiration: a login session
#
# A session hash has fields with different lifetimes:
#
# | Field | Lifetime |
# |---|---|
# | `user_id`, `role` | the whole session (30 min) |
# | `csrf_token` | 2 seconds (short so you can watch it expire in the demo) |
# | `mfa_verified` | 1 second (step-up authentication that goes stale quickly) |
#
# Before field TTLs existed, this needed several keys or app-side timestamp checks.

# %%
session = PREFIX + "session:abc123"

# HSETEX sets fields and their TTL in a single command
r.hsetex(session, mapping={"user_id": "1001", "role": "admin"}, ex=1800)
x("HSETEX", session, "EX", 2, "FIELDS", 1, "csrf_token", "9f8e7d")
x("HSETEX", session, "PX", 1000, "FIELDS", 1, "mfa_verified", "yes")

fields = ["user_id", "role", "csrf_token", "mfa_verified"]
print("HTTL:", dict(zip(fields, x("HTTL", session, "FIELDS", len(fields), *fields))))
print("now:      ", r.hgetall(session))
time.sleep(1.2)
print("after 1.2s:", r.hgetall(session))
time.sleep(1.0)
print("after 2.2s:", r.hgetall(session))

# %% [markdown]
# ### Sliding expiration with `HGETEX`
#
# `HGETEX` reads fields **and** resets their TTL in the same command, which is ideal for
# "extend the session on every request".

# %%
print("before:", x("HTTL", session, "FIELDS", 1, "user_id"))
print("HGETEX EX 3600:", x("HGETEX", session, "EX", 3600, "FIELDS", 1, "user_id"))
print("after: ", x("HTTL", session, "FIELDS", 1, "user_id"))

# HPERSIST removes the TTL from a field; HEXPIRE adds one to an existing field
print("HPERSIST role:", x("HPERSIST", session, "FIELDS", 1, "role"), "->", x("HTTL", session, "FIELDS", 1, "role"))
print("HEXPIRE role 60:", x("HEXPIRE", session, 60, "FIELDS", 1, "role"), "->", x("HTTL", session, "FIELDS", 1, "role"))

# %% [markdown]
# ### Read-and-delete with `HGETDEL` (9.1+)
#
# This is useful for one-time values such as a password-reset code: read it and remove
# it atomically so nobody can use it twice.

# %%
x("HSETEX", session, "EX", 300, "FIELDS", 1, "reset_code", "884213")
print("HGETDEL reset_code:", x("HGETDEL", session, "FIELDS", 1, "reset_code"))
print("HGETDEL again:     ", x("HGETDEL", session, "FIELDS", 1, "reset_code"))

# %% [markdown]
# ## 4. Gotcha: plain `HSET` makes a volatile field permanent
#
# Overwriting a field with `HSET` removes its TTL. If the field should keep expiring, use
# `HSETEX ... KEEPTTL`.

# %%
x("HSETEX", session, "EX", 600, "FIELDS", 1, "theme", "dark")
print("TTL after HSETEX EX 600:  ", x("HTTL", session, "FIELDS", 1, "theme"))

r.hset(session, "theme", "light")
print("TTL after plain HSET:     ", x("HTTL", session, "FIELDS", 1, "theme"), "  <- -1 means no TTL")

x("HEXPIRE", session, 600, "FIELDS", 1, "theme")
x("HSETEX", session, "KEEPTTL", "FIELDS", 1, "theme", "solarized")
print("TTL after HSETEX KEEPTTL: ", x("HTTL", session, "FIELDS", 1, "theme"), " <- TTL kept")

# %% [markdown]
# ## 5. Encodings: listpack vs hashtable
#
# Small hashes use the compact `listpack` encoding. In **Valkey 9.2**, adding field TTLs
# no longer forces a conversion to `hashtable`, so small session hashes stay compact.
# Once a hash has more than `hash-max-listpack-entries` fields, or any value longer than
# `hash-max-listpack-value` bytes, it converts to a hashtable. The Tanzu Valkey
# `valkey.conf` sets these to 512 fields and 64 bytes. The code below reads the live values.

# %%
small = PREFIX + "enc:small"
r.hset(small, mapping={"f1": "v1", "f2": "v2", "f3": "v3"})
x("HEXPIRE", small, 1000, "FIELDS", 1, "f1")
print("3 fields, 1 with TTL  ->", r.object("encoding", small), f"({r.memory_usage(small)} bytes)")

limits = r.config_get("hash-max-listpack-*")
max_entries = int(limits["hash-max-listpack-entries"])
print("thresholds:", limits)

big = PREFIX + "enc:big"
r.hset(big, mapping={f"f{i}": "v" for i in range(max_entries)})
print(f"{max_entries} fields            ->", r.object("encoding", big), f"({r.memory_usage(big)} bytes)")
r.hset(big, "one-more", "v")
print(f"{max_entries + 1} fields            ->", r.object("encoding", big), f"({r.memory_usage(big)} bytes)")

long_value = PREFIX + "enc:longvalue"
r.hset(long_value, "bio", "x" * 100)
print("1 field, 100-byte value ->", r.object("encoding", long_value))

# %% [markdown]
# ## Clean up

# %%
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done.")
