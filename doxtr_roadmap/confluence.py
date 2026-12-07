"""Confluence builder integration for ``doxtr-roadmap``.

Handles PlantUML roadmap nodes during ``confluence`` and ``singleconfluence``
builds:

1. If a Confluence PlantUML plugin is detected or configured (e.g. via
   ``doxtr_confluence_plugins`` or ``doxtr_roadmap_confluence_format = "macro"``),
   emits a native ``<ac:structured-macro ac:name="plantuml">`` carrying the
   generated PlantUML source so Confluence renders it natively.
2. Otherwise renders crisp standalone SVG (when SVG export is active) or PNG
   via ``sphinxcontrib.plantuml.render_plantuml`` and emits a ``nodes.image``
   preserving figure captions and sizing attributes — avoiding the
   ``PlantUmlError`` raised by ``sphinxcontrib.plantuml`` when ``conf.py`` uses
   ``plantuml_output_format = 'svg_obj'`` for HTML.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from docutils import nodes
from sphinx.transforms.post_transforms import SphinxPostTransform
from sphinx.util import logging

logger = logging.getLogger(__name__)

VALID_CONFLUENCE_FORMATS = frozenset({"auto", "macro", "plantuml", "source", "svg", "png"})


def _fallback_plantuml_macro(
    puml_source: str,
    *,
    macro_name: str = "plantuml",
    output_format: str = "SVG",
    title: str | None = None,
) -> str:
    safe_name = xml_escape(macro_name or "plantuml", {'"': "&quot;"})
    params: list[str] = []
    if safe_name in {"plantuml", "plantuml-macro"} and output_format:
        params.append(
            f'<ac:parameter ac:name="format">{xml_escape(output_format)}</ac:parameter>'
        )
    if title:
        params.append(f'<ac:parameter ac:name="title">{xml_escape(title)}</ac:parameter>')
    body = str(puml_source).strip("\r\n").replace("]]>", "]]]]><![CDATA[>")
    return (
        f'<ac:structured-macro ac:name="{safe_name}" ac:schema-version="1">'
        f"{''.join(params)}"
        f"<ac:plain-text-body><![CDATA[{body}]]></ac:plain-text-body>"
        f"</ac:structured-macro>"
    )


def _detect_caps(app: Any) -> tuple[str | None, bool]:
    """Return ``(plantuml_macro_name, supports_svg)`` using theme-core or fallback."""
    try:
        from doxtr_theme_core.confluence import detect_confluence_capabilities

        caps = detect_confluence_capabilities(app)
        return caps.plantuml_macro, caps.supports_svg
    except ImportError:
        cfg = getattr(app, "config", None)
        plugins = getattr(cfg, "doxtr_confluence_plugins", None) or {}
        val = plugins.get("plantuml") if isinstance(plugins, dict) else None
        macro = "plantuml" if val is True else (str(val).strip() if isinstance(val, str) and val.strip() else None)

        raw_svg = getattr(cfg, "doxtr_confluence_svg", "auto")
        if isinstance(raw_svg, bool):
            supports_svg = raw_svg
        elif isinstance(raw_svg, str) and raw_svg.strip().lower() in {"true", "1", "yes", "svg"}:
            supports_svg = True
        elif isinstance(raw_svg, str) and raw_svg.strip().lower() in {"false", "0", "no", "png", "none"}:
            supports_svg = False
        else:
            editor = str(getattr(cfg, "confluence_editor", "") or "").lower()
            is_cloud = bool(getattr(cfg, "confluence_cloud", False))
            supports_svg = editor != "v2" and not is_cloud
        return macro, supports_svg


def _copy_image_attrs(src: nodes.Node, dst: nodes.image) -> None:
    for key in ("alt", "align", "width", "height", "scale"):
        if src.get(key):
            dst[key] = src[key]
    classes = src.get("classes")
    if classes:
        dst["classes"] = list(classes)


def _write_standalone_svg(outdir: Path, raw_svg: str) -> str:
    try:
        from doxtr_theme_core.confluence import write_confluence_svg_asset

        return str(
            write_confluence_svg_asset(
                outdir,
                "_roadmap_confluence",
                raw_svg,
                stem_prefix="roadmap",
            )
        )
    except ImportError:
        txt = raw_svg.strip()
        if not txt.lstrip().startswith("<?xml"):
            txt = '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n' + txt
        digest = hashlib.sha1(txt.encode("utf-8")).hexdigest()[:12]
        target_dir = outdir / "_roadmap_confluence"
        target_dir.mkdir(parents=True, exist_ok=True)
        fname = f"roadmap-{digest}.svg"
        (target_dir / fname).write_text(txt, encoding="utf-8")
        return f"_roadmap_confluence/{fname}"


def convert_roadmap_plantuml_node(node: nodes.Node, app: Any) -> bool:
    """Transform one ``plantuml`` node for Confluence output."""
    if node.get("_doxtr_confluence_handled"):
        return False

    cfg = getattr(app, "config", None)
    macro_cfg, caps_svg = _detect_caps(app)

    mode = str(
        node.get("doxtr_roadmap_confluence_format")
        or getattr(cfg, "doxtr_roadmap_confluence_format", "auto")
        or "auto"
    ).strip().lower()
    macro_override = getattr(cfg, "doxtr_roadmap_confluence_plantuml_macro", None)

    if mode in {"macro", "plantuml", "source"} or (mode == "auto" and macro_cfg is not None):
        macro_name = str(macro_override or macro_cfg or "plantuml")
        try:
            from doxtr_theme_core.confluence import build_plantuml_confluence_macro

            macro_xml = build_plantuml_confluence_macro(
                str(node.get("uml", "")),
                macro_name=macro_name,
                output_format="SVG" if caps_svg else "PNG",
                title=node.get("caption") or None,
            )
        except ImportError:
            macro_xml = _fallback_plantuml_macro(
                str(node.get("uml", "")),
                macro_name=macro_name,
                output_format="SVG" if caps_svg else "PNG",
                title=node.get("caption") or None,
            )
        raw_node = nodes.raw("", macro_xml, format="confluence_storage")
        raw_node["_doxtr_confluence_handled"] = True
        node.replace_self(raw_node)
        return True

    if mode == "svg":
        fmt = "svg"
    elif mode == "png":
        fmt = "png"
    else:
        fmt = "svg" if caps_svg else "png"

    builder = getattr(app, "builder", None)
    if builder is None:
        return False

    try:
        from sphinxcontrib.plantuml import PlantUmlError, render_plantuml
    except Exception:
        return False

    try:
        refname, outfname = render_plantuml(SimpleNamespace(builder=builder), node, fmt)
    except PlantUmlError as exc:
        logger.warning("[doxtr-roadmap] Confluence render failed (%s): %s", fmt, exc)
        return False

    out_path = Path(outfname)
    if fmt == "svg" and out_path.is_file():
        rel_uri = _write_standalone_svg(
            Path(str(getattr(builder, "outdir", out_path.parent))),
            out_path.read_text(encoding="utf-8", errors="ignore"),
        )
    else:
        rel_uri = str(refname).replace(os.sep, "/")

    img = nodes.image(uri=rel_uri)
    _copy_image_attrs(node, img)
    if not img.get("alt"):
        img["alt"] = node.get("caption") or "Roadmap diagram"
    img["_doxtr_confluence_handled"] = True
    node.replace_self(img)
    return True


class RoadmapConfluencePostTransform(SphinxPostTransform):
    """Convert ``plantuml`` nodes generated by ``.. roadmap::`` for Confluence."""

    # Run BEFORE PlantUMLConfluencePostTransform (420) so roadmap-specific
    # options (:confluence-format:, doxtr_roadmap_confluence_*) take precedence.
    default_priority = 400
    builders = ("confluence", "singleconfluence")

    def run(self, **kwargs: Any) -> None:
        try:
            from sphinxcontrib.plantuml import plantuml as plantuml_node
        except Exception:
            return

        app_obj = getattr(self.env, "_app", None) or self.app
        for pnode in list(self.document.findall(plantuml_node)):
            if pnode.get("_doxtr_confluence_handled"):
                continue
            convert_roadmap_plantuml_node(pnode, app_obj)


__all__ = [
    "RoadmapConfluencePostTransform",
    "VALID_CONFLUENCE_FORMATS",
    "convert_roadmap_plantuml_node",
]
