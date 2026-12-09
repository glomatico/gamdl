# Private dependency packaging

Gamdl tracks two unmodified Git submodules, pinned to the commits in
[`dependencies.json`](dependencies.json):

| Submodule | Packaged form |
| --- | --- |
| `native/vendor/apple-auth` | SDK statically linked into `gamdl._native`, with private Python bindings |
| `vendor/kotone` | Python modules under `gamdl._vendor.kotone` |

Initialize a development checkout with:

```sh
git submodule update --init --recursive
uv sync --locked
```

`backend.py` delegates PEP 517/660 builds to maturin after running
`stage_vendor.py`. The staging step copies runtime Python modules and license
notices from the submodules into ignored directories under `src/gamdl/_vendor`.
These generated copies are included in wheels and source distributions, but
are not tracked in Gamdl's Git history. No standalone dependency CLI is shipped.
Kotone uses the normal `cryptography` Python dependency.

The same step applies the existing apple-auth Python adaptations: private
relative imports, the native extension's C ABI address table, and disabled
HTTP timing collection. CMake generates the SDK's GCC 10 compatibility header
in its build directory. Neither step edits a submodule.

When invoking maturin directly (rather than `uv build` or `pip`), stage first:

```sh
python build_support/stage_vendor.py
maturin build --release
```

Source distributions contain the upstream inputs and build support needed to
repeat staging without Git or fetching either submodule. Rust/CMake build
dependencies still need to be installed or cached; see
[`native/apple_auth/README.md`](../native/apple_auth/README.md).

To update a dependency, check out an exact upstream commit in its submodule,
update `dependencies.json`, and review any adaptation changes. Build from the
checkout and from the resulting source archive, then run the installed-wheel
SDK/Kotone smoke tests before committing the new reference. CI checks out
submodules explicitly before building release artifacts.
