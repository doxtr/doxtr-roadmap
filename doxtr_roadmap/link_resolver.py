"""Link resolution for ``doxtr_roadmap``.

Delegates to :mod:`doxtr_data_core.links`.
"""

from __future__ import annotations

from doxtr_data_core.links import (  # noqa: F401
    XLinkResolver,
    _local_xlink_scan,
    parse_xlink_role,
)


class LinkResolver(XLinkResolver):
    """Backward-compatible alias pinning ``_doxtr_roadmap_warned`` on ``env``."""

    def __init__(self, app, _warned=None):
        super().__init__(
            app,
            warned_env_key="_doxtr_roadmap_warned",
            _warned=_warned,
        )
