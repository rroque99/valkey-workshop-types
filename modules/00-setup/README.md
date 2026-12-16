# Module 00: Setup and Orientation

**Time:** 15 minutes
**Lab:** [`setup.py`](setup.py) / [`setup.ipynb`](setup.ipynb)

## Goals

- Run Tanzu Valkey 9.2 locally from the Tanzu Valkey OCI image
- Connect using `valkey-cli` and the `valkey` Python client
- Learn the handful of commands that work on **every** data type

## 1. Get the Tanzu Valkey OCI image

The OCI image is published to the Broadcom artifact repository. Log in with your
Broadcom Support Portal email address and a registry access token
(see *Access the Artifact Repository* in the Tanzu for Valkey docs):

```bash
docker login tanzu-valkey.packages.broadcom.com
docker pull tanzu-valkey.packages.broadcom.com/tanzu-valkey-oci:9.2.0
```

> **Can't reach the registry?** If Docker Desktop reports that access is
> *restricted by your Docker organization*, your Docker admin must add
> `tanzu-valkey.packages.broadcom.com` to the organization's allowed registries.
> As an alternative, download the *VMware Tanzu for Valkey OCI Image* tarball from the
> Broadcom Support Portal and run `docker load -i tanzu-valkey-oci-<version>.tar`.

> **Image tag:** The workshop defaults to `9.2.0`. To use a newer 9.2.x tag, set
> `TANZU_VALKEY_TAG` in `.env`. To list the tags your account can see, run:
> `curl -s -u "<email>:<token>" https://tanzu-valkey.packages.broadcom.com/v2/tanzu-valkey-oci/tags/list`

## 2. Start the workshop environment

```bash
cp .env.example .env        # optional
docker compose up -d
docker compose ps           # wait for workshop-valkey to be "healthy"
```

This starts two containers:

| Container | Purpose | Address on your machine |
|---|---|---|
| `workshop-valkey` | Tanzu Valkey, with the JSON, Bloom, and Search modules loaded | `localhost:6379` |
| `workshop-jupyter` | JupyterLab with the `valkey` client installed | http://localhost:8888 |

The modules ship **inside** the Tanzu Valkey image at
`/etc/tanzu-valkey/valkey-modules/`. `config/start-valkey.sh` loads them with
`--loadmodule` at startup. On a Tanzu Valkey VM, you would add a
`loadmodule /etc/tanzu-valkey/valkey-modules/<module>.so` line to
`/etc/tanzu-valkey/valkey.conf` instead.

> **Apple Silicon:** The Tanzu Valkey image is `linux/amd64`. When Docker Desktop emulates
> it with QEMU, the Search module can crash during load. Turn on **Settings > General >
> "Use Rosetta for x86_64/amd64 emulation on Apple Silicon"**, or set
> `VALKEY_MODULES=json bloom` in `.env` and skip Module 12.

## 3. Connect

**valkey-cli** (bundled in the image):

```bash
docker exec -it workshop-valkey valkey-cli
127.0.0.1:6379> PING
PONG
127.0.0.1:6379> INFO server
# Server
valkey_version:9.2.0
...
127.0.0.1:6379> MODULE LIST
```

**Python.** You can run the labs either way:

- **In JupyterLab** (no local installation): open http://localhost:8888, browse to
  `modules/`, and open a notebook.
- **On your machine:**
  ```bash
  python3 -m venv .venv && source .venv/bin/activate
  pip install -r requirements.txt
  python modules/00-setup/setup.py
  ```

Every lab reads `VALKEY_HOST` and `VALKEY_PORT`, which default to `localhost:6379`. Inside the
Jupyter container, these are already set to point at `workshop-valkey`.

## 4. Commands that work on every type

| Command | What it does |
|---|---|
| `TYPE key` | Returns the data type: `string`, `hash`, `list`, `set`, `zset`, `stream`, `pathhash`, plus module types such as `ReJSON-RL` (JSON) and `bloomfltr` (Bloom) |
| `OBJECT ENCODING key` | Returns the internal representation, for example `listpack`, `hashtable`, or `skiplist` |
| `MEMORY USAGE key` | Returns the bytes used by the key and its value |
| `EXISTS key [key ...]` | Counts how many of the given keys exist |
| `DEL key` / `UNLINK key` | Deletes keys. `UNLINK` frees the memory in the background |
| `EXPIRE key seconds` / `TTL key` / `PERSIST key` | Sets, reads, or removes a key's time-to-live |
| `SCAN cursor MATCH pattern COUNT n` | Iterates over keys incrementally. **Never use `KEYS *` in production.** |
| `RENAME key newkey` | Renames a key |

### Key naming conventions

Valkey has one flat keyspace per database. Use a consistent, colon-delimited naming scheme:

```
<app>:<entity>:<id>[:<sub-entity>]
shop:user:1001
shop:user:1001:cart
shop:product:sku-42
```

- Prefixes make `SCAN MATCH shop:user:*` and ACL key patterns easy to write.
- Keep key names short but readable. Every byte is stored in memory.
- Every lab in this workshop puts its keys under `workshop:<module>:` and deletes
  them when it starts.

## Which data type? A preview

| If you need... | Reach for |
|---|---|
| A single value, counter, or cached blob | **String** |
| An object with named fields | **Hash** |
| A queue or a "latest N" feed | **List** |
| Unique membership, tags, or set math | **Set** |
| Ranking, scores, or time-ordered indexes | **Sorted Set** |
| Compact flags per integer ID | **Bitmap / Bitfield** |
| Approximate unique counts at huge scale | **HyperLogLog** |
| Location and proximity queries | **Geospatial** |
| A durable event log with consumer groups | **Stream** |
| Nested documents with path updates | **JSON** (module) |
| Probabilistic "have I seen this?" checks | **Bloom filter** (module) |
| Secondary indexes and vector similarity | **Search** (module) |
| Hierarchical paths and longest-prefix lookup | **Path Hash** (new in 9.2) |

[`cheatsheet.md`](../../cheatsheet.md) has the full decision guide.
