"""Module 03 - Lists. Run: python modules/03-lists/lists.py"""

# %% [markdown]
# # Module 03 - Lists
#
# This lab covers:
#
# 1. A **work queue** with a producer and blocking consumers
# 2. A **reliable queue** using `BLMOVE`, so a crashed worker never loses a job
# 3. A capped **"latest N" activity feed** using `LPUSH` + `LTRIM`
# 4. Basic list inspection and editing

# %%
import os
import threading
import time

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)

PREFIX = "workshop:lists:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)

# %% [markdown]
# ## 1. A work queue with blocking consumers
#
# Producers `LPUSH` jobs onto the head of the list and consumers `BRPOP` from the tail, so
# jobs come out in FIFO order. `BRPOP` **blocks** until a job arrives or the timeout
# expires, so idle workers don't spend CPU or network traffic on polling.
#
# Each worker thread gets its own connection, because a blocking command ties up the
# connection while it waits.

# %%
queue = PREFIX + "queue:emails"
processed = []


def worker(name: str) -> None:
    conn = valkey.Valkey(host=r.connection_pool.connection_kwargs["host"],
                         port=r.connection_pool.connection_kwargs["port"],
                         decode_responses=True)
    while True:
        item = conn.brpop(queue, timeout=1)  # -> (list_name, value) or None on timeout
        if item is None:
            return  # queue idle for 1s: shut down
        _, job = item
        processed.append((name, job))
        time.sleep(0.05)  # simulate work


workers = [threading.Thread(target=worker, args=(f"worker-{i}",)) for i in range(3)]
for w in workers:
    w.start()

for i in range(9):
    r.lpush(queue, f"email:{i}")

for w in workers:
    w.join()

for name, job in processed:
    print(f"{name} handled {job}")
print("jobs left in queue:", r.llen(queue))

# %% [markdown]
# ## 2. A reliable queue with `BLMOVE`
#
# If a worker `BRPOP`s a job and then crashes, the job is lost. The reliable-queue pattern
# **moves** the job atomically onto a per-worker *processing* list and removes it only
# after the work succeeds. A janitor process can re-queue jobs left behind in the
# processing list of a crashed worker.

# %%
pending = PREFIX + "queue:pending"
processing = PREFIX + "queue:processing:worker-1"

r.rpush(pending, "invoice:1", "invoice:2", "invoice:3")

# Take the oldest job (LEFT of pending) and park it on the processing list
job = r.blmove(pending, processing, timeout=1, src="LEFT", dest="RIGHT")
print("working on:", job)
print("pending:   ", r.lrange(pending, 0, -1))
print("processing:", r.lrange(processing, 0, -1))

# Success: remove the job from the processing list
r.lrem(processing, 1, job)

# Next job: simulate a crash. The job stays on the processing list...
crashed_job = r.blmove(pending, processing, timeout=1, src="LEFT", dest="RIGHT")
print("\nworker crashed while handling:", crashed_job)

# ...so the janitor can recover it by moving it back to the front of the pending queue
while (stuck := r.lmove(processing, pending, src="RIGHT", dest="LEFT")) is not None:
    print("janitor re-queued:", stuck)
print("pending after recovery:", r.lrange(pending, 0, -1))

# %% [markdown]
# ## 3. A "latest N" activity feed
#
# `LPUSH` puts the newest event first, and `LTRIM 0 N-1` drops everything older than the
# latest N in O(1) amortized time. The two commands go in a pipeline, so they make a
# single round trip.

# %%
feed = PREFIX + "feed:user:7"
FEED_SIZE = 5

for i in range(1, 9):
    with r.pipeline() as pipe:
        pipe.lpush(feed, f"event #{i}")
        pipe.ltrim(feed, 0, FEED_SIZE - 1)
        pipe.execute()

print("latest 5:", r.lrange(feed, 0, -1))
print("most recent 2:", r.lrange(feed, 0, 1))

# %% [markdown]
# ## 4. Inspecting and editing lists

# %%
colors = PREFIX + "colors"
r.rpush(colors, "red", "green", "blue", "green")

print("LRANGE:       ", r.lrange(colors, 0, -1))
print("LINDEX 1:     ", r.lindex(colors, 1))
print("LPOS green:   ", r.lpos(colors, "green"), "| all:", r.lpos(colors, "green", count=0))
r.linsert(colors, "BEFORE", "blue", "yellow")
r.lset(colors, 0, "crimson")
print("after edits:  ", r.lrange(colors, 0, -1))
print("LREM green x2:", r.lrem(colors, 0, "green"), "->", r.lrange(colors, 0, -1))
print("LPOP 2:       ", r.lpop(colors, 2))
print("encoding:     ", r.object("encoding", colors))

# LMPOP pops from the first non-empty list among several, which is handy for
# priority queues spread across separate lists.
r.rpush(PREFIX + "q:low", "low-1")
print("LMPOP:", r.lmpop(2, PREFIX + "q:high", PREFIX + "q:low", direction="LEFT"))

# %% [markdown]
# ## Clean up

# %%
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done.")
