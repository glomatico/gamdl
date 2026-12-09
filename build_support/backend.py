"""PEP 517/660 hooks: stage private dependencies, then delegate to maturin."""

from pathlib import Path

import maturin

from stage_vendor import stage


def __getattr__(name):
    hook = getattr(maturin, name)
    if not name.startswith(("build_", "prepare_metadata_")):
        return hook

    def staged(*args, **kwargs):
        stage(Path(__file__).resolve().parent.parent)
        return hook(*args, **kwargs)

    return staged
