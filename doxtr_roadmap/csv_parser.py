"""Tabular data parser for doxtr_roadmap.

Loads roadmap items from files (CSV, TSV, XLSX, XLSM, ODS, FODS, and RST
grid/simple/list tables), remote CSV/TSV URLs, or inline strings via
:mod:`doxtr_data_core.readers`, returning a structured list suitable for
:func:`generator.generate_puml`.

Canonical columns (matched case-insensitively):
    section, name, start, end, row_group, link, tags, color

Two-pass subtask detection:
    Pass 1 — collect all top-level task names.
    Pass 2 — rows whose ``section`` column matches a known top-level task name
             are attached as subtasks directly after that parent task.

Multi-file combining:
    :func:`load_items_from_files` accepts an ordered iterable of file paths and
    chains all rows from every file into a **single** two-pass run so that
    sections with the same name merge across files and subtasks can reference
    parent tasks defined in a different file.
"""

import csv
import io
import itertools
import datetime
import warnings
from pathlib import Path
from typing import Any, Mapping, NamedTuple, Optional
from urllib.parse import urlparse

from doxtr_data_core.model import TableModel, unmerge_table
from doxtr_data_core.readers import (
    detect_format_from_path,
    load_table_from_file,
    load_table_from_string,
    parse_delimiter,
    read_csv_url,
)


# ---------------------------------------------------------------------------
# Column model
# ---------------------------------------------------------------------------

#: Canonical CSV column names understood by the parser.
COLUMNS = (
    "section", "name", "start", "end", "row_group", "link", "tags", "color",
)

#: Sentinel value in the ``color`` column that resets the effective colour back
#: to the roadmap default (i.e. stops inheritance and falls back to
#: ``bar.done_color``).  Compared case-insensitively.
COLOR_DEFAULT_SENTINEL = "default"

#: Columns that are strictly required to render a bar and therefore may never
#: be blanked via a per-file ``ignore=`` option.  ``section`` is not required
#: (rows with a blank section simply render without a ``-- ... --`` header).
REQUIRED_COLUMNS = frozenset({"name", "start", "end"})

#: Default set of columns a user may suppress per-file (everything that is not
#: strictly required).  Surfaced as the ``ignorable_columns`` config default.
DEFAULT_IGNORABLE_COLUMNS = tuple(c for c in COLUMNS if c not in REQUIRED_COLUMNS)


# ---------------------------------------------------------------------------
# TaskItem — typed NamedTuple replacing raw positional tuples  [E-1]
# ---------------------------------------------------------------------------

class TaskItem(NamedTuple):
    """A single roadmap task produced by the CSV parser.

    Fields
    ------
    name:
        Display name of the task.
    start:
        Start date string (ISO ``YYYY-MM-DD``).
    end:
        End date string (ISO ``YYYY-MM-DD``).  Equal to *start* for milestones.
    link:
        Raw ``link`` cell value (plain URL or ``:xlink:`id``` expression).
    tags:
        Raw comma-separated tags cell value.
    is_subtask:
        ``True`` when this row is a subtask (its CSV ``section`` column named
        a parent task rather than a section heading).
    color:
        The *effective* colour expression for this task after inheritance has
        been resolved by :func:`_resolve_colors`.  This is a raw, unresolved
        expression (a semantic ``dd:`` expression or a ``#hex`` string) — the
        mapping from expression to a static hex value happens later, in the
        directive, where the theme-core palette / dark-mode context is
        available.  ``None`` means "use the roadmap default colour" (either the
        section had no colour at all, or a ``default`` sentinel reset it).
    row_group:
        Non-empty string when this task shares a Gantt row with others in the
        same group; ``None`` otherwise.
    pid:
        Unique PlantUML identifier string appended by :func:`_assign_task_ids`.
        First occurrence of a display name keeps the name as its pid; later
        duplicates get a ``<name>__<n>`` suffix (starting at 2).
    """

    name: str
    start: str
    end: str
    link: str
    tags: str
    is_subtask: bool
    row_group: Optional[str]
    pid: str
    color: Optional[str] = None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def _as_opt_dict(reader_options: Optional[Mapping[str, Any]]) -> dict:
    return dict(reader_options) if reader_options is not None else {}


def _pick_opt(opts: Any, attr: str, ropts: dict, ropt_key: str, default: Any = None) -> Any:
    if opts is not None:
        val = getattr(opts, attr, None)
        if val is not None:
            return val
    val = ropts.get(ropt_key)
    return default if val is None else val


def _parse_header_override(
    header: Any,
    *,
    delimiter: str = ",",
    quotechar: str = '"',
    escapechar: Optional[str] = None,
    keepspace: bool = False,
) -> Optional[list]:
    """Normalise a ``header`` override (sequence or delimited string) into column names."""
    if header is None:
        return None
    if isinstance(header, (list, tuple)):
        return [str(h) if keepspace else str(h).strip() for h in header]
    reader_kwargs: dict = {"delimiter": delimiter, "quotechar": quotechar}
    if escapechar:
        reader_kwargs["escapechar"] = escapechar
    parsed = next(csv.reader(io.StringIO(str(header)), **reader_kwargs), [])
    return [c if keepspace else c.strip() for c in parsed]


def _cell_to_roadmap_str(cell: Any, col_name: str) -> str:
    """Convert a :class:`~doxtr_data_core.model.Cell` into a roadmap string cell."""
    val = getattr(cell, "value", None)
    if col_name in ("start", "end"):
        if isinstance(val, datetime.datetime):
            return val.date().isoformat()
        if isinstance(val, datetime.date):
            return val.isoformat()
    raw = getattr(cell, "raw", "")
    return "" if raw is None else str(raw)


def _table_model_to_row_dicts(
    model: TableModel,
    *,
    unmerge_fill: str = "repeat",
    header_override: Optional[list] = None,
) -> list:
    """Convert a :class:`TableModel` into normalised lowercase-keyed row dicts."""
    if model.has_merges:
        model = unmerge_table(model, unmerge_fill)

    body_rows = list(model.rows)
    if header_override is not None:
        col_names = [str(h).strip().lower() for h in header_override]
    elif model.headers:
        col_names = [c.raw.strip().lower() for c in model.headers[-1].cells]
    elif body_rows:
        # Handle tables whose source parser produced no thead (e.g. bare two-level
        # RST bullet lists or header_rows=0 without an explicit :header: override).
        col_names = [c.raw.strip().lower() for c in body_rows[0].cells]
        body_rows = body_rows[1:]
    else:
        return []

    if not body_rows or not any(col_names):
        return []

    out_rows: list = []
    for row in body_rows:
        row_dict: dict = {}
        for col_idx, col_name in enumerate(col_names):
            if not col_name or col_idx >= len(row.cells):
                continue
            row_dict[col_name] = _cell_to_roadmap_str(row.cells[col_idx], col_name)
        if not any(v.strip() for v in row_dict.values()):
            continue
        out_rows.append(row_dict)
    return out_rows


def _read_rows_from_file(
    path,
    *,
    opts: Any = None,
    reader_options: Optional[Mapping[str, Any]] = None,
) -> list:
    """Load one file (any supported format) and return normalised row dicts."""
    ropts = _as_opt_dict(reader_options)
    fmt = _pick_opt(opts, "format", ropts, "format", "auto")
    sheet = _pick_opt(opts, "sheet", ropts, "sheet", None)
    cell_range = _pick_opt(opts, "cell_range", ropts, "cell_range", None)
    header_rows = _pick_opt(opts, "header_rows", ropts, "header_rows", None)
    header = ropts.get("header")
    evaluate_formulas = _pick_opt(
        opts, "evaluate_formulas", ropts, "evaluate_formulas", True
    )
    encoding = _pick_opt(opts, "encoding", ropts, "encoding", "utf-8-sig")
    delimiter = _pick_opt(opts, "delimiter", ropts, "delimiter", None)
    quotechar = ropts.get("quotechar") or '"'
    escapechar = ropts.get("escapechar") or None
    keepspace = bool(ropts.get("keepspace", False))
    unmerge_fill = _pick_opt(opts, "unmerge_fill", ropts, "unmerge_fill", "repeat")

    eff_fmt = (
        detect_format_from_path(path)
        if fmt in ("auto", "", None)
        else str(fmt).lower()
    )
    eff_header_rows = header_rows
    if eff_header_rows is None and header is not None:
        eff_header_rows = 0

    try:
        model = load_table_from_file(
            path,
            format=eff_fmt,
            sheet=sheet,
            cell_range=cell_range,
            header_rows=eff_header_rows,
            evaluate_formulas=evaluate_formulas,
            encoding=encoding,
            delimiter=delimiter,
            quotechar=quotechar,
            escapechar=escapechar,
            keepspace=keepspace,
            header=header,
        )
    except (OSError, csv.Error, ValueError):
        raise
    except Exception as exc:
        raise ValueError(f"Could not read roadmap file {path}: {exc}") from exc

    hdr_override = None
    if header is not None:
        if eff_fmt == "tsv" and delimiter is None:
            hdr_delim = "\t"
        elif delimiter is not None and eff_fmt in ("csv", "tsv"):
            hdr_delim = parse_delimiter(delimiter, default=",")
        else:
            hdr_delim = ","
        hdr_override = _parse_header_override(
            header,
            delimiter=hdr_delim,
            quotechar=quotechar,
            escapechar=escapechar,
            keepspace=keepspace,
        )

    return _table_model_to_row_dicts(
        model,
        unmerge_fill=unmerge_fill,
        header_override=hdr_override,
    )


def load_items_from_files(paths, options=None, *, reader_options=None) -> list:
    """Load roadmap items from multiple files of any supported format, combining them as one.

    Supports ``.csv``, ``.tsv``, ``.xlsx``, ``.xlsm``, ``.ods``, ``.fods``, and
    ``.rst`` / ``.rsti`` (grid, simple, and list tables) via
    :func:`doxtr_data_core.readers.load_table_from_file`.

    All files are treated as a single roadmap: sections with the same name
    merge, and subtask/row-group relationships work across file boundaries.
    This is achieved by chaining every file's rows into a single iterable and
    passing it to :func:`_parse_rows` in one call.

    Per-file processing options
    ---------------------------
    *options*, when given, is a parallel iterable aligned with *paths*.  Each
    element is either ``None`` (no options) or a
    :class:`~doxtr_roadmap.file_options.FileOptions` describing per-file
    processing to apply **at parse time**, before rows are chained together:

    - ``ignore_columns`` — every named column is blanked for that file's rows.
    - ``norender`` — the file's rows are parsed (so missing/malformed files still
      surface errors and period lookups still see them when reloaded without
      ``norender``) but are **not** emitted into the diagram.
    - ``sheet``, ``cell_range``, ``format``, ``delimiter``, ``header_rows``,
      ``encoding``, ``evaluate_formulas``, ``unmerge_fill`` — per-file reader
      overrides layered on top of *reader_options*.

    Parameters
    ----------
    paths:
        Ordered iterable of :class:`pathlib.Path` or path strings.
    options:
        Optional parallel iterable of
        :class:`~doxtr_roadmap.file_options.FileOptions` (or ``None`` entries),
        one per path.  When shorter than *paths* the remaining files get no
        options; when ``None`` no per-file processing is applied.
    reader_options:
        Optional mapping of directive-level reader defaults (``format``,
        ``sheet``, ``cell_range``, ``evaluate_formulas``, ``header_rows``,
        ``header``, ``delimiter``, ``quotechar``, ``escapechar``, ``keepspace``,
        ``encoding``, ``unmerge_fill``).

    Returns
    -------
    list
        Parsed sections list (see :func:`_parse_rows` for structure).
    """
    paths = list(paths)
    opts_list = list(options) if options is not None else []

    all_rows: list = []
    for idx, path in enumerate(paths):
        opts = opts_list[idx] if idx < len(opts_list) else None
        ignore_cols = getattr(opts, "ignore_columns", None) or frozenset()
        rows = _read_rows_from_file(path, opts=opts, reader_options=reader_options)
        # A norender file is read (so missing/corrupt files surface their
        # error here), then skipped from rendered rows.
        if getattr(opts, "norender", False):
            continue
        for row in rows:
            if ignore_cols:
                row = _blank_columns(row, ignore_cols)
            all_rows.append(row)
    return _parse_rows(iter(all_rows))


def _blank_columns(row: dict, ignore_cols) -> dict:
    """Return a shallow copy of *row* with each column in *ignore_cols* blanked.

    Blanking (rather than deleting) keeps the key present so the downstream
    ``row.get(col, "")`` calls in :func:`_parse_rows` behave identically to a
    genuinely empty cell.

    Parameters
    ----------
    row:
        A single normalised row dict.
    ignore_cols:
        Iterable of column names to blank.

    Returns
    -------
    dict
        A new dict; the original *row* is not mutated.
    """
    out = dict(row)
    for col in ignore_cols:
        out[str(col).strip().lower()] = ""
    return out


def load_items_from_file(path, *, options=None, reader_options=None) -> list:
    """Load roadmap items from a single file on disk (CSV, TSV, XLSX, XLSM, ODS, FODS, RST).

    Parameters
    ----------
    path:
        :class:`pathlib.Path` or path string pointing to the data file.
    options:
        Optional :class:`~doxtr_roadmap.file_options.FileOptions`.
    reader_options:
        Optional mapping of reader defaults.

    Returns
    -------
    list
        Parsed sections list (see :func:`_parse_rows` for structure).
    """
    opts_list = [options] if options is not None else None
    return load_items_from_files([path], opts_list, reader_options=reader_options)


def load_items_from_string(
    text: str,
    *,
    format: str = "auto",
    delimiter: Optional[str] = None,
    quotechar: str = '"',
    escapechar: Optional[str] = None,
    keepspace: bool = False,
    header: Any = None,
    header_rows: Optional[int] = None,
    unmerge_fill: str = "repeat",
) -> list:
    """Load roadmap items from an inline string (CSV, TSV, or RST grid/simple/list table).

    Parameters
    ----------
    text:
        Inline tabular text.
    format:
        Explicit format (``"auto"``, ``"csv"``, ``"tsv"``, ``"rst"``,
        ``"grid"``, ``"simple"``, ``"list"``).

    Returns
    -------
    list
        Parsed sections list (see :func:`_parse_rows` for structure).

    Raises
    ------
    ValueError
        If *text* is empty or cannot be parsed.
    """
    if not text or not text.strip():
        raise ValueError("Inline CSV content is empty; provide a header row.")

    cleaned = text.strip("\r\n")
    eff_header_rows = header_rows
    if eff_header_rows is None and header is not None:
        eff_header_rows = 0

    eff_delim = "," if delimiter is None else delimiter
    model = load_table_from_string(
        cleaned,
        format=format,
        header_rows=eff_header_rows,
        delimiter=eff_delim,
        quotechar=quotechar or '"',
        escapechar=escapechar or None,
        keepspace=bool(keepspace),
        header=header,
    )

    hdr_override = None
    if header is not None:
        hdr_delim = (
            "\t"
            if (model.source_format == "tsv" and delimiter is None)
            else (
                parse_delimiter(eff_delim, default=",")
                if model.source_format in ("csv", "tsv")
                else ","
            )
        )
        hdr_override = _parse_header_override(
            header,
            delimiter=hdr_delim,
            quotechar=quotechar or '"',
            escapechar=escapechar or None,
            keepspace=bool(keepspace),
        )

    rows = _table_model_to_row_dicts(
        model,
        unmerge_fill=unmerge_fill,
        header_override=hdr_override,
    )
    return _parse_rows(iter(rows))


def load_items_from_url(
    url: str,
    *,
    format: str = "auto",
    encoding: str = "utf-8-sig",
    delimiter: Optional[str] = None,
    quotechar: str = '"',
    escapechar: Optional[str] = None,
    keepspace: bool = False,
    header: Any = None,
    header_rows: Optional[int] = None,
    unmerge_fill: str = "repeat",
    timeout: float = 10.0,
) -> list:
    """Fetch a remote CSV/TSV over HTTP(S) and parse into roadmap sections."""
    fmt_lower = (format or "auto").lower()
    if fmt_lower not in ("auto", "csv", "tsv"):
        raise ValueError(
            f":url: only supports CSV/TSV formats (got format={format!r})"
        )
    url_path = urlparse(url).path.lower()
    default_delim = "\t" if (fmt_lower == "tsv" or url_path.endswith(".tsv")) else ","
    eff_delim = parse_delimiter(delimiter, default=default_delim)
    eff_header_rows = (0 if header is not None else 1) if header_rows is None else header_rows

    try:
        model = read_csv_url(
            url,
            encoding=encoding or "utf-8-sig",
            delimiter=eff_delim,
            quotechar=quotechar or '"',
            escapechar=escapechar or None,
            keepspace=bool(keepspace),
            header=header,
            header_rows=eff_header_rows,
            timeout=timeout,
        )
    except (OSError, csv.Error, ValueError):
        raise
    except Exception as exc:
        raise ValueError(f"Could not read roadmap URL {url}: {exc}") from exc

    hdr_override = None
    if header is not None:
        hdr_override = _parse_header_override(
            header,
            delimiter=eff_delim,
            quotechar=quotechar or '"',
            escapechar=escapechar or None,
            keepspace=bool(keepspace),
        )

    rows = _table_model_to_row_dicts(
        model,
        unmerge_fill=unmerge_fill,
        header_override=hdr_override,
    )
    return _parse_rows(iter(rows))


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _parse_rows(rows_iter) -> list:
    """Core two-pass CSV parsing logic.

    Returns a list of ``(section_name, tasks)`` tuples.  Each task is a
    :class:`TaskItem` with fields::

        TaskItem(name, start, end, link, tags, is_subtask, row_group, pid, color)

    The *pid* field is filled in by :func:`_assign_task_ids` after the two
    passes; the ``row_group`` and ``pid`` fields are set in pass 2 (``pid``
    is initially an empty placeholder and replaced by ``_assign_task_ids``).

    Parameters
    ----------
    rows_iter:
        An iterable of row dicts, each mapping column-name strings to cell
        values.  A :class:`csv.DictReader` is a suitable source, as is any
        iterable of ``dict`` objects (e.g. a pre-materialised list of rows
        from multiple files, as produced by :func:`load_items_from_files`).

    Returns
    -------
    list
        ``[(section, tasks)]`` where each element of *tasks* is a
        :class:`TaskItem`.
    """
    rows = []

    for row in rows_iter:
        group = (row.get("row_group") or "").strip() or None
        tags_cell = (row.get("tags") or "").strip()
        link_cell = (row.get("link") or "").strip()
        color_cell = (row.get("color") or "").strip()

        rows.append({
            "first":  (row.get("section") or "").strip(),
            "name":   (row.get("name") or "").strip(),
            "group":  group,
            "start":  (row.get("start") or "").strip(),
            "end":    (row.get("end") or "").strip(),
            "link":   link_cell,
            "tags":   tags_cell,
            "color":  color_cell,
        })

    if not rows:
        return []

    # Pass 1: collect names of all rows.  A row's ``first`` (section) column
    # names a *parent task* when it matches some row's ``name``; otherwise it
    # names a section heading.  Subtasks may themselves parent deeper subtasks
    # (sub-sub-…tasks), so parent detection keys on the full set of task
    # names, not only the top-level ones.
    task_names = {r["name"] for r in rows}

    # Pass 2: build sections in row order, inserting subtasks after parents.
    sections = []
    section_index = {}
    task_pos = {}   # task name → (section_idx, task_list_index)
    # task name → parent task name (None for top-level tasks).  Used by
    # _resolve_colors to walk the inheritance chain for recursive nesting.
    task_parent = {}
    # (section_idx, task_list_index) → depth (0 = top-level, 1 = subtask, …).
    # Stored keyed by identity of the task's position so _resolve_colors can
    # reconstruct nesting for arbitrary depth.
    task_depth = {}

    def _ensure_section(name):
        if name not in section_index:
            section_index[name] = len(sections)
            sections.append((name, []))
        return section_index[name]

    for r in rows:
        first, name = r["first"], r["name"]
        # Build a TaskItem with a placeholder pid (""); _assign_task_ids fills it.
        entry = TaskItem(
            name=name,
            start=r["start"],
            end=r["end"],
            link=r["link"],
            tags=r["tags"],
            is_subtask=False,  # may be overridden below
            row_group=r["group"],
            pid="",  # placeholder; filled by _assign_task_ids
            color=r["color"] or None,  # raw cell; resolved by _resolve_colors
        )
        # ``first`` names a parent task (rather than a section) when it matches
        # some row's name, is not itself already a section header, and is not
        # this same row.  This holds for arbitrarily deep nesting: a subtask
        # can name another subtask as its parent.
        is_child = (
            first in task_names
            and first not in section_index
            and first != name
            and first in task_pos
        )
        parent_unresolved = (
            first in task_names
            and first not in section_index
            and first != name
            and first not in task_pos
        )
        if is_child:
            sec_idx, parent_pos = task_pos[first]
            tasks = sections[sec_idx][1]
            parent_depth = task_depth[(sec_idx, parent_pos)]
            # Insert after the parent and its entire existing descendant
            # subtree (any following tasks whose depth is greater than the
            # parent's), so sibling subtasks stay grouped under their parent.
            insert_at = parent_pos + 1
            while insert_at < len(tasks) and (
                task_depth.get((sec_idx, insert_at), 0) > parent_depth
            ):
                insert_at += 1
            # Shift the recorded positions of every task at/after the insertion
            # point in this section by one, keeping task_pos / task_depth
            # consistent after the list grows.
            _shift_positions(task_pos, task_depth, sec_idx, insert_at)
            tasks.insert(insert_at, entry._replace(is_subtask=True))
            task_pos[name] = (sec_idx, insert_at)
            task_depth[(sec_idx, insert_at)] = parent_depth + 1
            task_parent[name] = first
        else:
            if parent_unresolved:
                warnings.warn(
                    f"doxtr-roadmap: subtask '{name}' references parent '{first}' "
                    f"which has not been seen yet; treating '{first}' as a section.",
                    UserWarning,
                    stacklevel=2,
                )
            idx = _ensure_section(first)
            tasks = sections[idx][1]
            tasks.append(entry)
            pos = len(tasks) - 1
            task_pos[name] = (idx, pos)
            task_depth[(idx, pos)] = 0
            task_parent[name] = None

    _assign_task_ids(sections)
    _resolve_colors(sections, task_parent)
    return sections


def _shift_positions(task_pos: dict, task_depth: dict, sec_idx: int, insert_at: int) -> None:
    """Shift recorded task positions to account for an insertion.

    When a subtask is inserted at ``insert_at`` in section ``sec_idx``, every
    previously-recorded task whose index in that section is ``>= insert_at``
    moves one slot to the right.  This helper rewrites both ``task_pos`` (name
    → position) and ``task_depth`` (position → depth) so they stay consistent
    with the mutated list.  Iterating over snapshots avoids mutating the dicts
    while reading them.

    Parameters
    ----------
    task_pos:
        Mapping of task name → ``(section_idx, list_index)``.
    task_depth:
        Mapping of ``(section_idx, list_index)`` → nesting depth.
    sec_idx:
        Section whose list is being inserted into.
    insert_at:
        Index at which a new task is about to be inserted.
    """
    for tname, (s_idx, pos) in list(task_pos.items()):
        if s_idx == sec_idx and pos >= insert_at:
            task_pos[tname] = (s_idx, pos + 1)
    shifted = {}
    for (s_idx, pos), depth in list(task_depth.items()):
        if s_idx == sec_idx and pos >= insert_at:
            shifted[(s_idx, pos + 1)] = depth
        else:
            shifted[(s_idx, pos)] = depth
    task_depth.clear()
    task_depth.update(shifted)


def _assign_task_ids(sections: list) -> None:
    """Assign a unique PlantUML identifier to every task, in place.

    The first task with a given display name keeps that name as its pid.
    Each later duplicate gets a ``<name>__<n>`` suffix (starting at 2).

    Each :class:`TaskItem` is replaced with a new :class:`TaskItem` that has
    the *pid* field filled in::

        TaskItem(name, start, end, link, tags, is_subtask, row_group, pid, color)

    .. note::
        Rendering two bars with the same display name requires PlantUML
        V1.2024.6 or newer; older versions silently merge same-named tasks.

    Parameters
    ----------
    sections:
        The sections list as assembled by :func:`_parse_rows` (mutated in
        place, each :class:`TaskItem` replaced with a pid-filled copy).
    """
    seen: dict = {}
    for _section, tasks in sections:
        for i, task in enumerate(tasks):
            name = task.name
            count = seen.get(name, 0)
            pid = name if count == 0 else f"{name}__{count + 1}"
            seen[name] = count + 1
            tasks[i] = task._replace(pid=pid)


def _resolve_colors(sections: list, task_parent: dict) -> None:
    """Resolve the effective colour of every task, in place, via inheritance.

    Inheritance rules (see the module docstring / the ``color`` column):

    * **Section colour** — a section's colour is the colour of the *first* row
      belonging to that section that carries a non-blank ``color`` cell, in
      row order.  (The section header itself has no dedicated row; its colour
      is established by whichever of its rows first names one.)
    * **Top-level tasks** — a top-level task with a blank ``color`` cell
      inherits its section's colour.  A non-blank cell overrides it.
    * **Subtasks (recursive)** — a subtask with a blank ``color`` cell inherits
      the *effective* colour of its parent task (which may itself have
      inherited from a grand-parent or the section).  This trickles down the
      whole parent chain to sub-sub-…tasks.  A non-blank cell on any task
      overrides inheritance from that task downwards.
    * **Default sentinel** — a ``color`` cell equal to :data:`COLOR_DEFAULT_SENTINEL`
      (case-insensitive, e.g. ``default``) explicitly resets the effective
      colour to ``None`` (the roadmap default fill), stopping inheritance at
      that task; its descendants then inherit ``None`` unless they set their
      own colour.

    A resolved effective colour of ``None`` means "use the roadmap default"
    (``bar.done_color``).  Non-``None`` values are the raw, still-unresolved
    colour expressions (``dd:...`` or ``#hex``) — the expression→hex mapping is
    performed later in the directive, where the palette / dark-mode context is
    available.

    Parameters
    ----------
    sections:
        The sections list as assembled by :func:`_parse_rows` (mutated in
        place; each :class:`TaskItem` is replaced with a colour-resolved copy).
    task_parent:
        Mapping of task name → parent task name (``None`` for top-level tasks),
        built during pass 2.  Used to walk the inheritance chain so a subtask
        inherits its *parent's already-resolved* effective colour regardless of
        nesting depth.
    """
    for _section, tasks in sections:
        # Section colour = first non-blank, non-sentinel colour cell in order.
        section_color = None
        for task in tasks:
            raw = (task.color or "").strip()
            if not raw:
                continue
            if raw.lower() == COLOR_DEFAULT_SENTINEL:
                # An explicit default reset does not itself "colour" the
                # section — it only resets that task; keep looking for a real
                # colour to establish the section colour.
                continue
            section_color = raw
            break

        # Resolve each task's effective colour.  Subtasks are always inserted
        # after their parent (and the parent's descendants), so a single
        # forward pass guarantees a parent is resolved before its children.
        # ``resolved`` maps a task name to its final effective colour so a
        # child can look its parent up regardless of nesting depth.
        resolved: dict = {}
        for i, task in enumerate(tasks):
            raw = (task.color or "").strip()
            parent = task_parent.get(task.name)
            if parent is not None and parent in resolved:
                inherited = resolved[parent]
            else:
                inherited = section_color

            if not raw:
                effective = inherited
            elif raw.lower() == COLOR_DEFAULT_SENTINEL:
                effective = None
            else:
                effective = raw

            tasks[i] = task._replace(color=effective)
            resolved[task.name] = effective
