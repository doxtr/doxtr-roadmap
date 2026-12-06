"""Parser for per-file ``:file:`` option brackets and calendar option strings.

This module implements the small option grammar that lets a user attach
processing directives to an individual ``:file:`` spec (or a
``doxtr_roadmap_period_calendars_options`` entry) so that non-essential
columns can be dropped, or a file can be loaded purely as a reference without
rendering any bars.

Grammar
-------
An option string is the text inside ``[...]`` appended directly to a filename::

    sprints/sprint-01.csv[ignore=section,link;norender]
    planning/roadmap.xlsx[sheet=Q1 Plan;cell-range=A1:H25;ignore=tags]

- Options are separated by ``;``.
- Each option is either:
    * a **bare flag** — a single identifier (e.g. ``norender``); or
    * a **key=value** pair (e.g. ``ignore=section,link`` or ``sheet=Q1 Plan``).
- Whitespace around separators, keys, and values is ignored.
- Keys and flags are matched case-insensitively.

Supported options
------------------
``ignore=<col>[,<col>...]``
    Blank the named column(s) for every row loaded from this spec, at parse
    time.  Downstream filtering (``:tags:`` / ``:query:``), the link appendix,
    and rendering all see the suppressed (empty) value.  Only columns present
    in the configured *ignorable* set are accepted; attempting to ignore a
    strictly-required column (``name`` / ``start`` / ``end``) raises
    :class:`FileOptionError`.

``norender`` (flag)
    Load and parse the file normally (so its rows remain available for
    period-name resolution and are documented in the source data), but emit no
    bars from this file into the generated diagram.

``sheet=<name-or-index>``
    Worksheet name or 0-based tab index for spreadsheet workbooks
    (``.xlsx``, ``.xlsm``, ``.ods``, ``.fods``).

``cell-range=<A1:Z99>`` (alias ``range=<A1:Z99>``)
    Optional A1 cell range slice inside the selected worksheet.

``format=<fmt>``
    Explicit data format override (``auto``, ``csv``, ``tsv``, ``xlsx``,
    ``xlsm``, ``ods``, ``fods``, ``rst``, ``grid``, ``simple``, ``list``).

``delim=<char-or-alias>``
    CSV/TSV field delimiter (single character or ``tab``, ``space``,
    ``\\t``, ``U+XXXX``).

``header-rows=<N>``
    Number of leading header rows (non-negative integer).

``encoding=<codec>``
    Character encoding override for text-based files.

``evaluate-formulas=<true|false>``
    Evaluate cached formula values (``true``, default) vs. raw formula text
    (``false``) for ``.xlsx`` / ``.xlsm`` workbooks.

``unmerge-fill=<repeat|empty>``
    How merged spreadsheet cells are expanded across covered cells (default
    ``repeat``).

The parser is deliberately dependency-free so it can be unit-tested in
isolation and reused by both the directive and the period-calendar loader.
"""

import re
from typing import NamedTuple, Optional, Tuple

__all__ = [
    "FileOptionError",
    "FileOptions",
    "split_spec_and_options",
    "parse_file_options",
]


class FileOptionError(ValueError):
    """Raised when a ``:file:`` option bracket is malformed or references an
    unknown option / non-ignorable column."""


class FileOptions(NamedTuple):
    """Parsed per-file processing options.

    Fields
    ------
    ignore_columns:
        Frozen set of column names to blank at parse time (already validated
        against the ignorable set).  May be empty.
    norender:
        ``True`` when the file's rows must be loaded but not rendered as bars.
    sheet:
        Optional worksheet name or 0-based index for spreadsheets.
    cell_range:
        Optional A1 cell range slice for spreadsheets.
    format:
        Optional explicit format override (``csv``, ``tsv``, ``xlsx``, etc.).
    delimiter:
        Optional delimiter override for CSV/TSV files.
    header_rows:
        Optional number of leading header rows.
    encoding:
        Optional text encoding override.
    evaluate_formulas:
        Optional ``data_only`` flag for Excel workbooks.
    unmerge_fill:
        Optional merged-cell expansion mode (``"repeat"`` or ``"empty"``).
    """

    ignore_columns: frozenset
    norender: bool = False
    sheet: Optional[str] = None
    cell_range: Optional[str] = None
    format: Optional[str] = None
    delimiter: Optional[str] = None
    header_rows: Optional[int] = None
    encoding: Optional[str] = None
    evaluate_formulas: Optional[bool] = None
    unmerge_fill: Optional[str] = None


# An empty options object — the common "no bracket present" case.
_EMPTY = FileOptions(ignore_columns=frozenset(), norender=False)

# Recognised bare flags (case-insensitive).
_KNOWN_FLAGS = frozenset({"norender"})

# Recognised key=value option keys (case-insensitive).
_KNOWN_KEYS = frozenset({
    "ignore",
    "sheet",
    "cell-range",
    "range",
    "format",
    "delim",
    "header-rows",
    "encoding",
    "evaluate-formulas",
    "unmerge-fill",
})

_VALID_FORMATS = frozenset({
    "auto",
    "csv",
    "tsv",
    "xlsx",
    "xlsm",
    "ods",
    "fods",
    "rst",
    "grid",
    "simple",
    "list",
})

_VALID_UNMERGE_MODES = frozenset({"repeat", "empty"})

_BOOL_TRUE = frozenset({"true", "1", "yes", "on"})
_BOOL_FALSE = frozenset({"false", "0", "no", "off"})

# A filename spec optionally followed by a single trailing ``[...]`` bracket.
# The bracket, when present, must be the last thing in the token so that glob
# metacharacters ``[`` used *inside* a path (character classes) are not
# mistaken for an option bracket unless they close at the very end.
_SPEC_BRACKET_RE = re.compile(r"^(?P<file>.*?)\[(?P<opts>[^\[\]]*)\]\s*$", re.DOTALL)


def split_spec_and_options(spec: str) -> Tuple[str, Optional[str]]:
    """Split a raw ``:file:`` spec into ``(filename, options_or_None)``.

    A trailing ``[...]`` bracket is interpreted as an option block and stripped
    from the returned filename.  When no trailing bracket is present the whole
    spec is returned as the filename and *options* is ``None``.

    Only a bracket that closes at the very end of the token is treated as an
    option block; this keeps glob character-classes such as ``file[0-9].csv``
    working (they do not close at end-of-token) while still allowing
    ``file[0-9].csv[ignore=tags]``.

    Parameters
    ----------
    spec:
        A single filename spec token (already split off from the space/comma
        separated ``:file:`` value).

    Returns
    -------
    tuple
        ``(filename, options_str_or_None)``.  *filename* is stripped of
        surrounding whitespace.
    """
    m = _SPEC_BRACKET_RE.match(spec)
    if not m:
        return spec.strip(), None
    return m.group("file").strip(), m.group("opts")


def _require_nonempty(key: str, raw_value: str) -> str:
    val = raw_value.strip()
    if not val:
        raise FileOptionError(f"{key}= requires a non-empty value")
    return val


def _parse_bool_option(key: str, raw_value: str) -> bool:
    val = raw_value.strip().lower()
    if val in _BOOL_TRUE:
        return True
    if val in _BOOL_FALSE:
        return False
    raise FileOptionError(
        f"{key}= must be true/false (got {raw_value.strip()!r})"
    )


def parse_file_options(options_str, ignorable_columns) -> FileOptions:
    """Parse an option string (the text between ``[`` and ``]``).

    Parameters
    ----------
    options_str:
        The raw text inside the brackets, or ``None`` when no bracket was
        present (returns the empty options object).
    ignorable_columns:
        Iterable of column names that may appear in an ``ignore=`` list.
        Columns outside this set raise :class:`FileOptionError`.

    Returns
    -------
    FileOptions

    Raises
    ------
    FileOptionError
        On an unknown option key/flag, a malformed segment, invalid option
        value, or an ``ignore=`` value naming a non-ignorable column.
    """
    if options_str is None:
        return _EMPTY

    allowed_cols = {c.strip() for c in ignorable_columns if c and c.strip()}

    ignore_cols: set = set()
    norender = False
    sheet: Optional[str] = None
    cell_range: Optional[str] = None
    fmt: Optional[str] = None
    delimiter: Optional[str] = None
    header_rows: Optional[int] = None
    encoding: Optional[str] = None
    evaluate_formulas: Optional[bool] = None
    unmerge_fill: Optional[str] = None

    for raw_seg in options_str.split(";"):
        seg = raw_seg.strip()
        if not seg:
            continue  # tolerate empty segments (e.g. trailing ';')

        if "=" in seg:
            key, _, value = seg.partition("=")
            key = key.strip().lower()
            if key not in _KNOWN_KEYS:
                raise FileOptionError(
                    f"unknown file option key {key!r} "
                    f"(supported: {', '.join(sorted(_KNOWN_KEYS))})"
                )
            if key == "ignore":
                cols = [c.strip() for c in value.split(",") if c.strip()]
                if not cols:
                    raise FileOptionError(
                        "ignore= requires at least one column name"
                    )
                for col in cols:
                    if col not in allowed_cols:
                        raise FileOptionError(
                            f"column {col!r} cannot be ignored "
                            f"(ignorable columns: "
                            f"{', '.join(sorted(allowed_cols)) or '(none)'})"
                        )
                    ignore_cols.add(col)
            elif key == "sheet":
                sheet = _require_nonempty(key, value)
            elif key in ("cell-range", "range"):
                cell_range = _require_nonempty(key, value)
            elif key == "format":
                candidate = _require_nonempty(key, value).lower()
                if candidate not in _VALID_FORMATS:
                    raise FileOptionError(
                        f"unknown format {candidate!r} "
                        f"(supported: {', '.join(sorted(_VALID_FORMATS))})"
                    )
                fmt = candidate
            elif key == "delim":
                delimiter = _require_nonempty(key, value)
            elif key == "header-rows":
                raw_hr = _require_nonempty(key, value)
                try:
                    parsed_hr = int(raw_hr)
                except ValueError as exc:
                    raise FileOptionError(
                        f"header-rows= must be a non-negative integer (got {raw_hr!r})"
                    ) from exc
                if parsed_hr < 0:
                    raise FileOptionError(
                        f"header-rows= must be a non-negative integer (got {raw_hr!r})"
                    )
                header_rows = parsed_hr
            elif key == "encoding":
                encoding = _require_nonempty(key, value)
            elif key == "evaluate-formulas":
                evaluate_formulas = _parse_bool_option(key, value)
            elif key == "unmerge-fill":
                candidate = _require_nonempty(key, value).lower()
                if candidate not in _VALID_UNMERGE_MODES:
                    raise FileOptionError(
                        f"unmerge-fill= must be 'repeat' or 'empty' (got {candidate!r})"
                    )
                unmerge_fill = candidate
        else:
            flag = seg.lower()
            if flag not in _KNOWN_FLAGS:
                raise FileOptionError(
                    f"unknown file option flag {flag!r} "
                    f"(supported flags: {', '.join(sorted(_KNOWN_FLAGS))}; "
                    f"key=value options: {', '.join(sorted(_KNOWN_KEYS))})"
                )
            if flag == "norender":
                norender = True

    return FileOptions(
        ignore_columns=frozenset(ignore_cols),
        norender=norender,
        sheet=sheet,
        cell_range=cell_range,
        format=fmt,
        delimiter=delimiter,
        header_rows=header_rows,
        encoding=encoding,
        evaluate_formulas=evaluate_formulas,
        unmerge_fill=unmerge_fill,
    )
