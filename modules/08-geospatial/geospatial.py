"""Module 08 - Geospatial. Run: python modules/08-geospatial/geospatial.py"""

# %% [markdown]
# # Module 08 - Geospatial
#
# This lab covers:
#
# 1. A **store locator**: "stores within 15 km of me"
# 2. **Distance** between two locations
# 3. **Driver dispatch**: the nearest available driver, with live location updates
# 4. How a geo index relates to a Sorted Set

# %%
import os

import valkey

r = valkey.Valkey(
    host=os.getenv("VALKEY_HOST", "localhost"),
    port=int(os.getenv("VALKEY_PORT", "6379")),
    decode_responses=True,
)

PREFIX = "workshop:geo:"
for key in r.scan_iter(match=PREFIX + "*", count=500):
    r.unlink(key)

# %% [markdown]
# ## 1. A store locator
#
# `GEOADD` takes **longitude, latitude, member**, in that order. Store details live in a
# hash per store, and the geo index holds only the store IDs.

# %%
stores = PREFIX + "stores"
store_data = {
    "store:sf-downtown": (-122.4194, 37.7749, "San Francisco Downtown"),
    "store:sf-mission": (-122.4148, 37.7599, "SF Mission"),
    "store:oakland": (-122.2711, 37.8044, "Oakland"),
    "store:berkeley": (-122.2727, 37.8716, "Berkeley"),
    "store:san-jose": (-121.8863, 37.3382, "San Jose"),
    "store:palo-alto": (-122.1430, 37.4419, "Palo Alto"),
}
for sid, (lon, lat, name) in store_data.items():
    r.geoadd(stores, (lon, lat, sid))
    r.hset(f"{PREFIX}{sid}", mapping={"name": name})

me = (-122.4000, 37.7900)  # somewhere near the SF Financial District

nearby = r.geosearch(stores, longitude=me[0], latitude=me[1], radius=15, unit="km",
                     sort="ASC", withdist=True)
print("Stores within 15 km:")
for sid, dist in nearby:
    print(f"  {r.hget(f'{PREFIX}{sid}', 'name'):<24} {dist:>6.2f} km")

# %% [markdown]
# ### The closest single store, and box search
#
# `COUNT 1` returns only the nearest match. `BYBOX` searches a rectangle, which is handy
# for "stores visible on the map viewport".

# %%
closest = r.geosearch(stores, longitude=me[0], latitude=me[1], radius=100, unit="km",
                      sort="ASC", count=1)
print("closest store:", closest)

in_view = r.geosearch(stores, longitude=-122.35, latitude=37.80, width=30, height=20, unit="km")
print("stores in 30x20 km map view:", sorted(in_view))

# %% [markdown]
# ## 2. Distances and coordinates

# %%
print("SF Downtown -> San Jose:", r.geodist(stores, "store:sf-downtown", "store:san-jose", unit="km"), "km")
print("SF Downtown -> San Jose:", r.geodist(stores, "store:sf-downtown", "store:san-jose", unit="mi"), "mi")
print("Oakland coordinates:", r.geopos(stores, "store:oakland"))
print("Oakland geohash:", r.geohash(stores, "store:oakland"))

# %% [markdown]
# ## 3. Driver dispatch
#
# Drivers report their location every few seconds. Calling `GEOADD` on an existing member
# **moves** it. When a driver accepts a ride, `ZREM` removes them from the *available*
# index, because a geo index is a sorted set.

# %%
available = PREFIX + "drivers:available"
r.geoadd(available, (-122.4100, 37.7800, "driver:7"))
r.geoadd(available, (-122.4300, 37.7700, "driver:12"))
r.geoadd(available, (-122.3900, 37.7950, "driver:31"))


def dispatch(lon: float, lat: float) -> str | None:
    hits = r.geosearch(available, longitude=lon, latitude=lat, radius=5, unit="km",
                       sort="ASC", count=1, withdist=True)
    if not hits:
        return None
    driver, dist = hits[0]
    r.zrem(available, driver)  # no longer available
    print(f"  dispatched {driver} ({dist:.2f} km away)")
    return driver


print("rider at the Ferry Building:")
dispatch(-122.3937, 37.7955)

print("driver:12 moves north; a new rider requests near Union Square:")
r.geoadd(available, (-122.4075, 37.7880, "driver:12"))
dispatch(-122.4075, 37.7880)
print("remaining available drivers:", r.zrange(available, 0, -1))

# %% [markdown]
# ## 4. It's a Sorted Set underneath
#
# The score is the geohash encoded as a 52-bit integer.

# %%
print("TYPE:", r.type(stores))
print("ZCARD:", r.zcard(stores))
print("first two members with geohash scores:", r.zrange(stores, 0, 1, withscores=True))

# %% [markdown]
# ## Clean up

# %%
for key in r.scan_iter(match=PREFIX + "*"):
    r.unlink(key)
print("Done.")
