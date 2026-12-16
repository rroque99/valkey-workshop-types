"""Module 09 - Streams. Run: python modules/09-streams/streams.py"""

# %% [markdown]
# # Module 09 - Streams
#
# This lab builds an **order events pipeline**:
#
# 1. Append events with `XADD`, and read them back by range and by time
# 2. Two independent **consumer groups** (billing and analytics) read the same stream
# 3. Several **workers** in one group share the load, using threads
# 4. A worker crashes, and its pending entries are **reclaimed** with `XAUTOCLAIM`
# 5. **Self-cleaning queue** with 9.2's `XACKDEL ... ACKED`
# 6. Capping stream length with `MAXLEN`

# %%
import os
import threading
import time

import valkey

HOST = os.getenv("VALKEY_HOST", "localhost")
PORT = int(os.getenv("VALKEY_PORT", "6379"))
r = valkey.Valkey(host=HOST, port=PORT, decode_responses=True)
x = r.execute_command

PREFIX = "workshop:streams:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)

orders = PREFIX + "orders"

# %% [markdown]
# ## 1. Append and read
#
# `XADD` with ID `*` lets Valkey generate a time-based ID (`<unix-ms>-<sequence>`).
# Each entry is a small field/value map.

# %%
ids = []
for i in range(1, 7):
    entry_id = r.xadd(orders, {"order_id": 1000 + i, "status": "created", "amount": f"{i * 12.5:.2f}"})
    ids.append(entry_id)
print("appended IDs:", ids[:2], "...")
print("XLEN:", r.xlen(orders))

print("\nfirst 2 entries:")
for entry_id, fields in r.xrange(orders, "-", "+", count=2):
    print(" ", entry_id, fields)

print("\nlatest entry:", r.xrevrange(orders, "+", "-", count=1))

# IDs are timestamps, so you can range by time: "everything since <ms>"
since_ms = int(ids[3].split("-")[0])
print("entries from the 4th onward:", len(r.xrange(orders, min=str(since_ms))))

# %% [markdown]
# ## 2. Two independent consumer groups
#
# `billing` and `analytics` each get **every** entry. A group tracks its own position,
# so a slow analytics job never holds up billing.

# %%
r.xgroup_create(orders, "billing", id="0")
r.xgroup_create(orders, "analytics", id="0")

billing = r.xreadgroup("billing", "bill-1", {orders: ">"}, count=100)
analytics = r.xreadgroup("analytics", "an-1", {orders: ">"}, count=100)
print("billing got:  ", len(billing[0][1]), "entries")
print("analytics got:", len(analytics[0][1]), "entries")

# analytics processes everything and acknowledges
r.xack(orders, "analytics", *[eid for eid, _ in analytics[0][1]])
# billing acknowledges only the first 4
r.xack(orders, "billing", *[eid for eid, _ in billing[0][1][:4]])

for g in r.xinfo_groups(orders):
    print(f"group {g['name']:<10} pending={g['pending']}  last-delivered={g['last-delivered-id']}")

# %% [markdown]
# ## 3. Multiple workers in one group share the load
#
# Workers in the **same** group split the entries. Each entry is delivered to exactly one
# of them. Every thread uses its own connection, because `BLOCK` ties up the connection.

# %%
jobs = PREFIX + "jobs"
r.xgroup_create(jobs, "workers", id="$", mkstream=True)
handled: dict[str, list[str]] = {}


def worker(name: str) -> None:
    conn = valkey.Valkey(host=HOST, port=PORT, decode_responses=True)
    handled[name] = []
    while True:
        resp = conn.xreadgroup("workers", name, {jobs: ">"}, count=1, block=1000)
        if not resp:
            return  # idle for 1s: stop
        for entry_id, fields in resp[0][1]:
            time.sleep(0.03)  # simulate work
            handled[name].append(fields["task"])
            conn.xack(jobs, "workers", entry_id)


threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(3)]
for t in threads:
    t.start()
for i in range(12):
    r.xadd(jobs, {"task": f"task-{i}"})
for t in threads:
    t.join()

for name, tasks in sorted(handled.items()):
    print(f"{name} handled {len(tasks):>2}: {tasks}")
print("pending after all acks:", r.xpending(jobs, "workers")["pending"])

# %% [markdown]
# ## 4. Recovering from a crashed consumer
#
# `billing` still has 2 entries **pending** for `bill-1`: they were delivered but never
# acknowledged. Pretend `bill-1` crashed. Another consumer can **claim** entries that have
# been idle longer than a threshold using `XAUTOCLAIM`.

# %%
pending = r.xpending_range(orders, "billing", min="-", max="+", count=10)
for p in pending:
    print(f"pending {p['message_id']} owner={p['consumer']} idle={p['time_since_delivered']}ms deliveries={p['times_delivered']}")

time.sleep(0.2)
next_cursor, claimed, _deleted = r.xautoclaim(orders, "billing", "bill-2", min_idle_time=100, start_id="0-0")
print("\nbill-2 claimed:", [eid for eid, _ in claimed])
r.xack(orders, "billing", *[eid for eid, _ in claimed])
print("billing pending now:", r.xpending(orders, "billing")["pending"])

# %% [markdown]
# ## 5. A self-cleaning queue with `XACKDEL` (Valkey 9.2)
#
# Every entry in `orders` has now been acknowledged by **both** groups, but the entries are
# still stored. Streams don't delete acknowledged entries on their own.
#
# `XACKDEL key group ACKED IDS n id...` acknowledges for one group and **deletes the
# entry once every group has acknowledged it**. Reply codes per ID: `1` deleted,
# `2` kept because another group still needs it, `-1` not found.

# %%
events = PREFIX + "events"
r.xgroup_create(events, "email", id="$", mkstream=True)
r.xgroup_create(events, "audit", id="$")
eids = [r.xadd(events, {"n": i}) for i in range(3)]

r.xreadgroup("email", "e1", {events: ">"})
r.xreadgroup("audit", "a1", {events: ">"})

print("email XACKDEL ACKED ->", x("XACKDEL", events, "email", "ACKED", "IDS", 3, *eids), "  (audit still needs them)")
print("XLEN:", r.xlen(events))
print("audit XACKDEL ACKED ->", x("XACKDEL", events, "audit", "ACKED", "IDS", 3, *eids), "  (now everyone is done)")
print("XLEN:", r.xlen(events))

# %% [markdown]
# `XDELEX` does the same deletion without acknowledging, with explicit control over
# consumer-group references:
#
# - `KEEPREF` (default): delete the entry, and leave pending references in place
# - `DELREF`: delete the entry, and remove it from every group's pending list
# - `ACKED`: delete only if every group has already acknowledged it

# %%
eid = r.xadd(events, {"n": 99})
r.xreadgroup("email", "e1", {events: ">"})
print("XDELEX ACKED  ->", x("XDELEX", events, "ACKED", "IDS", 1, eid), " (email hasn't acked it yet)")
print("XDELEX DELREF ->", x("XDELEX", events, "DELREF", "IDS", 1, eid), " (deleted, and pending ref removed)")
print("email pending:", r.xpending(events, "email")["pending"])

# %% [markdown]
# ## 6. Capping a stream with MAXLEN
#
# For telemetry, you often want "keep roughly the last N readings". `MAXLEN ~ N` trims
# efficiently in whole internal nodes, so the length stays *about* N.
# `MAXLEN = N` (exact) costs more CPU.

# %%
sensors = PREFIX + "sensors"
for i in range(1_000):
    r.xadd(sensors, {"temp": 20 + (i % 10) / 10}, maxlen=150, approximate=True)
print("approximate MAXLEN ~150 -> XLEN =", r.xlen(sensors))
r.xtrim(sensors, maxlen=150, approximate=False)
print("exact   XTRIM  =150  -> XLEN =", r.xlen(sensors))

# %% [markdown]
# ## Clean up

# %%
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done.")
