"""Dynamic period-expression resolution for ``doxtr_roadmap``.

Delegates to :mod:`doxtr_data_core.periods` while preserving the full historical
``doxtr_roadmap.period_expr`` API surface for backward compatibility.
"""

from __future__ import annotations

from doxtr_data_core.periods import (  # noqa: F401
    PERIOD_REF_SIGIL,
    PeriodExprError,
    ResolutionContext,
    RowWindowError,
    Window,
    _CALENDAR_PERIOD_DISPATCH,
    _DEFAULT_BUSINESS_WEEKDAYS,
    _SIBLING_REF_RE,
    _UNIT_DISPATCH,
    _VALID_ON_MISS,
    _WEEKDAY_NAMES,
    _add_months,
    _coerce_hook_result,
    _days_in_month,
    _invoke_calendar_loader,
    _load_hook,
    _month_window,
    _pick_neighbor,
    _quarter_window,
    _resolve_anchor_edge,
    _resolve_calendar_file,
    _sibling_reference,
    _week_window,
    _year_window,
    add_business_days,
    apply_relative_terms,
    business_weekdays_from_config,
    default_calendar_loader,
    is_period_ref,
    load_calendar_file,
    needs_computation,
    resolve_cell_edge,
    resolve_period_token,
    resolve_row_window,
    split_anchor_and_tail,
    try_parse_relative_date,
    try_resolve_calendar_math,
    try_resolve_hooks,
    try_resolve_named_calendar,
)
