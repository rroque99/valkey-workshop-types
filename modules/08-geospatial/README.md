# Module 08: Geospatial

**Time:** 15 minutes
**Lab:** [`geospatial.py`](geospatial.py) / [`geospatial.ipynb`](geospatial.ipynb)

## What it is

Geospatial indexes store **longitude/latitude points** and answer proximity queries:
"what's within 5 km of me?" or "what's inside this box?". Internally, a geo index is a
**Sorted Set** whose scores are 52-bit geohashes. That means `TYPE` reports `zset`, and
you can use sorted-set commands such as `ZREM` and `ZCARD` on it.

## When to use it

| Use geospatial for... | Example |
|---|---|
| "Near me" search | stores, restaurants, chargers within a radius |
| Matching and dispatch | nearest available driver or technician |
| Geofencing checks | is this device within N km of a site? |
| Distance calculations | `GEODIST` between two places |

## When to use something else

- **Complex polygons, routing, or GIS analytics:** use a dedicated GIS database. Valkey
  handles radius and box queries on points.
- **Combining location with other filters** (category, rating, vectors): store the
  attributes in a hash and filter in the app, or use **Search** (Module 12).

## Key commands

| Command | Purpose |
|---|---|
| `GEOADD key [NX\|XX] [CH] lon lat member ...` | Adds points. **Note the order: longitude first** |
| `GEOSEARCH key FROMMEMBER m \| FROMLONLAT lon lat  BYRADIUS r unit \| BYBOX w h unit  [ASC\|DESC] [COUNT n [ANY]] [WITHDIST] [WITHCOORD]` | Searches by radius or box |
| `GEOSEARCHSTORE dest src ...` | Stores search results in another key |
| `GEODIST key m1 m2 [m\|km\|mi\|ft]` | Distance between two members |
| `GEOPOS key member ...` | Returns stored coordinates |
| `GEOHASH key member ...` | Returns standard geohash strings |

Units: `m`, `km`, `mi`, `ft`.

## Try it in valkey-cli

```text
> GEOADD stores -122.4194 37.7749 "sf-downtown" -122.2711 37.8044 "oakland" -121.8863 37.3382 "san-jose"
(integer) 3
> GEODIST stores sf-downtown oakland km
"13.4419"
> GEOSEARCH stores FROMLONLAT -122.40 37.79 BYRADIUS 20 km ASC WITHDIST
1) 1) "sf-downtown"
   2) "2.3937"
2) 1) "oakland"
   2) "11.4414"
```
