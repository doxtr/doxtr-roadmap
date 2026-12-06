"""Tag parsing and filtering helpers for ``doxtr_roadmap``.

Delegates to :mod:`doxtr_data_core.tags` while keeping full backward
compatibility for ``doxtr_roadmap_allowed_tags`` /
``doxtr_roadmap_allowed_tag_patterns`` and local fallback unit tests.
"""

from __future__ import annotations

from doxtr_data_core.tags import (  # noqa: F401
    _compile_tag_patterns,
    _local_match_tag_pattern,
    _local_parse_tag_list,
    _local_resolve_tag_info,
    _xlink_present,
    match_tag_pattern,
    parse_nested_tags,
    parse_row_tags,
    parse_tag_list,
    resolve_tag_info,
    row_matches_filter,
)
from doxtr_data_core.tags import is_tag_allowed as _core_is_tag_allowed


def is_tag_allowed(tag: str, config) -> bool:
    """Check whether *tag* is permitted by roadmap, shared core, or xlink allow-lists."""
    return _core_is_tag_allowed(tag, config, prefix="doxtr_roadmap_")
