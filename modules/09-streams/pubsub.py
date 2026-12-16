"""Module 09 sidebar - Pub/Sub. Run: python modules/09-streams/pubsub.py"""

# %% [markdown]
# # Sidebar - Pub/Sub vs Streams
#
# Pub/Sub is a **messaging feature, not a data type**. A published message goes to the
# clients subscribed **right now**, and nothing is stored.
#
# This sidebar covers:
#
# 1. Channels and pattern subscriptions
# 2. A **cache-invalidation** broadcast, the classic Pub/Sub use case
# 3. The key difference from streams: **a late subscriber misses earlier messages**

# %%
import os
import threading
import time

import valkey

HOST = os.getenv("VALKEY_HOST", "localhost")
PORT = int(os.getenv("VALKEY_PORT", "6379"))
r = valkey.Valkey(host=HOST, port=PORT, decode_responses=True)

PREFIX = "workshop:pubsub:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)

# %% [markdown]
# ## 1. Channels and patterns
#
# A subscriber listens on one or more channels, or on glob patterns such as
# `orders.*`. Each subscriber runs in its own thread with its own connection, because a
# subscribed connection can only run subscribe-related commands.

# %%
received: list[str] = []


def listen(name: str, channels=(), patterns=(), expect: int = 0) -> None:
    ps = valkey.Valkey(host=HOST, port=PORT, decode_responses=True).pubsub(ignore_subscribe_messages=True)
    if channels:
        ps.subscribe(*channels)
    if patterns:
        ps.psubscribe(*patterns)
    got = 0
    deadline = time.time() + 3
    while got < expect and time.time() < deadline:
        msg = ps.get_message(timeout=0.2)
        if msg:
            received.append(f"{name:<12} <- [{msg['channel']}] {msg['data']}")
            got += 1
    ps.close()


subs = [
    threading.Thread(target=listen, args=("billing",), kwargs={"channels": ["orders.created"], "expect": 1}),
    threading.Thread(target=listen, args=("audit-all",), kwargs={"patterns": ["orders.*"], "expect": 2}),
]
for t in subs:
    t.start()
time.sleep(0.5)  # give subscribers time to connect

print("subscribers on orders.created:", r.pubsub_numsub("orders.created"))
print("PUBLISH orders.created ->", r.publish("orders.created", "order 1001"), "receivers")
print("PUBLISH orders.shipped ->", r.publish("orders.shipped", "order 1001"), "receivers")
print("PUBLISH nobody.listens ->", r.publish("nobody.listens", "hello?"), "receivers (message is simply dropped)")

for t in subs:
    t.join()
print()
print("\n".join(sorted(received)))

# %% [markdown]
# ## 2. Cache invalidation across app instances
#
# Each app instance keeps a local in-process cache. When one instance updates a product,
# it writes to Valkey and **publishes an invalidation**. Every other instance drops its
# local copy. Losing a message here only means slightly stale data until the next TTL, so
# Pub/Sub's at-most-once delivery is acceptable.

# %%
local_caches = {"app-1": {"product:42": "old price"}, "app-2": {"product:42": "old price"}}


def app_instance(name: str) -> None:
    ps = valkey.Valkey(host=HOST, port=PORT, decode_responses=True).pubsub(ignore_subscribe_messages=True)
    ps.subscribe("cache.invalidate")
    deadline = time.time() + 3
    while time.time() < deadline:
        msg = ps.get_message(timeout=0.2)
        if msg:
            local_caches[name].pop(msg["data"], None)
            break
    ps.close()


apps = [threading.Thread(target=app_instance, args=(n,)) for n in local_caches]
for t in apps:
    t.start()
time.sleep(0.5)

r.set(PREFIX + "product:42", "new price")
r.publish("cache.invalidate", "product:42")
for t in apps:
    t.join()
print("local caches after invalidation:", local_caches)

# %% [markdown]
# ## 3. Late subscribers miss messages, unlike streams
#
# Publish first, subscribe second: with Pub/Sub, the message is gone. With a stream, the
# entry waits until someone reads it.

# %%
r.publish("alerts", "disk almost full")  # nobody is listening yet
ps = r.pubsub(ignore_subscribe_messages=True)
ps.subscribe("alerts")
time.sleep(0.2)
print("Pub/Sub late subscriber got:", ps.get_message(timeout=0.5))
ps.close()

stream = PREFIX + "alerts"
r.xadd(stream, {"msg": "disk almost full"})  # nobody is reading yet
print("Stream late reader got:     ", r.xread({stream: "0"}))

# %% [markdown]
# **Takeaway:** use Pub/Sub for *ephemeral signals* (invalidations, presence, "something
# changed"). Use streams when every message must be processed.

# %%
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done.")
