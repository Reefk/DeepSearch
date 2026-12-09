"""Tests of the HNSW index need usearch, which Windows Smart App Control can block.

On the owner's laptop the block is outside our control (it started on 2026-12-09), so those tests
are skipped there, with the reason shown. On CI usearch must load: there a missing usearch fails
the run, so HNSW is never left untested (owner's decision, 2026-12-09).
"""

import os

import pytest

from deepsearch.store.vectors import usearch_problem


def on_ci() -> bool:
    return os.environ.get("CI", "").lower() == "true"  # GitHub Actions sets CI=true


def require_usearch(*, module_level: bool = False) -> None:
    """Skip the calling test (or the whole module) when usearch can't be loaded here; on CI,
    fail instead."""
    problem = usearch_problem()
    if problem is None:
        return
    if on_ci():
        pytest.fail(f"usearch must load on CI, but: {problem}", pytrace=False)
    pytest.skip(
        f"usearch is blocked on this computer (Windows Smart App Control?): {problem}",
        allow_module_level=module_level,
    )
