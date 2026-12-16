# Maintainer Notes

The `.py` files are the source of truth. They use "percent" cell markers
(`# %%` and `# %% [markdown]`). After editing a lab, regenerate the notebooks:

```bash
python tools/build_notebooks.py
```

Each lab writes its keys under `workshop:<module>:*` and cleans them up when it starts and
when it finishes, so the labs can run in any order against a shared instance.
