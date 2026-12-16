"""Module 10 - JSON module. Run: python modules/10-json/json_docs.py"""

# %% [markdown]
# # Module 10 - JSON
#
# This lab builds a **shopping cart and product catalog** with the Valkey JSON module:
#
# 1. Store and read nested documents
# 2. **Partial updates** with JSONPath: increment, append, toggle, set nested fields
# 3. Query a document with **wildcards, recursive descent, and filters**
# 4. Compare a JSON document with a Hash and a String

# %%
import json
import os

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)

if "json" not in {m["name"] for m in r.module_list()}:
    raise SystemExit("The JSON module isn't loaded. See modules/00-setup/README.md")

j = r.json()  # JSON command helper
PREFIX = "workshop:json:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)

# %% [markdown]
# ## 1. Store and read a nested document
#
# `JSON.SET key $ <doc>` stores a whole document at the root. Reads with a `$` path
# return a **list of matches**.

# %%
cart = PREFIX + "cart:user:7"
j.set(cart, "$", {
    "user_id": 7,
    "currency": "USD",
    "gift_wrap": False,
    "items": [
        {"sku": "BOOK-1", "title": "Valkey in Action", "price": 39.99, "qty": 1},
        {"sku": "MUG-2", "title": "Tanzu Mug", "price": 12.50, "qty": 2},
    ],
    "shipping": {"method": "ground", "address": {"city": "Palo Alto", "zip": "94301"}},
})

print("whole doc:     ", json.dumps(j.get(cart))[:90], "...")
print("currency:      ", j.get(cart, "$.currency"))
print("city:          ", j.get(cart, "$.shipping.address.city"))
print("first item:    ", j.get(cart, "$.items[0].title"))
print("last item:     ", j.get(cart, "$.items[-1].title"))
print("type of items: ", j.type(cart, "$.items"))
print("top-level keys:", j.objkeys(cart, "$"))

# %% [markdown]
# ## 2. Partial updates
#
# Each update below changes **one part** of the document on the server. Without JSON
# support, every change would need GET, parse, modify, serialize, and SET, which also
# races with concurrent writers.

# %%
j.numincrby(cart, "$.items[1].qty", 1)  # one more mug
j.arrappend(cart, "$.items", {"sku": "STICKER-3", "title": "Sticker pack", "price": 3.00, "qty": 1})
j.toggle(cart, "$.gift_wrap")  # False -> True
j.set(cart, "$.shipping.method", "express")  # replace a nested value
j.set(cart, "$.coupon", "WELCOME10", nx=True)  # add a field only if it doesn't exist
j.set(cart, "$.coupon", "IGNORED", nx=True)  # no-op: the field already exists

print("mug qty:     ", j.get(cart, "$.items[1].qty"))
print("item count:  ", j.arrlen(cart, "$.items"))
print("gift wrap:   ", j.get(cart, "$.gift_wrap"))
print("shipping:    ", j.get(cart, "$.shipping.method"))
print("coupon:      ", j.get(cart, "$.coupon"))

# Remove the last item, then delete a field
print("ARRPOP:      ", j.arrpop(cart, "$.items"))
j.delete(cart, "$.coupon")
print("after delete:", j.objkeys(cart, "$"))

# %% [markdown]
# ## 3. Query a document: wildcards, recursive descent, filters

# %%
print("all titles:       ", j.get(cart, "$.items[*].title"))
print("every price:      ", j.get(cart, "$..price"))
print("items over $20:   ", j.get(cart, "$.items[?(@.price > 20)].title"))
print("items with qty>1: ", j.get(cart, "$.items[?(@.qty > 1)].sku"))

# Multiple paths in one call returns a dict keyed by path
print("multi-path read:  ", j.get(cart, "$.user_id", "$.shipping.address.zip"))

# %% [markdown]
# ### Reading the same path from many documents: `JSON.MGET`

# %%
for uid, name, plan in [(1, "Ada", "pro"), (2, "Linus", "free"), (3, "Grace", "pro")]:
    j.set(f"{PREFIX}user:{uid}", "$", {"name": name, "plan": plan, "stats": {"logins": uid * 3}})

keys = [f"{PREFIX}user:{u}" for u in (1, 2, 3)]
print("plans: ", j.mget(keys, "$.plan"))
print("logins:", j.mget(keys, "$.stats.logins"))

# %% [markdown]
# ## 4. JSON vs Hash vs String
#
# | | String (serialized JSON) | Hash | JSON |
# |---|---|---|---|
# | Nested objects and arrays | yes (opaque) | no (flat) | **yes** |
# | Update one field | rewrite all | **yes** | **yes** (any depth) |
# | Typed numbers and booleans | no | no (strings) | **yes** |
# | Per-field TTL | no | **yes** (9.0+) | no |
# | Indexable by Search | no | **yes** | **yes** |
#
# The memory footprint for the same small profile:

# %%
profile = {"name": "Ada", "plan": "pro", "city": "London", "logins": "42"}
r.set(PREFIX + "cmp:string", json.dumps(profile))
r.hset(PREFIX + "cmp:hash", mapping=profile)
j.set(PREFIX + "cmp:json", "$", profile)
for kind in ("string", "hash", "json"):
    key = f"{PREFIX}cmp:{kind}"
    print(f"{kind:<7} TYPE={r.type(key):<10} MEMORY USAGE={r.memory_usage(key)} bytes")

# %% [markdown]
# ## Clean up

# %%
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done.")
