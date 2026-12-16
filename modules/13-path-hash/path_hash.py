"""Module 13 - Path Hash fundamentals. Run: python modules/13-path-hash/path_hash.py"""

# %% [markdown]
# # Module 13 - Path Hash (new in Valkey 9.2)
#
# Path Hash stores many `path -> {field: value}` records in a radix tree, so exact,
# **longest-prefix (ancestor)**, and **prefix-traversal (descendant)** lookups are all
# single commands.
#
# This lab covers:
#
# 1. An **API gateway route table** with longest-prefix match
# 2. **Config inheritance**: merging settings from every ancestor
# 3. **Browsing and managing subtrees**: scan, count, delete
# 4. **Byte-prefix semantics**, and why separators matter
#
# The LLM KV-cache routing example is in the companion lab, `llm_kv_cache.py`.

# %%
import os

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)
x = r.execute_command  # the client has no PH* helpers yet

version = r.info("server")["valkey_version"]
if tuple(int(p) for p in version.split(".")[:2]) < (9, 2):
    raise SystemExit(f"Path Hash needs Valkey 9.2+, this server is {version}")

PREFIX = "workshop:pathhash:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)


def pairs(flat: list) -> dict:
    """Turn a flat [field, value, field, value, ...] reply into a dict."""
    return dict(zip(flat[::2], flat[1::2]))


# %% [markdown]
# ## 1. An API gateway route table
#
# Each route prefix stores its backend and settings. `PHMSET` writes many paths in one
# atomic command. The trailing `/` on each route keeps `/api/v2/` from matching
# `/api/v20/`. Section 4 explains why.

# %%
routes = PREFIX + "routes"
x("PHMSET", routes,
  "/",                 "FIELDS", 2, "backend", "web-frontend", "timeout_s", 10,
  "/api/",             "FIELDS", 3, "backend", "api-gateway", "timeout_s", 5, "auth", "required",
  "/api/v2/",          "FIELDS", 1, "backend", "api-v2",
  "/api/v2/billing/",  "FIELDS", 2, "backend", "billing-svc", "timeout_s", 30,
  "/api/v2/public/",   "FIELDS", 1, "auth", "none",
  "/static/",          "FIELDS", 2, "backend", "cdn", "cache_ttl_s", 86400)

print("TYPE:", r.type(routes), "| paths stored:", x("PHPATHCOUNT", routes))

# %% [markdown]
# ### Route a request: longest-prefix match
#
# `PHPREFIXES key <request-path> COUNT 1 WITHVALUES` returns the **single most specific**
# stored route and its fields, in one command.

# %%
def route(request_path: str) -> tuple[str, dict]:
    match = x("PHPREFIXES", routes, request_path, "COUNT", 1, "WITHVALUES")
    path, fields = match[0]
    return path, pairs(fields)


for req in ["/api/v2/billing/invoices/123", "/api/v2/users/7", "/api/v1/legacy",
            "/static/logo.png", "/about"]:
    matched, fields = route(req)
    print(f"{req:<30} -> {matched:<18} {fields}")

# %% [markdown]
# Notice `/api/v2/public/docs` below: the nearest route only sets `auth`, with no
# `backend`. Section 2 handles that by inheriting from ancestors.

# %%
print(route("/api/v2/public/docs"))

# %% [markdown]
# ### All ancestors, and the other output options

# %%
q = "/api/v2/billing/invoices/123"
print("all ancestors:        ", x("PHPREFIXES", routes, q))
print("matched lengths:      ", x("PHPREFIXES", routes, q, "LENGTHS"))
print("only 'timeout_s':     ", x("PHPREFIXES", routes, q, "FIELDS", 1, "timeout_s"))
print("ancestors of /api/v2/ excluding itself:", x("PHPREFIXES", routes, "/api/v2/", "EXCLUDESELF"))
print("ignore paths > 5 bytes:", x("PHPREFIXES", routes, q, "MAXPATHLEN", 5))

# %% [markdown]
# ## 2. Config inheritance: nearest value wins, per field
#
# Real gateways inherit settings: `/api/v2/public/` should still use the `api-v2`
# backend and the `/api/` timeout unless it overrides them.
#
# `PHPREFIXES ... WITHVALUES` returns **every** ancestor, longest first, so building the
# effective config is one command plus a fold over the results: the first value seen for
# a field wins.

# %%
def effective_config(request_path: str) -> dict:
    merged: dict[str, str] = {}
    sources: dict[str, str] = {}
    for path, fields in x("PHPREFIXES", routes, request_path, "WITHVALUES"):
        for field, value in pairs(fields).items():
            if field not in merged:
                merged[field], sources[field] = value, path
    return {f: f"{v}  (from {sources[f]})" for f, v in merged.items()}


for req in ["/api/v2/public/docs", "/api/v2/billing/invoices/9"]:
    print(req)
    for field, value in effective_config(req).items():
        print(f"   {field:<10} = {value}")

# %% [markdown]
# ## 3. Exact reads, conditional writes, and subtrees

# %%
print("PHGET backend, auth:", x("PHGET", routes, "/api/", "backend", "auth"))
print("PHGETALL /static/:  ", pairs(x("PHGETALL", routes, "/static/")))
print("PHMGET:             ", x("PHMGET", routes, "/api/", "FIELDS", 1, "backend",
                                "/missing/", "FIELDS", 1, "backend"))
print("exists /api/v2/ ?   ", x("PHPATHEXISTS", routes, "/api/v2/"))
print("exists /api/v2 ?    ", x("PHPATHEXISTS", routes, "/api/v2"), " <- exact match only, no trailing slash")

# FNX: only write if none of the fields exist yet (whole-group condition)
print("PHSET FNX (exists): ", x("PHSET", routes, "/api/", "FNX", "FIELDS", 1, "backend", "oops"))
print("PHSET FXX (update): ", x("PHSET", routes, "/api/", "FXX", "FIELDS", 1, "timeout_s", 6))

# %% [markdown]
# ### Browse descendants: PHPATHSCAN and PHPATHCOUNT
#
# Add a set of documentation pages, then browse them the way a docs site's navigation
# or an autocomplete box would.

# %%
docs = PREFIX + "docs"
pages = {
    "guides/":                   "Guides",
    "guides/install/":           "Installing Tanzu Valkey",
    "guides/install/oci/":       "Run the OCI image",
    "guides/install/rpm/":       "Install the RPM",
    "guides/modules/":           "Loading modules",
    "guides/modules/json/":      "JSON module",
    "reference/":                "Reference",
    "reference/commands/":       "Command reference",
    "reference/config/":         "Configuration",
}
for path, title in pages.items():
    x("PHSET", docs, path, "FIELDS", 1, "title", title)


def scan_all(key: str, prefix: str) -> list[str]:
    cursor, found = "0", []
    while True:
        cursor, batch = x("PHPATHSCAN", key, cursor, "PREFIX", prefix, "COUNT", 100)
        found.extend(batch)
        if cursor == "0":
            return found


print("under guides/install/:", scan_all(docs, "guides/install/"))
print("pages under guides/:  ", x("PHPATHCOUNT", docs, "PREFIX", "guides/"))

# Autocomplete: everything starting with what the user has typed so far
typed = "guides/mod"
for path in scan_all(docs, typed):
    print(f"   suggest: {path:<24} {x('PHGET', docs, path, 'title')[0]}")

# Breadcrumbs: ancestors of the current page, root first
crumbs = list(reversed(x("PHPREFIXES", docs, "guides/install/oci/", "FIELDS", 1, "title")))
print("breadcrumbs:", " > ".join(title[0] for _, title in crumbs))

# %% [markdown]
# ### Delete a whole subtree in one command

# %%
removed = x("PHPATHDEL", docs, "guides/install/", "WITHSUBPATHS")
print("PHPATHDEL guides/install/ WITHSUBPATHS removed", removed, "paths")
print("remaining:", scan_all(docs, ""))

# PHDEL removes fields; removing the last field removes the path
print("PHDEL title from reference/config/:", x("PHDEL", docs, "reference/config/", "title"))
print("still exists?", x("PHPATHEXISTS", docs, "reference/config/"))

# %% [markdown]
# ## 4. Matching is byte-based, so mind the separators
#
# Path Hash has no built-in notion of `/`. A stored path matches when its **bytes** are a
# prefix of the query. Without a trailing separator, `/api/v2` would also match
# `/api/v20/...` or `/api/v2beta`.

# %%
demo = PREFIX + "separator-demo"
x("PHSET", demo, "/api/v2", "FIELDS", 1, "backend", "v2-NO-SLASH")
x("PHSET", demo, "/api/v2/", "FIELDS", 1, "backend", "v2-with-slash")
for q in ["/api/v2/users", "/api/v20/users", "/api/v2beta"]:
    print(f"{q:<16} -> {x('PHPREFIXES', demo, q, 'COUNT', 1)}")

# %% [markdown]
# **Rule:** store directory-like prefixes **with** their trailing separator.
#
# ## Memory and encoding

# %%
print("routes: TYPE =", r.type(routes), "| ENCODING =", r.object("encoding", routes),
      "| MEMORY USAGE =", r.memory_usage(routes), "bytes for", x("PHPATHCOUNT", routes), "paths")

# %% [markdown]
# ## Clean up

# %%
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done. Next: llm_kv_cache.py")
