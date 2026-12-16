# Module 09: Streams (and a Pub/Sub sidebar)

**Time:** 30 minutes
**Labs:** [`streams.py`](streams.py) / [`streams.ipynb`](streams.ipynb) and
[`pubsub.py`](pubsub.py) / [`pubsub.ipynb`](pubsub.ipynb)

## What it is

A stream is an **append-only log of entries**. Each entry has a unique, time-ordered ID
(`<millis>-<seq>`) and a small map of field/value pairs. Streams persist (they are saved
to RDB and AOF like any other key) and support:

- **Range reads** by ID or time (`XRANGE`)
- **Tailing** new entries, optionally blocking (`XREAD BLOCK`)
- **Consumer groups**: several workers share the load. Each entry goes to one consumer
  in the group, and Valkey tracks which entries are **pending** (delivered but not yet
  acknowledged), so failed work can be reclaimed.

```
producer ──XADD──► [ 1-0 | 2-0 | 3-0 | 4-0 | ... ]  ◄──XREADGROUP── group "billing"  (worker-a, worker-b)
                                                    ◄──XREADGROUP── group "analytics" (worker-c)
```

Each consumer group has its own position in the stream, so multiple independent
applications can consume the same events.

## When to use it

| Use a stream for... | Example |
|---|---|
| Event sourcing and audit logs | order lifecycle events |
| Work distribution with at-least-once delivery | background jobs with retry |
| Fan-out to multiple independent consumers | billing + analytics + search indexing |
| IoT or telemetry ingestion with capped length | `XADD sensors MAXLEN ~ 100000 * temp 21.5` |
| Activity feeds you need to replay | "show the last hour of events" |

## When to use something else

- **A simple FIFO queue with one consumer type and no replay:** a **List** is simpler.
- **Fire-and-forget notifications where losing messages is fine:** **Pub/Sub**
  (see the sidebar below).
- **Ordering by an arbitrary score, not arrival time:** **Sorted Set**.

## Key commands

| Command | Purpose |
|---|---|
| `XADD key [MAXLEN\|MINID [=\|~] n] *\|id field value ...` | Appends an entry (`*` auto-generates the ID) and optionally trims |
| `XLEN` / `XRANGE` / `XREVRANGE` | Length and range reads (`-` and `+` mean min and max) |
| `XREAD [COUNT n] [BLOCK ms] STREAMS key id` | Tails a stream (`$` means "only new entries") |
| `XGROUP CREATE key group id\|$ [MKSTREAM]` | Creates a consumer group |
| `XREADGROUP GROUP g consumer [COUNT n] [BLOCK ms] STREAMS key >` | Reads as a group member (`>` means never-delivered entries) |
| `XACK key group id ...` | Acknowledges processed entries |
| `XPENDING key group [start end count [consumer]]` | Inspects delivered-but-unacknowledged entries |
| `XAUTOCLAIM key group consumer min-idle-ms start` | Takes over entries stuck with a dead consumer |
| `XTRIM key MAXLEN\|MINID ...` / `XDEL` | Trims or deletes entries |
| `XINFO STREAM\|GROUPS\|CONSUMERS` | Introspection |
| **New in 9.2** | |
| `XACKDEL key group [KEEPREF\|DELREF\|ACKED] IDS n id ...` | **Acknowledges and deletes** in one command |
| `XDELEX key [KEEPREF\|DELREF\|ACKED] IDS n id ...` | Deletes with control over consumer-group references |

### `XACKDEL` / `XDELEX` modes (9.2)

| Mode | Behavior |
|---|---|
| `KEEPREF` (default) | Deletes the entry but leaves any pending-entry references in other groups |
| `DELREF` | Deletes the entry and removes its references from **every** group's pending list |
| `ACKED` | Deletes only once **every** consumer group has acknowledged the entry |

Each ID in the reply gets a code: `1` deleted, `2` not deleted because it's still needed
(`ACKED` mode), or `-1` no such entry.

`XACKDEL ... ACKED` is the "work queue that cleans up after itself" pattern. Before 9.2,
streams used as queues grew until you trimmed them with `XTRIM` or deleted entries with
`XDEL`, either of which could drop entries that another group still needed.

## Try it in valkey-cli

```text
> XADD orders * order_id 1001 status created
"1765800000000-0"
> XGROUP CREATE orders billing 0
OK
> XREADGROUP GROUP billing worker-a COUNT 10 STREAMS orders >
1) 1) "orders"
   2) 1) 1) "1765800000000-0"
         2) 1) "order_id" 2) "1001" 3) "status" 4) "created"
> XACKDEL orders billing ACKED IDS 1 1765800000000-0
1) (integer) 1
```

---

## Sidebar: Pub/Sub vs Streams

**Pub/Sub is a messaging feature, not a data type.** Nothing is stored. A message published
to a channel goes to the clients subscribed **at that moment**, and is then gone.

| | **Pub/Sub** | **Streams** |
|---|---|---|
| Storage | None. Messages aren't persisted | Persisted entries, part of the keyspace |
| Delivery | At-most-once, only to clients connected now | At-least-once, with acknowledgements |
| Late joiners | Miss everything published earlier | Can read from any ID (replay) |
| Load balancing | Every subscriber gets every message | Consumer groups split the work |
| Pattern matching | `PSUBSCRIBE news.*` | No (one stream per key) |
| Typical use | Cache invalidation, live notifications, chat presence, config reload signals | Jobs, event sourcing, audit, reliable pipelines |

**Commands:** `PUBLISH channel msg`, `SUBSCRIBE ch ...`, `PSUBSCRIBE pattern ...`,
`UNSUBSCRIBE`, `PUBSUB CHANNELS|NUMSUB|NUMPAT`. In cluster mode, prefer **sharded Pub/Sub**
(`SPUBLISH`/`SSUBSCRIBE`), which keeps messages within the shard that owns the channel.

**Rule of thumb:** if losing a message while a subscriber is restarting would be a bug,
use a stream.
