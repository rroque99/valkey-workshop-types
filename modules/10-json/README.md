# Module 10: JSON (module)

**Time:** 20 minutes
**Lab:** [`json_docs.py`](json_docs.py) / [`json_docs.ipynb`](json_docs.ipynb)

## What it is

The **Valkey JSON** module, which ships with Tanzu Valkey, adds a native JSON document
type. Documents are parsed and stored as a tree, so you can **read and update parts of a
document with JSONPath** without fetching and rewriting the whole thing. Numbers stay
numbers, and arrays and nested objects are first-class.

`TYPE` reports `ReJSON-RL`, which is the module's registered type name.

Loading on Tanzu Valkey:

```conf
# /etc/tanzu-valkey/valkey.conf
loadmodule /etc/tanzu-valkey/valkey-modules/valkey_json.so
```

The workshop's `docker compose` setup loads it for you. Check with `MODULE LIST`.

## When to use it

| Use JSON for... | Example |
|---|---|
| Nested documents: profiles, carts, product catalogs | `JSON.SET cart:7 $ '{"items":[...]}'` |
| Partial updates of deep fields | `JSON.NUMINCRBY user:1 $.stats.logins 1` |
| Arrays you append to or pop from | `JSON.ARRAPPEND cart:7 $.items '{...}'` |
| Documents you index and query with **Search** (Module 12) | `FT.CREATE ... ON JSON` |
| Interop with APIs that already speak JSON | store the payload as-is |

## When to use something else

- **A flat object with string fields:** a **Hash** is smaller and faster, and since 9.0
  it supports per-field TTLs.
- **The blob is always read and written whole:** a **String** holding serialized JSON is
  the simplest option.
- **You need TTLs on individual nested fields:** JSON doesn't support them. Use a hash
  for those parts.

## JSONPath quick reference

| Path | Meaning |
|---|---|
| `$` | Root of the document |
| `$.a.b` | Nested field |
| `$.items[0]` / `$.items[-1]` | First or last array element |
| `$.items[*].price` | A field from every element |
| `$..price` | Recursive descent: every `price` at any depth |
| `$.items[?(@.price > 10)]` | Filter expression |

Paths that start with `$` return an **array of matches**, because a path can match
several places in the document.

## Key commands

| Command | Purpose |
|---|---|
| `JSON.SET key path json [NX\|XX]` | Creates or replaces a value at a path |
| `JSON.GET key [path ...]` / `JSON.MGET key ... path` | Reads |
| `JSON.DEL` / `JSON.FORGET` / `JSON.CLEAR` | Deletes or empties |
| `JSON.NUMINCRBY` / `JSON.NUMMULTBY` | Number arithmetic |
| `JSON.STRAPPEND` / `JSON.STRLEN` / `JSON.TOGGLE` | Strings and booleans |
| `JSON.ARRAPPEND` / `ARRINSERT` / `ARRPOP` / `ARRTRIM` / `ARRLEN` / `ARRINDEX` | Arrays |
| `JSON.OBJKEYS` / `JSON.OBJLEN` / `JSON.TYPE` | Introspection |
| `JSON.MSET key path json [key path json ...]` | Atomic multi-key set |

## Try it in valkey-cli

```text
> JSON.SET user:1 $ '{"name":"Ada","stats":{"logins":0},"tags":["admin"]}'
OK
> JSON.NUMINCRBY user:1 $.stats.logins 1
"[1]"
> JSON.ARRAPPEND user:1 $.tags '"beta"'
1) (integer) 2
> JSON.GET user:1 $.tags
"[[\"admin\",\"beta\"]]"
```

## Python client note

The `valkey` client has a built-in JSON helper: `r.json().set(...)`, `.get(...)`,
`.numincrby(...)`, `.arrappend(...)`, and so on. It converts between Python objects and
JSON automatically.
