"""Integration tests for ``doxtr_roadmap`` consuming ``doxtr_data_core``."""

from __future__ import annotations

import datetime
from pathlib import Path
from types import SimpleNamespace

import openpyxl
from sphinx.testing.util import SphinxTestApp

from doxtr_roadmap.theme_adapter import get_effective_style


def test_shared_period_config_and_roadmap_override():
    cfg = SimpleNamespace(
        extensions=["doxtr_data_core", "doxtr_roadmap"],
        doxtr_period_calendars={
            "current-pi": {"file": "shared_pi.csv"},
            "fiscal-year": {"file": "fy.xlsx", "sheet": "FY"},
        },
        doxtr_roadmap_period_calendars={
            "current-pi": {"file": "override_pi.xlsx", "sheet": "PI"},
        },
        doxtr_business_days=["mon", "tue", "wed", "thu"],
    )
    eff = get_effective_style(cfg)
    assert eff["period_calendars"]["current-pi"] == {"file": "override_pi.xlsx", "sheet": "PI"}
    assert eff["period_calendars"]["fiscal-year"] == {"file": "fy.xlsx", "sheet": "FY"}
    assert eff["business_days"] == ["mon", "tue", "wed", "thu"]


def test_roadmap_with_xlsx_period_calendar(tmp_path: Path, monkeypatch):
    srcdir = tmp_path / "src"
    outdir = tmp_path / "out"
    doctreedir = tmp_path / "doctrees"
    srcdir.mkdir()

    # Build an .xlsx multi-sheet calendar covering today
    today = datetime.date.today()
    cal_xlsx = srcdir / "calendars.xlsx"
    wb = openpyxl.Workbook()
    ws0 = wb.active
    ws0.title = "Notes"
    ws0.append(["Note"])
    ws1 = wb.create_sheet("PI Rhythm")
    ws1.append(["Name", "Start", "End", "Section"])
    ws1.append(["PI-NOW", today - datetime.timedelta(days=5), today + datetime.timedelta(days=20), "PI"])
    ws1.append(["PI-NEXT", today + datetime.timedelta(days=21), today + datetime.timedelta(days=50), "PI"])
    wb.save(cal_xlsx)
    wb.close()

    (srcdir / "conf.py").write_text(
        """
extensions = ["sphinxcontrib.plantuml", "doxtr_roadmap"]
doxtr_roadmap_autoload_theme_core = False
doxtr_roadmap_require_plantuml_version = "off"
doxtr_period_calendars = {
    "current-pi": {"file": "calendars.xlsx", "sheet": "PI Rhythm", "section": "PI"},
}
""",
        encoding="utf-8",
    )
    (srcdir / "index.rst").write_text(
        """
Test Roadmap
============

.. roadmap::
   :period: current-pi

   section,name,start,end
   Core,Alpha,@PI-NOW,@PI-NOW
   Core,Beta,@PI-NEXT,@PI-NEXT
""",
        encoding="utf-8",
    )

    captured = {}

    def _fake_render(*args, **kwargs):
        captured["kwargs"] = kwargs
        return "@startgantt\n[Alpha] starts 2026-01-01 and ends 2026-01-10\n@endgantt\n"

    monkeypatch.setattr("doxtr_roadmap.generator.generate_puml", _fake_render)

    app = SphinxTestApp(
        buildername="html",
        srcdir=srcdir,
        builddir=outdir,
    )
    try:
        app.build()
    finally:
        app.cleanup()

    assert app.statuscode == 0
    assert "kwargs" in captured
    kw = captured["kwargs"]
    assert kw["project_start"] == today - datetime.timedelta(days=5)
    assert kw["project_end"] == today + datetime.timedelta(days=20)
    tasks = kw["items"][0][1]
    assert tasks[0].start == (today - datetime.timedelta(days=5)).isoformat()
    assert tasks[1].start == (today + datetime.timedelta(days=21)).isoformat()
