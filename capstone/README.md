# Capstone: "snip", a URL Shortener with Analytics

**Time:** 30 minutes
**Lab:** [`url_shortener.py`](url_shortener.py) / [`url_shortener.ipynb`](url_shortener.ipynb)
**Needs:** Tanzu Valkey 9.2 with the **Bloom** module loaded (the default `docker compose` setup)

In Modules 01–13, each data type had a lab of its own. Real applications use several types
together, and a lot of the design work is choosing which type stores which piece of data.
This capstone builds a small but realistic service, a URL shortener, and uses
**eight data types** in it. Each one is used where it fits best.

By the end you should be able to look at a new feature and ask the same questions this lab
asks: *What is the access pattern? Does it need exact answers? How big will it get? Is it
on the hot path?*

---

## 1. The scenario

**snip** turns long URLs into short ones, like `snip.ly/kiQEAP`. It has two kinds of traffic:

| Traffic | Volume | What matters |
|---|---|---|
| **Creating** a short link | Low (a user clicks "shorten") | Correctness: a code must never be given out twice, and abusive users must be throttled |
| **Clicking** a short link (redirect) | Very high (every visitor, every click) | Speed: the redirect must be as fast as possible |

The product team also wants **analytics**: a top-links leaderboard, unique visitors per link,
daily active visitors, and a click count per link.

Analytics must never slow down redirects. That one requirement shapes the whole design.

---

## 2. Architecture

```
                         ┌───────────────────── CREATE (low volume) ─────────────────────┐
  user ── "shorten" ──►  │ INCREX rate limit ─► BF.EXISTS pre-check ─► SET code url NX   │
                         │                                 ─► BF.ADD + HSET meta + ZADD  │
                         └────────────────────────────────────────────────────────────────┘

                         ┌───────────────────── REDIRECT (hot path) ─────────────────────┐
  visitor ── click ──►   │ GET code  +  XADD clicks   (one pipelined round trip) ─► 302  │
                         └──────────────────────────────────┬────────────────────────────┘
                                                            │ click events
                                                            ▼
                         ┌───────────────── ANALYTICS (asynchronous) ────────────────────┐
                         │ XREADGROUP batch ─► ZINCRBY top-links                          │
                         │                  ─► PFADD uniques:<code>                       │
                         │                  ─► SETBIT dau:<date>                          │
                         │                  ─► HINCRBY meta:<code> clicks                 │
                         │                  ─► XACKDEL (acknowledge + delete the batch)   │
                         └────────────────────────────────────────────────────────────────┘
```

The redirect does only two cheap operations: it looks up the URL and appends an event to a
Stream. All of the analytics work happens later, in a **consumer group**. If the
analytics worker is slow or offline, events just wait in the Stream and redirects stay
fast.

---

## 3. Data model: every key in the lab

All keys use the prefix `workshop:snip:` (shortened to `…:` below).

| Key | Type | Holds | Written by | Read by |
|---|---|---|---|---|
| `…:rl:create:<owner>` | String (counter) | Links created by this user in the current minute | create | create |
| `…:codes:bloom` | Bloom filter | Every code ever issued (approximate membership) | create | create |
| `…:link:<code>` | String | The long URL | create | redirect |
| `…:meta:<code>` | Hash | `owner`, `title`, `url`, `created`, `clicks` | create, analytics | dashboard |
| `…:owner:<owner>:links` | Sorted Set | The owner's codes, scored by creation time | create | "my links" page |
| `…:clicks` | Stream | One entry per click: `code`, `visitor`, `country`, `ts` | redirect | analytics |
| `…:top-links` | Sorted Set | Codes, scored by total clicks | analytics | dashboard |
| `…:uniques:<code>` | HyperLogLog | Distinct visitor IDs for this link (approximate) | analytics | dashboard |
| `…:dau:<date>` | Bitmap | Bit *N* is set if visitor *N* clicked anything that day | analytics | dashboard |

> **Why is the URL in a String *and* in the Hash?** The redirect needs only the URL, as
> fast as possible, so it does a plain `GET` on a small String. The Hash holds everything
> else for the dashboard. Copying a small value so the hot path reads one tiny key is a
> common and deliberate trade-off.

---

## 4. Why each data type? (and what we didn't pick)

| Need | Chosen type | Why it fits | Alternative considered |
|---|---|---|---|
| Throttle link creation to 5/minute | **String + `INCREX`** (9.2) | One atomic command increments, sets the 60 s expiry only on the first hit (`ENX`), and refuses to go past the limit (`UBOUND 5`). There's no race between "read the count" and "increment it". | `INCR` + `EXPIRE` in a transaction: works, but takes more commands and needs care to avoid a key with no expiry. |
| Avoid handing out a code that's already taken | **Bloom filter** + `SET NX` | `SET NX` is the source of truth and is atomic, so two requests can never claim the same code. The Bloom filter is a cheap first check (see §5.1). | A Set of all codes: exact, but grows by tens of bytes per code. At 1 M codes, the Bloom filter is a fixed ~1.8 MB. |
| Code → URL lookup | **String** | The simplest and fastest structure for "one key, one value". | Hash field: works, but adds a lookup step and gains nothing here. |
| Link details | **Hash** | Several named fields on one object. You can read them all with `HGETALL` or update one with `HINCRBY`. | JSON document: better if the data were nested; flat fields don't need it. |
| "My links, newest first" | **Sorted Set** (score = timestamp) | Kept sorted automatically, and supports paging with `ZRANGE … REV LIMIT`. | List: newest-first works, but deleting one link means scanning the whole list. |
| Click events | **Stream** + consumer group | A durable, append-only log. Several workers can share the load, and each event is processed once and acknowledged. | Pub/Sub: events are lost if no worker is listening at that moment. List: no acknowledgements and no consumer groups. |
| Top links | **Sorted Set** | `ZINCRBY` updates a score and keeps the ranking in a single step. | Hash of counters: you'd have to sort on every dashboard read. |
| Unique visitors per link | **HyperLogLog** | At most 12 KB per link, no matter how many visitors, with about 0.81% error. | Set: exact, but grows with every visitor of every link. |
| Daily active visitors | **Bitmap** | Visitor IDs are integers, so one bit per visitor works. A million visitors fit in 125 KB, and `BITOP` can combine days. | HyperLogLog: smaller, but you can't ask whether a particular visitor was active, or intersect days exactly. |

---

## 5. Walkthrough of the lab

The lab runs top to bottom in five parts. Each part matches a cell group in the notebook.

### 5.1 Creating short links: `shorten(owner, url, title)`

1. **Rate limit.**
   `INCREX …:rl:create:<owner> EX 60 ENX BYINT 1 UBOUND 5` returns `[value, applied]`.
   If `applied` is `0`, the increment would have gone past 5, so it was refused and the
   function raises `RateLimited`. `ENX` sets the 60-second expiry only when the key is
   created, so the window doesn't keep getting pushed back by further requests.
2. **Generate a random 6-character code and pre-check it with the Bloom filter.**
   - Bloom says *"probably taken"* → skip it and generate another code. The filter can
     report a free code as taken (a false positive, configured here at 0.1%). That costs
     nothing except picking another random code.
   - Bloom says *"definitely free"* → go on to claim it.

   In this lab the keyspace check (`SET NX`) is already cheap, so the Bloom filter is
   there to teach the pattern. It earns its place when the source of truth is
   **expensive**, such as a SQL table of a billion links or a remote service. Then the
   filter avoids almost all lookups for codes that are already taken.
3. **Claim the code atomically.**
   `SET …:link:<code> <url> NX` only succeeds if the key doesn't exist yet. If two
   requests pick the same code at the same moment, exactly one wins and the other loops
   and tries a new code. **Correctness comes from `SET NX`, not from the Bloom filter.**
4. **Record everything else in one transaction** (`MULTI`/`EXEC` via a pipeline):
   `BF.ADD` the code, `HSET` the metadata Hash, and `ZADD` the code to the owner's Sorted Set.

The lab creates four links for `ada` and `linus`, then has a `spammer` try to create ten.
The rate limiter stops them after five.

### 5.2 Redirects, the hot path: `redirect(code, visitor_id, country)`

A pipeline sends two commands in **one network round trip**:

- `GET …:link:<code>`: the URL to redirect to.
- `XADD …:clicks MAXLEN ~ 100000 * code … visitor … country … ts …`: record the click.

`MAXLEN ~` is a safety net. If the analytics worker were down for a long time, the
Stream would be capped at about 100,000 entries instead of growing without limit.

The lab simulates **2,000 clicks** from 600 visitors, weighted so some links are much
more popular than others.

### 5.3 The analytics worker: `analytics_worker(consumer)`

The worker is a member of the `analytics` consumer group. In a loop it:

1. Reads up to 200 new events with `XREADGROUP … >` (`>` means "events not yet delivered
   to anyone in this group").
2. For each event, in one pipeline:
   - `ZINCRBY …:top-links 1 <code>`
   - `PFADD …:uniques:<code> <visitor>`
   - `SETBIT …:dau:<date> <visitor> 1`
   - `HINCRBY …:meta:<code> clicks 1`
3. Calls **`XACKDEL … IDS n <id…>`** (new in 9.2). This acknowledges the batch **and**
   deletes those entries from the Stream in one command. Before 9.2 this took `XACK`
   followed by `XDEL`, with a window in between where a crash could leave entries
   acknowledged but never deleted.
4. Stops when a read returns nothing within 200 ms.

In production you would run several workers with different consumer names in the same
group. Valkey spreads the events across them. Any event a crashed worker didn't
acknowledge can be reclaimed with `XAUTOCLAIM` (Module 09).

### 5.4 The dashboard

All reads, no computation:

- `ZRANGE …:top-links 0 -1 REV WITHSCORES`: links ranked by clicks.
- `PFCOUNT …:uniques:<code>`: unique visitors per link.
- `BITCOUNT …:dau:<date>`: daily active visitors.
- `HGETALL …:meta:<code>`: details for one link.

### 5.5 Memory by data type

The lab finishes by calling `TYPE` and `MEMORY USAGE` on every key and grouping the results
by type. This shows what each design choice costs.

---

## 6. Expected output

Codes are random and timestamps vary, but the shape and the numbers should match closely
(the clicks use a fixed random seed):

```
snip.ly/MUO3kz  ->  Path Hash docs
snip.ly/kiQEAP  ->  Valkey 9.2 release
snip.ly/lFhAIf  ->  Tanzu docs
snip.ly/Uf6sSj  ->  Command reference

rate limited after 5 links: spammer exceeded 5 links/minute

ada's links, newest first: ['lFhAIf', 'kiQEAP', 'MUO3kz']
click events queued in the stream: 2000
events processed: 2000
stream length after XACKDEL: 0
rank link                   clicks  uniques
#1   Path Hash docs           1000      490
#2   Valkey 9.2 release        639      397
#3   Tanzu docs                248      209
#4   Command reference         113       98

daily active visitors (2026-12-15): 577
metadata for the top link: {'owner': 'ada', 'title': 'Path Hash docs', ...,'clicks': '1000'}
bloomfltr  keys=1    bytes=1,797,519
hash       keys=9    bytes=    1,504
stream     keys=1    bytes=      440
string     keys=17   bytes=    4,640
zset       keys=4    bytes=      576
```

**How to read it:**

- **`rate limited after 5 links`**: the spammer's first five requests succeeded and the
  sixth was refused by `INCREX … UBOUND 5`.
- **`stream length after XACKDEL: 0`**: every processed event was acknowledged and
  deleted, so the Stream holds only work that hasn't been done yet.
- **clicks vs. uniques**: "Path Hash docs" got 1,000 clicks from 490 distinct visitors.
  The unique counts come from HyperLogLog, so they're estimates, and they're very close.
- **daily active visitors = 577**: 577 of the 600 possible visitor IDs clicked at least
  once. Unlike the per-link uniques, this number is exact (one bit per visitor).
- **Memory table:**
  - **`bloomfltr` is the largest key** because it was reserved up front for 1,000,000
    codes at a 0.1% error rate. Its size stays fixed while the number of links grows,
    which is the point of using it.
  - **There is no `hyperloglog` type.** The 4 `uniques:*` keys show up under `string`,
    because a HyperLogLog is stored as a String internally (Module 07). The `dau` Bitmap
    is a String too (Module 06).
  - The 17 strings are: 9 link URLs (4 real plus 5 from the spammer), 3 rate-limit
    counters, 4 HyperLogLogs and 1 Bitmap.
  - **`stream` is tiny** because `XACKDEL` emptied it.

---

## 7. Running it

With the workshop stack running (see [Module 00](../modules/00-setup/README.md)):

```bash
# From the host, with Python and the valkey client installed
python capstone/url_shortener.py

# Or inside the Jupyter container
docker compose exec jupyter python /workshop/capstone/url_shortener.py
```

Or open `capstone/url_shortener.ipynb` in JupyterLab (http://localhost:8888) and run the
cells one at a time.

The lab deletes every `workshop:snip:*` key when it starts and again when it finishes, so
you can rerun it as often as you like. If you want to look at the keys in
`valkey-cli` afterwards, skip the last cell.

---

## 8. Things to try next

Each of these extends the design and uses something from an earlier module:

| Extension | Hint | Module |
|---|---|---|
| Links that expire after 30 days | `SET … EX 2592000`, and give the meta Hash the same TTL | 01 |
| Custom aliases (`snip.ly/valkey92`) | Same `SET NX` claim, just with a code the user chooses | 01 |
| Clicks per country | A Hash per link: `HINCRBY …:geo:<code> <country> 1` | 02 |
| "Visitors active on both Monday and Tuesday" | `BITOP AND` across two `dau:<date>` keys, then `BITCOUNT` | 06 |
| Weekly unique visitors | `PFMERGE` seven daily HyperLogLogs | 07 |
| Search links by title | A Search index over the `meta:*` Hashes with a TEXT field | 12 |
| Two analytics workers | Call `analytics_worker("worker-2")` from a second thread and compare how many events each one processed | 09 |
| A worker that crashes mid-batch | Read with `XREADGROUP` but don't acknowledge, then recover the events with `XAUTOCLAIM` | 09 |

---

## 9. Takeaways

- **Separate the hot path from the analytics.** A Stream plus a consumer group lets the
  redirect record a click without waiting for the analytics.
- **Exact where it matters, approximate where it's cheaper.** Claiming a code uses
  `SET NX` (exact). Unique visitor counts use HyperLogLog (approximate, with a fixed size).
- **Copying data is fine** when it keeps the hot path down to one small key.
- **9.2 commands remove boilerplate.** `INCREX` replaces a `MULTI`/`INCR`/`EXPIRE`
  sequence, and `XACKDEL` replaces `XACK` + `XDEL`.
- **Use the [cheatsheet](../cheatsheet.md)** the next time you design a feature: start
  from the access pattern, then pick the type.
