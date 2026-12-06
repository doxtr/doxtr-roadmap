"""Comprehensive tests for all doxtr-smart-table spreadsheet & tabular formats in doxtr-roadmap."""

from __future__ import annotations

import datetime
import io
from pathlib import Path
from unittest.mock import patch

import openpyxl
import pytest
from odf.opendocument import OpenDocumentSpreadsheet
from odf.table import CoveredTableCell, Table, TableCell, TableRow
from odf.text import P
from sphinx.testing.util import SphinxTestApp

from doxtr_roadmap import csv_parser
from doxtr_roadmap.file_options import parse_file_options


def _flat_tasks(items):
    return [(sec, t) for sec, tasks in items for t in tasks]


def _by_name(items):
    return {t.name: t for _sec, tasks in items for t in tasks}


def _make_ods(path: Path, sheets: list[tuple[str, list[list[object]]]], *, merges: dict | None = None) -> None:
    """Create a real .ods workbook using odfpy.

    *merges* maps ``(sheet_name, row_idx, col_idx)`` -> ``(rowspan, colspan)``.
    """
    merges = merges or {}
    doc = OpenDocumentSpreadsheet()
    covered_coords: set[tuple[str, int, int]] = set()
    for (sname, r0, c0), (rs, cs) in merges.items():
        for dr in range(rs):
            for dc in range(cs):
                if dr or dc:
                    covered_coords.add((sname, r0 + dr, c0 + dc))

    for sheet_name, rows in sheets:
        tbl = Table(name=sheet_name)
        for r_idx, row_vals in enumerate(rows):
            tr = TableRow()
            for c_idx, val in enumerate(row_vals):
                if (sheet_name, r_idx, c_idx) in covered_coords:
                    tr.addElement(CoveredTableCell())
                    continue
                span_kw = {}
                if (sheet_name, r_idx, c_idx) in merges:
                    rs, cs = merges[(sheet_name, r_idx, c_idx)]
                    if rs > 1:
                        span_kw["numberrowsspanned"] = rs
                    if cs > 1:
                        span_kw["numbercolumnsspanned"] = cs
                if isinstance(val, datetime.date):
                    iso = val.isoformat()
                    tc = TableCell(valuetype="date", datevalue=iso, **span_kw)
                    tc.addElement(P(text=iso))
                else:
                    sval = "" if val is None else str(val)
                    tc = TableCell(valuetype="string", **span_kw)
                    if sval:
                        tc.addElement(P(text=sval))
                tr.addElement(tc)
            tbl.addElement(tr)
        doc.spreadsheet.addElement(tbl)
    doc.save(str(path))


def _make_fods(path: Path, sheets: list[tuple[str, list[list[object]]]], *, merges: dict | None = None) -> None:
    """Create a real .fods Flat OpenDocument Spreadsheet."""
    merges = merges or {}
    covered_coords: set[tuple[str, int, int]] = set()
    for (sname, r0, c0), (rs, cs) in merges.items():
        for dr in range(rs):
            for dc in range(cs):
                if dr or dc:
                    covered_coords.add((sname, r0 + dr, c0 + dc))

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<office:document xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">',
        "  <office:body><office:spreadsheet>",
    ]
    for sheet_name, rows in sheets:
        parts.append(f'    <table:table table:name="{sheet_name}">')
        for r_idx, row_vals in enumerate(rows):
            parts.append("      <table:table-row>")
            for c_idx, val in enumerate(row_vals):
                if (sheet_name, r_idx, c_idx) in covered_coords:
                    parts.append("        <table:covered-table-cell/>")
                    continue
                span_attrs = ""
                if (sheet_name, r_idx, c_idx) in merges:
                    rs, cs = merges[(sheet_name, r_idx, c_idx)]
                    if rs > 1:
                        span_attrs += f' table:number-rows-spanned="{rs}"'
                    if cs > 1:
                        span_attrs += f' table:number-columns-spanned="{cs}"'
                if isinstance(val, datetime.date):
                    iso = val.isoformat()
                    parts.append(
                        f'        <table:table-cell office:value-type="date" '
                        f'office:date-value="{iso}"{span_attrs}><text:p>{iso}</text:p></table:table-cell>'
                    )
                else:
                    sval = "" if val is None else str(val)
                    parts.append(
                        f'        <table:table-cell office:value-type="string"{span_attrs}>'
                        f"<text:p>{sval}</text:p></table:table-cell>"
                    )
            parts.append("      </table:table-row>")
        parts.append("    </table:table>")
    parts.append("  </office:spreadsheet></office:body>")
    parts.append("</office:document>")
    path.write_text("\n".join(parts), encoding="utf-8")


# ---------------------------------------------------------------------------
# Unit tests: csv_parser across all smart-table formats
# ---------------------------------------------------------------------------

def test_load_tsv_file_and_custom_delim_encoding(tmp_path: Path):
    tsv_path = tmp_path / "roadmap.tsv"
    tsv_path.write_text(
        "Section\tName\tStart\tEnd\tTags\tColor\n"
        "Core\tBuild Parser\t2026-01-01\t2026-01-31\teng\t#112233\n",
        encoding="utf-8",
    )
    items = csv_parser.load_items_from_file(tsv_path)
    assert [s for s, _ in items] == ["Core"]
    task = _by_name(items)["Build Parser"]
    assert task.start == "2026-01-01"
    assert task.end == "2026-01-31"
    assert task.tags == "eng"
    assert task.color == "#112233"

    # Custom delimiter + Latin-1 encoding + BOM-less CSV
    semi_path = tmp_path / "euro.csv"
    semi_path.write_bytes(
        "section;name;start;end\nCore;Café Launch;2026-02-01;2026-02-28\n".encode("latin-1")
    )
    items_latin = csv_parser.load_items_from_file(
        semi_path,
        reader_options={"delimiter": ";", "encoding": "latin-1"},
    )
    assert _by_name(items_latin)["Café Launch"].start == "2026-02-01"


def test_load_xlsx_sheets_ranges_dates_formulas_and_merges(tmp_path: Path):
    xlsx_path = tmp_path / "roadmap.xlsx"
    wb = openpyxl.Workbook()
    ws0 = wb.active
    ws0.title = "Notes"
    ws0.append(["Ignored sheet"])

    ws1 = wb.create_sheet("Q1 Plan")
    # Banner row 1 to exercise cell_range B2:G7 and merged section/color cells
    ws1.append(["Quarterly Roadmap Banner"])
    ws1.append(["SkipCol", "Section", "Name", "Start", "End", "Tags", "Color"])
    ws1.append([
        "x", "Backend", "API Gateway",
        datetime.date(2026, 1, 5),
        datetime.datetime(2026, 2, 14, 15, 30),  # non-midnight timestamp -> date
        "api", "dd:primary",
    ])
    ws1.append([
        "x", None, "Auth Service",
        datetime.date(2026, 2, 15),
        datetime.date(2026, 3, 20),
        "sec", None,
    ])
    # Blank spacer row (must be skipped cleanly)
    ws1.append([None, None, None, None, None, None, None])
    ws1.append([
        "x", "Auth Service", "JWT Rotation",
        "=DATE(2026,2,20)",
        datetime.date(2026, 3, 10),
        "sec", None,
    ])
    # Vertically merge Backend + dd:primary across rows 3-4 (columns B and G)
    ws1.merge_cells("B3:B4")
    ws1.merge_cells("G3:G4")
    wb.save(xlsx_path)
    wb.close()

    # Load Q1 Plan with cell_range B2:G6 (unmerge repeat + formula mode False)
    items = csv_parser.load_items_from_file(
        xlsx_path,
        reader_options={
            "sheet": "Q1 Plan",
            "cell_range": "B2:G6",
            "evaluate_formulas": False,
            "unmerge_fill": "repeat",
        },
    )
    assert [s for s, _ in items] == ["Backend"]
    tasks = _by_name(items)
    assert tasks["API Gateway"].start == "2026-01-05"
    assert tasks["API Gateway"].end == "2026-02-14"
    assert tasks["Auth Service"].start == "2026-02-15"
    assert tasks["Auth Service"].color == "dd:primary"
    # Subtask referencing parent in merged section
    assert tasks["JWT Rotation"].is_subtask is True
    assert tasks["JWT Rotation"].start == "=DATE(2026,2,20)"

    # 0-based sheet index + unmerge_fill="empty" puts Auth Service in unnamed section
    items_empty = csv_parser.load_items_from_file(
        xlsx_path,
        reader_options={
            "sheet": "1",
            "cell_range": "B2:G4",
            "unmerge_fill": "empty",
        },
    )
    assert [s for s, _ in items_empty] == ["Backend", ""]


def test_load_xlsm_workbook(tmp_path: Path):
    xlsm_path = tmp_path / "macro_roadmap.xlsm"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Schedule"
    ws.append(["Section", "Name", "Start", "End"])
    ws.append(["Infra", "Upgrade Cluster", datetime.date(2026, 3, 1), datetime.date(2026, 3, 31)])
    wb.save(xlsm_path)
    wb.close()

    items = csv_parser.load_items_from_file(xlsm_path)
    t = _by_name(items)["Upgrade Cluster"]
    assert t.start == "2026-03-01"
    assert t.end == "2026-03-31"


def test_load_ods_workbook_with_merges_and_sheets(tmp_path: Path):
    ods_path = tmp_path / "roadmap.ods"
    _make_ods(
        ods_path,
        sheets=[
            ("Empty", [["Placeholder"]]),
            (
                "Delivery",
                [
                    ["Section", "Name", "Start", "End", "Tags"],
                    ["Mobile", "iOS App", datetime.date(2026, 4, 1), datetime.date(2026, 5, 15), "ios"],
                    ["", "Android App", datetime.date(2026, 4, 10), datetime.date(2026, 5, 30), "android"],
                ],
            ),
        ],
        merges={("Delivery", 1, 0): (2, 1)},
    )

    items = csv_parser.load_items_from_file(
        ods_path,
        reader_options={"sheet": "Delivery"},
    )
    assert [s for s, _ in items] == ["Mobile"]
    assert len(items[0][1]) == 2
    assert _by_name(items)["Android App"].start == "2026-04-10"


def test_load_fods_workbook_with_range_and_merges(tmp_path: Path):
    fods_path = tmp_path / "roadmap.fods"
    _make_fods(
        fods_path,
        sheets=[
            (
                "Plan",
                [
                    ["Section", "Name", "Start", "End", "Color"],
                    ["Platform", "Core Engine", datetime.date(2026, 6, 1), datetime.date(2026, 7, 15), "#224466"],
                    ["", "Docs Sync", datetime.date(2026, 7, 16), datetime.date(2026, 8, 1), ""],
                ],
            ),
        ],
        merges={("Plan", 1, 0): (2, 1)},
    )

    items = csv_parser.load_items_from_file(
        fods_path,
        reader_options={"cell_range": "A1:E3"},
    )
    assert [s for s, _ in items] == ["Platform"]
    tasks = _by_name(items)
    assert tasks["Docs Sync"].end == "2026-08-01"
    assert tasks["Docs Sync"].color == "#224466"


def test_load_rst_and_inline_formats(tmp_path: Path):
    # .rst grid table
    rst_grid = tmp_path / "grid.rst"
    rst_grid.write_text(
        "+----------+----------+------------+------------+\n"
        "| Section  | Name     | Start      | End        |\n"
        "+==========+==========+============+============+\n"
        "| Release  | Beta Cut | 2026-09-01 | 2026-09-15 |\n"
        "+----------+----------+------------+------------+\n",
        encoding="utf-8",
    )
    items_grid = csv_parser.load_items_from_file(rst_grid)
    assert _by_name(items_grid)["Beta Cut"].end == "2026-09-15"

    # .rsti simple table
    rsti_simple = tmp_path / "simple.rsti"
    rsti_simple.write_text(
        "=======  =========  ==========  ==========\n"
        "Section  Name       Start       End\n"
        "=======  =========  ==========  ==========\n"
        "Ops      Cutover    2026-10-01  2026-10-10\n"
        "=======  =========  ==========  ==========\n",
        encoding="utf-8",
    )
    items_simple = csv_parser.load_items_from_file(rsti_simple)
    assert _by_name(items_simple)["Cutover"].start == "2026-10-01"

    # Inline bare list table (auto-detected)
    inline_list = (
        "* - Section\n"
        "  - Name\n"
        "  - Start\n"
        "  - End\n"
        "* - QA\n"
        "  - Smoke Suite\n"
        "  - 2026-11-01\n"
        "  - 2026-11-10\n"
    )
    items_list = csv_parser.load_items_from_string(inline_list)
    assert _by_name(items_list)["Smoke Suite"].end == "2026-11-10"

    # Inline TSV (preserving leading tab edge case check + tab delim)
    inline_tsv = (
        "Section\tName\tStart\tEnd\n"
        "QA\tPerf Test\t2026-11-11\t2026-11-20\n"
    )
    items_tsv = csv_parser.load_items_from_string(inline_tsv, format="tsv")
    assert _by_name(items_tsv)["Perf Test"].start == "2026-11-11"


def test_load_header_override_for_xlsx_and_csv(tmp_path: Path):
    xlsx_path = tmp_path / "noheader.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Alpha", "Headerless Excel", datetime.date(2026, 1, 1), datetime.date(2026, 1, 15)])
    wb.save(xlsx_path)
    wb.close()

    items = csv_parser.load_items_from_file(
        xlsx_path,
        reader_options={"header": "section,name,start,end"},
    )
    assert _by_name(items)["Headerless Excel"].start == "2026-01-01"

    # Explicit header-rows=1 skips existing header row while renaming columns
    xlsx_renamed = tmp_path / "renamed.xlsx"
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.append(["colA", "colB", "colC", "colD"])
    ws2.append(["Alpha", "Renamed Row", datetime.date(2026, 2, 1), datetime.date(2026, 2, 15)])
    wb2.save(xlsx_renamed)
    wb2.close()
    items_renamed = csv_parser.load_items_from_file(
        xlsx_renamed,
        reader_options={"header": "section,name,start,end", "header_rows": 1},
    )
    assert list(_by_name(items_renamed)) == ["Renamed Row"]


def test_load_items_from_url_csv_and_tsv():
    class _FakeResp:
        def __init__(self, payload: bytes):
            self._payload = payload

        def read(self):
            return self._payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    tsv_bytes = b"section\tname\tstart\tend\nCloud\tEdge Node\t2026-05-01\t2026-05-20\n"
    with patch("urllib.request.urlopen", return_value=_FakeResp(tsv_bytes)):
        items = csv_parser.load_items_from_url("https://example.com/data.tsv")
    assert _by_name(items)["Edge Node"].end == "2026-05-20"


def test_mixed_format_multifile_and_subtasks(tmp_path: Path):
    p_xlsx = tmp_path / "01.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Section", "Name", "Start", "End"])
    ws.append(["Shared", "Parent Feature", datetime.date(2026, 1, 1), datetime.date(2026, 6, 30)])
    wb.save(p_xlsx)
    wb.close()

    p_ods = tmp_path / "02.ods"
    _make_ods(
        p_ods,
        [("S", [["Section", "Name", "Start", "End"], ["Parent Feature", "ODS Child", datetime.date(2026, 2, 1), datetime.date(2026, 3, 1)]])],
    )

    p_fods = tmp_path / "03.fods"
    _make_fods(
        p_fods,
        [("S", [["Section", "Name", "Start", "End"], ["Shared", "FODS Task", datetime.date(2026, 4, 1), datetime.date(2026, 5, 1)]])],
    )

    p_tsv = tmp_path / "04.tsv"
    p_tsv.write_text("section\tname\tstart\tend\nShared\tTSV Task\t2026-05-02\t2026-05-30\n", encoding="utf-8")

    p_csv = tmp_path / "05.csv"
    p_csv.write_text("section,name,start,end\nShared,CSV Task,2026-06-01,2026-06-30\n", encoding="utf-8")

    items = csv_parser.load_items_from_files([p_xlsx, p_ods, p_fods, p_tsv, p_csv])
    assert [s for s, _ in items] == ["Shared"]
    names = [t.name for t in items[0][1]]
    assert names == ["Parent Feature", "ODS Child", "FODS Task", "TSV Task", "CSV Task"]
    assert _by_name(items)["ODS Child"].is_subtask is True


def test_corrupt_spreadsheet_raises_value_error(tmp_path: Path):
    bad_xlsx = tmp_path / "bad.xlsx"
    bad_xlsx.write_text("not a zip archive", encoding="utf-8")
    with pytest.raises(ValueError):
        csv_parser.load_items_from_file(bad_xlsx)

    bad_ods = tmp_path / "bad.ods"
    bad_ods.write_text("corrupt ods", encoding="utf-8")
    with pytest.raises(ValueError):
        csv_parser.load_items_from_file(bad_ods)

    bad_fods = tmp_path / "bad.fods"
    bad_fods.write_text("<unclosed>", encoding="utf-8")
    with pytest.raises(ValueError):
        csv_parser.load_items_from_file(bad_fods)


# ---------------------------------------------------------------------------
# End-to-end Sphinx directive tests
# ---------------------------------------------------------------------------

def _run_sphinx_capture(srcdir: Path, outdir: Path, rst_body: str, monkeypatch, *, extra_conf: str = ""):
    (srcdir / "conf.py").write_text(
        f"""
extensions = ["sphinxcontrib.plantuml", "doxtr_roadmap"]
doxtr_roadmap_autoload_theme_core = False
doxtr_roadmap_require_plantuml_version = "off"
{extra_conf}
""",
        encoding="utf-8",
    )
    (srcdir / "index.rst").write_text(
        f"""
Roadmap Formats
===============

{rst_body}
""",
        encoding="utf-8",
    )
    calls = []

    def _fake_render(*args, **kwargs):
        calls.append(kwargs)
        return "@startgantt\n[Dummy] starts 2026-01-01 and ends 2026-01-10\n@endgantt\n"

    monkeypatch.setattr("doxtr_roadmap.generator.generate_puml", _fake_render)
    warnings_io = io.StringIO()
    app = SphinxTestApp(buildername="html", srcdir=srcdir, builddir=outdir, warning=warnings_io)
    try:
        app.build()
        status = app.statuscode
    finally:
        app.cleanup()
    return status, calls, warnings_io.getvalue()


def test_directive_multi_sheet_same_xlsx_with_periods_and_ignore(tmp_path: Path, monkeypatch):
    src = tmp_path / "src"
    out = tmp_path / "out"
    src.mkdir()

    wb_path = src / "program.xlsx"
    wb = openpyxl.Workbook()
    ws_per = wb.active
    ws_per.title = "Periods"
    ws_per.append(["Section", "Name", "Start", "End"])
    ws_per.append(["PI", "PI27-01", datetime.date(2027, 1, 1), datetime.date(2027, 3, 31)])

    ws_core = wb.create_sheet("Core Team")
    ws_core.append(["Section", "Name", "Start", "End", "Tags"])
    ws_core.append(["Core", "Platform v2", "@PI27-01", "@PI27-01", "secret"])
    wb.save(wb_path)
    wb.close()

    rst = """
.. roadmap::
   :file: program.xlsx[sheet=Periods;norender] program.xlsx[sheet=Core Team;ignore=tags]
   :period: PI27-01
"""
    status, calls, warnings = _run_sphinx_capture(src, out, rst, monkeypatch)
    assert status == 0, warnings
    assert len(calls) == 1
    kw = calls[0]
    assert kw["project_start"] == datetime.date(2027, 1, 1)
    assert kw["project_end"] == datetime.date(2027, 3, 31)
    assert len(kw["items"]) == 1
    task = kw["items"][0][1][0]
    assert task.name == "Platform v2"
    assert task.start == "2027-01-01"
    assert task.end == "2027-03-31"
    assert task.tags == ""


def test_directive_all_formats_and_inline_rst_end_to_end(tmp_path: Path, monkeypatch):
    src = tmp_path / "src"
    out = tmp_path / "out"
    src.mkdir()

    # ODS (two sheets + vertical merge), FODS, XLSM, XLSX (banner header-rows=2), TSV, absolute CSV
    _make_ods(
        src / "a.ods",
        [
            ("SkipSheet", [["Ignore"]]),
            ("Tasks", [["Section", "Name", "Start", "End"], ["S1", "FromODS", datetime.date(2026, 1, 1), datetime.date(2026, 1, 31)]]),
        ],
    )
    _make_fods(
        src / "b.fods",
        [("Tasks", [["Section", "Name", "Start", "End"], ["S1", "FromFODS", datetime.date(2026, 2, 1), datetime.date(2026, 2, 28)]])],
    )
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Section", "Name", "Start", "End"])
    ws.append(["S1", "FromXLSM", datetime.date(2026, 3, 1), datetime.date(2026, 3, 31)])
    wb.save(src / "c.xlsm")
    wb.close()

    wb_banner = openpyxl.Workbook()
    ws_b = wb_banner.active
    ws_b.append(["Title Banner"])
    ws_b.append(["Section", "Name", "Start", "End"])
    ws_b.append(["S2", "BannerTask", datetime.date(2026, 8, 1), datetime.date(2026, 8, 15)])
    wb_banner.save(src / "banner.xlsx")
    wb_banner.close()

    (src / "d.tsv").write_text("section\tname\tstart\tend\nS1\tFromTSV\t2026-04-01\t2026-04-30\n", encoding="utf-8")
    abs_csv = tmp_path / "abs.csv"
    abs_csv.write_text("section,name,start,end\nS1,FromAbsCSV,2026-05-01,2026-05-31\n", encoding="utf-8")

    rst = f"""
.. roadmap::
   :file: a.ods[sheet=Tasks], b.fods, c.xlsm, d.tsv, {abs_csv}

.. roadmap::
   :file: banner.xlsx
   :header-rows: 2

.. roadmap::
   :format: grid

   +---------+------------+------------+------------+
   | Section | Name       | Start      | End        |
   +=========+============+============+============+
   | UI      | Theme Grid | 2026-06-01 | 2026-06-30 |
   +---------+------------+------------+------------+

.. roadmap::
   :format: simple

   =======  ============  ==========  ==========
   Section  Name          Start       End
   =======  ============  ==========  ==========
   UI       Simple Bar    2026-06-10  2026-06-25
   =======  ============  ==========  ==========

.. roadmap::
   :format: list

   * - Section
     - Name
     - Start
     - End
   * - UI
     - List Bar
     - 2026-06-15
     - 2026-06-30

.. roadmap::
   :delim: ;

   section;name;start;end
   UI;Inline Semi;2026-07-01;2026-07-31
"""
    status, calls, warnings = _run_sphinx_capture(src, out, rst, monkeypatch)
    assert status == 0, warnings
    assert len(calls) == 6
    names_multi = [t.name for _s, ts in calls[0]["items"] for t in ts]
    assert names_multi == ["FromODS", "FromFODS", "FromXLSM", "FromTSV", "FromAbsCSV"]
    assert calls[1]["items"][0][1][0].name == "BannerTask"
    assert calls[2]["items"][0][1][0].name == "Theme Grid"
    assert calls[3]["items"][0][1][0].name == "Simple Bar"
    assert calls[4]["items"][0][1][0].name == "List Bar"
    assert calls[5]["items"][0][1][0].name == "Inline Semi"


def test_directive_url_option_and_error_reporting(tmp_path: Path, monkeypatch):
    src = tmp_path / "src"
    out = tmp_path / "out"
    src.mkdir()

    class _FakeResp:
        def __init__(self, payload: bytes):
            self._payload = payload

        def read(self):
            return self._payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    (src / "bad.xlsx").write_text("corrupt", encoding="utf-8")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "OnlySheet"
    ws.append(["Section", "Name", "Start", "End"])
    wb.save(src / "good.xlsx")
    wb.close()
    (src / "ok.csv").write_text("section,name,start,end\nA,T,2026-01-01,2026-01-10\n", encoding="utf-8")

    rst_ok_url = """
.. roadmap::
   :url: https://example.com/roadmap.csv
"""
    with patch(
        "urllib.request.urlopen",
        return_value=_FakeResp(b"section,name,start,end\nNet,RemoteTask,2026-01-01,2026-01-15\n"),
    ):
        status, calls, warnings = _run_sphinx_capture(src, out, rst_ok_url, monkeypatch)
    assert status == 0, warnings
    assert calls[0]["items"][0][1][0].name == "RemoteTask"

    # Bad spreadsheet, missing sheet, bad cell-range, & conflicting :file: + :url:
    # must all emit clean Sphinx error diagnostics without crashing the build.
    out2 = tmp_path / "out2"
    rst_errs = """
.. roadmap::
   :file: bad.xlsx

.. roadmap::
   :file: good.xlsx
   :sheet: MissingTab

.. roadmap::
   :file: good.xlsx
   :cell-range: NOT_A_RANGE

.. roadmap::
   :file: ok.csv
   :url: https://example.com/roadmap.csv
"""
    _status2, calls2, warnings2 = _run_sphinx_capture(src, out2, rst_errs, monkeypatch)
    assert calls2 == []
    assert "doxtr-roadmap error:" in warnings2
    assert "MissingTab" in warnings2
    assert "Cannot specify both :file: and :url:" in warnings2


def test_directive_period_calendar_options_with_xlsx(tmp_path: Path, monkeypatch):
    src = tmp_path / "src"
    out = tmp_path / "out"
    src.mkdir()

    today = datetime.date.today()
    cal_xlsx = src / "cal.xlsx"
    wb = openpyxl.Workbook()
    ws0 = wb.active
    ws0.title = "Blank"
    ws1 = wb.create_sheet("Sprints")
    ws1.append(["Section", "Name", "Start", "End"])
    ws1.append(["WrongSec", "SP-NOW", today - datetime.timedelta(days=3), today + datetime.timedelta(days=10)])
    wb.save(cal_xlsx)
    wb.close()

    # ignore=section in period_calendars_options must suppress section filtering block if section option isn't set,
    # and sheet= via period_calendars_options must select the Sprints tab.
    extra_conf = """
doxtr_roadmap_period_calendars = {
    "current-sp": "cal.xlsx",
}
doxtr_roadmap_period_calendars_options = {
    "current-sp": "sheet=Sprints;ignore=section",
}
"""
    rst = """
.. roadmap::
   :period: current-sp

   section,name,start,end
   Dev,Work,@SP-NOW,@SP-NOW
"""
    status, calls, warnings = _run_sphinx_capture(src, out, rst, monkeypatch, extra_conf=extra_conf)
    assert status == 0, warnings
    assert calls[0]["project_start"] == today - datetime.timedelta(days=3)
    assert calls[0]["project_end"] == today + datetime.timedelta(days=10)
