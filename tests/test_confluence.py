"""Tests for doxtr-roadmap Confluence macro, SVG, and PNG rendering."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from docutils import nodes
from docutils.utils import new_document
from docutils.frontend import get_default_settings
import pytest

from doxtr_roadmap.confluence import (
    RoadmapConfluencePostTransform,
    convert_roadmap_plantuml_node,
)


def _make_doc():
    return new_document("<test>", get_default_settings())


def test_convert_roadmap_plantuml_macro_and_svg_unit(tmp_path: Path, monkeypatch) -> None:
    import sphinxcontrib.plantuml as puml_mod

    # 1. Explicit plugin macro mode emits <ac:structured-macro ac:name="plantuml">
    doc = _make_doc()
    pnode = puml_mod.plantuml("", uml="@startgantt\n[Design] lasts 5 days\n@endgantt\n")
    pnode["caption"] = "Roadmap"
    doc += pnode

    app_macro = SimpleNamespace(
        config=SimpleNamespace(
            doxtr_confluence_plugins={"plantuml": "plantumlcloud"},
            doxtr_confluence_detect_plugins=False,
            doxtr_confluence_svg=True,
            doxtr_roadmap_confluence_format="auto",
            doxtr_roadmap_confluence_plantuml_macro=None,
            plantuml_output_format="svg_obj",
            confluence_cloud=True,
            confluence_editor="v2",
        ),
        builder=SimpleNamespace(
            outdir=str(tmp_path),
            supported_image_types=["image/png", "image/svg+xml"],
            publisher=SimpleNamespace(rest=None),
        ),
    )

    assert convert_roadmap_plantuml_node(pnode, app_macro) is True
    raw_nodes = list(doc.findall(nodes.raw))
    assert len(raw_nodes) == 1
    assert raw_nodes[0]["format"] == "confluence_storage"
    assert 'ac:name="plantumlcloud"' in raw_nodes[0].astext()
    assert "[Design] lasts 5 days" in raw_nodes[0].astext()

    # 2. SVG mode normalizes SVG & replaces plantuml node with nodes.image
    doc2 = _make_doc()
    pnode2 = puml_mod.plantuml("", uml="@startgantt\n[Build] lasts 3 days\n@endgantt\n")
    pnode2["width"] = "90%"
    doc2 += pnode2

    svg_out = tmp_path / "plantuml-raw.svg"
    svg_out.write_text('<svg viewBox="0 0 800 200"><rect width="10" height="10"/></svg>', encoding="utf-8")
    monkeypatch.setattr(puml_mod, "render_plantuml", lambda proxy, node, fmt: (f"plantuml-raw.{fmt}", str(svg_out)))

    app_svg = SimpleNamespace(
        config=SimpleNamespace(
            doxtr_confluence_plugins={},
            doxtr_confluence_detect_plugins=False,
            doxtr_confluence_svg=True,
            doxtr_roadmap_confluence_format="auto",
            doxtr_roadmap_confluence_plantuml_macro=None,
            plantuml_output_format="svg_obj",
            confluence_cloud=False,
            confluence_editor="v1",
        ),
        builder=SimpleNamespace(
            outdir=str(tmp_path),
            supported_image_types=["image/png", "image/svg+xml"],
            publisher=SimpleNamespace(rest=None),
        ),
    )
    assert convert_roadmap_plantuml_node(pnode2, app_svg) is True
    imgs = list(doc2.findall(nodes.image))
    assert len(imgs) == 1
    assert imgs[0]["width"] == "90%"
    assert imgs[0]["uri"].startswith("_roadmap_confluence/")
    assert (tmp_path / imgs[0]["uri"]).read_text(encoding="utf-8").startswith("<?xml")

    # 3. Direct post-transform execution in PNG mode without figure/confluencebuilder
    doc3 = _make_doc()
    pnode3 = puml_mod.plantuml("", uml="@startgantt\n[Test] lasts 2 days\n@endgantt\n")
    doc3 += pnode3
    png_out = tmp_path / "plantuml-raw.png"
    png_out.write_bytes(b"\x89PNG\r\n\x1a\n")
    monkeypatch.setattr(puml_mod, "render_plantuml", lambda proxy, node, fmt: (f"plantuml-raw.{fmt}", str(png_out)))
    app_png = SimpleNamespace(
        config=SimpleNamespace(
            doxtr_confluence_plugins={},
            doxtr_confluence_detect_plugins=False,
            doxtr_confluence_svg=False,
            doxtr_roadmap_confluence_format="png",
            doxtr_roadmap_confluence_plantuml_macro=None,
            plantuml_output_format="png",
            confluence_cloud=False,
            confluence_editor="v1",
        ),
        builder=SimpleNamespace(outdir=str(tmp_path), supported_image_types=["image/png"], publisher=SimpleNamespace(rest=None)),
    )
    doc3.settings.env = SimpleNamespace(_app=app_png)
    transform = RoadmapConfluencePostTransform(doc3)
    transform.run()
    assert list(doc3.findall(nodes.image))[0]["uri"] == "plantuml-raw.png"


def test_roadmap_confluence_builder_integration(tmp_path: Path, monkeypatch) -> None:
    pytest.importorskip("sphinxcontrib.confluencebuilder")
    from sphinx.application import Sphinx
    import sphinxcontrib.plantuml as puml_mod

    src = tmp_path / "src"
    out = tmp_path / "out"
    src.mkdir()
    (src / "roadmap.csv").write_text(
        "Section,Name,Start,End,Status\n"
        "Alpha,Ship Release,2026-01-01,2026-01-10,active\n",
        encoding="utf-8",
    )
    (src / "conf.py").write_text(
        "\n".join(
            [
                "project = 'RoadmapConf'",
                "extensions = ['sphinxcontrib.confluencebuilder', 'sphinxcontrib.plantuml', 'doxtr_roadmap']",
                "confluence_page_generation_notice = False",
                "confluence_adv_restricted = ['ext-sphinxcontrib.mermaid']",
                "doxtr_roadmap_require_plantuml_version = 'ignore'",
                "doxtr_roadmap_confluence_format = 'macro'",
                "doxtr_roadmap_confluence_plantuml_macro = 'plantuml'",
                "plantuml_output_format = 'svg_obj'",
            ]
        ),
        encoding="utf-8",
    )
    (src / "index.rst").write_text(
        "Roadmap\n=======\n\n.. roadmap::\n   :file: roadmap.csv\n   :start: 2026-01-01\n",
        encoding="utf-8",
    )

    Sphinx(str(src), str(src), str(out), str(tmp_path / "dt"), buildername="confluence").build()
    conf_xml = (out / "index.conf").read_text(encoding="utf-8")
    assert 'ac:name="plantuml"' in conf_xml
    assert "Ship Release" in conf_xml

    # Also verify SVG mode end-to-end when plugin is absent (even with plantuml_output_format='svg_obj')
    out_svg = tmp_path / "out_svg"
    (src / "conf.py").write_text(
        "\n".join(
            [
                "project = 'RoadmapConfSvg'",
                "extensions = ['sphinxcontrib.confluencebuilder', 'sphinxcontrib.plantuml', 'doxtr_roadmap']",
                "confluence_page_generation_notice = False",
                "confluence_adv_restricted = ['ext-sphinxcontrib.mermaid']",
                "doxtr_roadmap_require_plantuml_version = 'ignore'",
                "doxtr_roadmap_confluence_format = 'svg'",
                "plantuml_output_format = 'svg_obj'",
            ]
        ),
        encoding="utf-8",
    )
    def _fake_render(proxy, node, fmt):
        p = out_svg / f"p.{fmt}"
        out_svg.mkdir(parents=True, exist_ok=True)
        p.write_text('<svg viewBox="0 0 600 180"><rect width="10" height="10"/></svg>', encoding="utf-8")
        return f"p.{fmt}", str(p)

    monkeypatch.setattr(puml_mod, "render_plantuml", _fake_render)
    Sphinx(str(src), str(src), str(out_svg), str(tmp_path / "dt2"), buildername="confluence").build()
    assert ".svg" in (out_svg / "index.conf").read_text(encoding="utf-8")
