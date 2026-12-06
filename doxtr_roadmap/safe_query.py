"""Restricted AST-based query evaluator for ``doxtr_roadmap``.

Delegates to :mod:`doxtr_data_core.query`.
"""

from __future__ import annotations

from doxtr_data_core.query import (  # noqa: F401
    QueryError,
    _ALLOWED_NODES,
    _CMP_OPS,
    _UNARY_OPS,
    evaluate_query,
)
