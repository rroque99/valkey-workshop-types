# Module 11: Bloom Filters (module)

**Time:** 15 minutes
**Lab:** [`bloom.py`](bloom.py) / [`bloom.ipynb`](bloom.ipynb)

## What it is

The **Valkey Bloom** module, which ships with Tanzu Valkey, adds a **Bloom filter** type: a
space-efficient, probabilistic set that answers one question, **"have I possibly seen this
item?"**

- **"No"** is always correct. There are no false negatives.
- **"Yes"** is correct with a probability you configure. The *false-positive rate* might
  be 1% or 0.1%.
- You can't list items or remove them.

A filter sized for 1 million items at 1% error takes about **1.2 MB**, no matter how long
the items are. By default, filters **scale**: when one fills up, the module adds a larger
sub-filter, so you can keep adding items.

`TYPE` reports `bloomfltr`. Loading on Tanzu Valkey:

```conf
loadmodule /etc/tanzu-valkey/valkey-modules/valkey_bloom.so
```

## When to use it

| Use a Bloom filter for... | Example |
|---|---|
| Avoiding expensive lookups for things that don't exist | check before hitting the DB or an API |
| "Has this user already seen this?" | feed and recommendation de-duplication |
| Username, coupon, or short-code availability pre-checks | fast "probably taken" |
| Crawlers and pipelines: skip already-processed URLs and IDs | web crawling, ETL de-dup |
| Fraud and abuse lists | known-bad IPs and card fingerprints |

## When to use something else

- **You need exact answers or need to remove items:** use a **Set**.
- **You only need a count of distinct items:** use a **HyperLogLog**.
- **Dense integer IDs:** a **Bitmap** is exact and also compact.

## Key commands

| Command | Purpose |
|---|---|
| `BF.RESERVE key error_rate capacity [EXPANSION n] [NONSCALING]` | Creates a filter with an explicit size and accuracy |
| `BF.ADD` / `BF.MADD` | Adds items. Returns 1 if the item was new, 0 if it was (probably) already there |
| `BF.EXISTS` / `BF.MEXISTS` | Membership tests |
| `BF.INSERT key [CAPACITY n] [ERROR r] [EXPANSION n] [NOCREATE] [NONSCALING] ITEMS i ...` | Creates if needed and adds, in one command |
| `BF.CARD` | Number of items added |
| `BF.INFO key [CAPACITY\|SIZE\|FILTERS\|ITEMS\|ERROR\|EXPANSION ...]` | Filter statistics |

If you `BF.ADD` to a key that doesn't exist, the module creates a filter with default
capacity and error rate. Use `BF.RESERVE` when you know your expected volume.

## Try it in valkey-cli

```text
> BF.RESERVE seen:urls 0.001 100000
OK
> BF.MADD seen:urls https://valkey.io https://example.com
1) (integer) 1
2) (integer) 1
> BF.EXISTS seen:urls https://valkey.io
(integer) 1
> BF.EXISTS seen:urls https://never-crawled.dev
(integer) 0
> BF.INFO seen:urls
```
