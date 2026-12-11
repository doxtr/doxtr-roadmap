"""Tests for dark-mode integration with doxtr-pdf-layout-core.

doxtr-roadmap generates its PlantUML source *inline*, so theme-core's ``_dark``
file-swap cannot help it. Instead, the theme adapter reads theme-core's public
dark-mode context and emits dark-appropriate colours directly into the
generated PlantUML. These tests cover:

* ``generator._build_style_block`` emitting a diagram ``BackGroundColor``,
* ``theme_adapter._read_theme_core`` switching to the dark palette + dark knobs
  when the core reports dark mode is active,
* ``theme_adapter.get_effective_style`` threading ``diagram_background_color``,
* the light-mode / passthrough paths remaining unchanged.

The core's dark-mode context is faked so these tests do not require a real
Sphinx build or the core to be installed at a particular version. The one test
that exercises the real helper is skipped when the core is too old.
"""

import copy
import datetime
from unittest.mock import MagicMock

import pytest
import doxtr_pdf_layout_core as _dptc

from doxtr_roadmap import generator
from doxtr_roadmap.config_defaults import DEFAULT_CONFIG
from doxtr_roadmap import theme_adapter


def _cfg(**overrides):
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["default_start"] = "2026-01-01"
    for k, v in overrides.items():
        cfg[k] = v
    return cfg


def _items_one_task():
    return [("Sec", [("Task A", "2026-02-01", "2026-04-30", "", "", False, None, "Task A")])]


# ---------------------------------------------------------------------------
# generator: diagram_background_color
# ---------------------------------------------------------------------------


def test_diagram_background_color_emitted():
    out = generator.generate_puml(
        _items_one_task(), _cfg(diagram_background_color="#242424"),
        project_start=datetime.date(2026, 1, 1),
    )
    # Emitted as the first line inside the ganttDiagram { ... } block.
    assert "BackGroundColor #242424" in out
    idx_open = out.index("ganttDiagram {")
    idx_bg = out.index("BackGroundColor #242424")
    assert idx_bg > idx_open


def test_diagram_background_color_absent_by_default():
    """No diagram_background_color key → no diagram-level BackGroundColor line.

    (undone/closed backgrounds are separate and only appear when their own
    keys are set, which the default config does set for undone.)
    """
    cfg = _cfg()
    cfg["diagram_background_color"] = None
    cfg["bar"] = {"done_color": "#FF8C00", "undone_color": None, "frame_color": None}
    cfg["closed"] = {"background_color": None}
    out = generator.generate_puml(_items_one_task(), cfg)
    assert "BackGroundColor" not in out


def test_default_config_has_diagram_background_color_key():
    assert "diagram_background_color" in DEFAULT_CONFIG
    assert DEFAULT_CONFIG["diagram_background_color"] is None


# ---------------------------------------------------------------------------
# theme_adapter: dark-mode context switching
# ---------------------------------------------------------------------------


def _fake_config_with_dark_ctx(active, palette=None, page=None, text=None,
                               globals_light=None):
    """Build a MagicMock config plus a fake get_dark_mode_context result.

    Returns (config, patch_target) where patch_target is the fake context dict
    that a monkeypatched get_dark_mode_context should return.
    """
    config = MagicMock()
    config.doxtr_semantic_palette = {"primary": "#183060", "secondary": "#78D8F0"}
    config.doxtr_globals = {"light": globals_light or {}}
    ctx = {
        "active": active,
        "strategy": "invert" if active else "passthrough",
        "palette": palette,
        "page_color": page,
        "text_color": text,
        "invert_color": lambda c: "#DBDBDB" if c == "#000000" else c,
    }
    return config, ctx


def test_read_theme_core_dark_uses_dark_palette(monkeypatch):
    dark_palette = {
        "primary": "#E8E8E8",
        "secondary": "#B388FF",
        "page": "#242424",
    }
    config, ctx = _fake_config_with_dark_ctx(
        active=True, palette=dark_palette, page="#242424", text="#DBDBDB",
    )
    monkeypatch.setattr(
        "doxtr_pdf_layout_core.get_dark_mode_context", lambda c: ctx, raising=False
    )
    partial = theme_adapter._read_theme_core(config)

    # Bar done colour comes from the DARK primary, not the light palette.
    assert partial["bar"]["done_color"] == "#E8E8E8"
    # Today colour from dark secondary.
    assert partial["today"]["color"] == "#B388FF"
    # Transparent background by default; solid dark page color when disabled.
    assert partial["diagram_background_color"] == "transparent"
    config.doxtr_image_transparent = False
    assert theme_adapter._read_theme_core(config)["diagram_background_color"] == "#242424"
    # Readable label colour applied to task / separator / timeline fonts.
    assert partial["fonts"]["task"]["color"] == "#DBDBDB"
    assert partial["fonts"]["separator"]["color"] == "#DBDBDB"
    assert partial["fonts"]["month"]["color"] == "#DBDBDB"
    assert partial["fonts"]["year"]["color"] == "#DBDBDB"


def test_read_theme_core_light_unchanged(monkeypatch):
    """When the context reports inactive, the light palette is used and no
    dark-only knobs are emitted (backward-compatible behaviour)."""
    config, ctx = _fake_config_with_dark_ctx(active=False)
    monkeypatch.setattr(
        "doxtr_pdf_layout_core.get_dark_mode_context", lambda c: ctx, raising=False
    )
    partial = theme_adapter._read_theme_core(config)

    assert partial["bar"]["done_color"] == "#183060"   # light primary
    assert partial["today"]["color"] == "#78D8F0"      # light secondary
    assert partial["diagram_background_color"] == "transparent"
    assert "color" not in partial["fonts"]["task"]
    assert "month" not in partial["fonts"]
    assert "year" not in partial["fonts"]


def test_read_theme_core_helper_missing_falls_back(monkeypatch):
    """If the core does not expose get_dark_mode_context (older version), the
    adapter falls back to the light palette without raising."""
    import doxtr_pdf_layout_core as core
    # Simulate an older core lacking the helper.
    monkeypatch.delattr(core, "get_dark_mode_context", raising=False)
    config = MagicMock()
    config.doxtr_semantic_palette = {"primary": "#183060", "secondary": "#78D8F0"}
    config.doxtr_globals = {"light": {}}
    partial = theme_adapter._read_theme_core(config)
    assert partial["bar"]["done_color"] == "#183060"
    assert partial["diagram_background_color"] == "transparent"
    config.doxtr_image_transparent = False
    assert "diagram_background_color" not in theme_adapter._read_theme_core(config)


def test_read_theme_core_dark_font_size_still_parsed(monkeypatch):
    """The main_font_size parsing path still works in dark mode."""
    config, ctx = _fake_config_with_dark_ctx(
        active=True,
        palette={"primary": "#E8E8E8", "page": "#242424"},
        page="#242424", text="#DBDBDB",
        globals_light={"main_font_size": "14pt", "main_font": "Spectral"},
    )
    monkeypatch.setattr(
        "doxtr_pdf_layout_core.get_dark_mode_context", lambda c: ctx, raising=False
    )
    partial = theme_adapter._read_theme_core(config)
    assert partial["fonts"]["task"]["size"] == 14
    assert partial["fonts"]["task"]["name"] == "Spectral"


# ---------------------------------------------------------------------------
# get_effective_style: diagram_background_color threading
# ---------------------------------------------------------------------------


def test_effective_style_default_diagram_bg_none():
    config = MagicMock()
    config.extensions = []
    config.doxtr_roadmap_use_theme_core = False
    # Force all roadmap_* config to None so defaults apply.
    for attr in (
        "doxtr_roadmap_default_scale", "doxtr_roadmap_scale_factor",
        "doxtr_roadmap_default_start", "doxtr_roadmap_default_title",
        "doxtr_roadmap_clean_style", "doxtr_roadmap_close_weekends_on_single_period",
        "doxtr_roadmap_bar", "doxtr_roadmap_sections", "doxtr_roadmap_today",
        "doxtr_roadmap_fonts", "doxtr_roadmap_closed",
        "doxtr_roadmap_allowed_tags", "doxtr_roadmap_allowed_tag_patterns",
        "doxtr_roadmap_collision_detection",
        "doxtr_roadmap_collision_char_width_factor",
        "doxtr_roadmap_collision_gap_days", "doxtr_roadmap_column_zoom",
        "doxtr_roadmap_diagram_background_color",
    ):
        setattr(config, attr, None)
    style = theme_adapter.get_effective_style(config)
    assert style["diagram_background_color"] == "transparent"
    config.doxtr_image_transparent = False
    assert theme_adapter.get_effective_style(config)["diagram_background_color"] is None


def test_effective_style_user_diagram_bg_override():
    config = MagicMock()
    config.extensions = []
    config.doxtr_roadmap_use_theme_core = False
    for attr in (
        "doxtr_roadmap_default_scale", "doxtr_roadmap_scale_factor",
        "doxtr_roadmap_default_start", "doxtr_roadmap_default_title",
        "doxtr_roadmap_clean_style", "doxtr_roadmap_close_weekends_on_single_period",
        "doxtr_roadmap_bar", "doxtr_roadmap_sections", "doxtr_roadmap_today",
        "doxtr_roadmap_fonts", "doxtr_roadmap_closed",
        "doxtr_roadmap_allowed_tags", "doxtr_roadmap_allowed_tag_patterns",
        "doxtr_roadmap_collision_detection",
        "doxtr_roadmap_collision_char_width_factor",
        "doxtr_roadmap_collision_gap_days", "doxtr_roadmap_column_zoom",
    ):
        setattr(config, attr, None)
    config.doxtr_roadmap_diagram_background_color = "#101010"
    style = theme_adapter.get_effective_style(config)
    assert style["diagram_background_color"] == "#101010"


def test_effective_style_user_foreground_color_override():
    """A user-set doxtr_roadmap_foreground_color overrides the default (None)
    and takes the highest priority (above theme-core dark values)."""
    config = MagicMock()
    config.extensions = []
    config.doxtr_roadmap_use_theme_core = False
    for attr in (
        "doxtr_roadmap_default_scale", "doxtr_roadmap_scale_factor",
        "doxtr_roadmap_default_start", "doxtr_roadmap_default_title",
        "doxtr_roadmap_clean_style", "doxtr_roadmap_close_weekends_on_single_period",
        "doxtr_roadmap_bar", "doxtr_roadmap_sections", "doxtr_roadmap_today",
        "doxtr_roadmap_fonts", "doxtr_roadmap_closed",
        "doxtr_roadmap_allowed_tags", "doxtr_roadmap_allowed_tag_patterns",
        "doxtr_roadmap_collision_detection",
        "doxtr_roadmap_collision_char_width_factor",
        "doxtr_roadmap_collision_gap_days", "doxtr_roadmap_column_zoom",
        "doxtr_roadmap_diagram_background_color",
    ):
        setattr(config, attr, None)
    config.doxtr_roadmap_foreground_color = "#FF0000"
    style = theme_adapter.get_effective_style(config)
    assert style["foreground_color"] == "#FF0000"


# ---------------------------------------------------------------------------
# End-to-end: dark palette → generated PlantUML has dark background
# ---------------------------------------------------------------------------


def test_end_to_end_dark_puml_has_dark_background(monkeypatch):
    dark_palette = {"primary": "#E8E8E8", "secondary": "#B388FF", "page": "#242424"}
    config, ctx = _fake_config_with_dark_ctx(
        active=True, palette=dark_palette, page="#242424", text="#DBDBDB",
    )
    monkeypatch.setattr(
        "doxtr_pdf_layout_core.get_dark_mode_context", lambda c: ctx, raising=False
    )
    partial = theme_adapter._read_theme_core(config)

    # Merge the dark partial into an effective style the way get_effective_style
    # does, then generate.
    from doxtr_roadmap.config_defaults import _deep_merge
    effective = {
        "default_scale": "monthly", "scale_factor": 1.25,
        "default_start": "2026-01-01", "default_title": "Roadmap",
        "clean_style": True, "bar": dict(DEFAULT_CONFIG["bar"]),
        "sections": {}, "today": {}, "fonts": {k: dict(v) for k, v in DEFAULT_CONFIG["fonts"].items()},
        "closed": {}, "diagram_background_color": None,
    }
    effective = _deep_merge(effective, partial)
    out = generator.generate_puml(
        _items_one_task(), effective, project_start=datetime.date(2026, 1, 1)
    )
    assert "BackGroundColor transparent" in out     # default transparent diagram bg
    config.doxtr_image_transparent = False
    partial_opaque = theme_adapter._read_theme_core(config)
    out_opaque = generator.generate_puml(
        _items_one_task(), _deep_merge(effective, partial_opaque), project_start=datetime.date(2026, 1, 1)
    )
    assert "BackGroundColor #242424" in out_opaque  # dark page background when opaque
    assert "#E8E8E8" in out                        # dark done-bar colour
    assert "today is colored in #B388FF" in out    # dark today marker


# ---------------------------------------------------------------------------
# Regression: registered config defaults must not clobber theme-core dark values
# ---------------------------------------------------------------------------


def _dark_config_via_get_effective_style():
    """Build a MagicMock config whose dict-valued roadmap_* options carry the
    DEFAULT_CONFIG values (as Sphinx registers them) while theme-core reports
    dark mode. Reproduces the real build: getattr(config, 'doxtr_roadmap_bar')
    returns the *default* light bar dict even though the user set nothing.
    """
    config = MagicMock()
    config.extensions = ["doxtr_pdf_layout_core"]
    config.doxtr_roadmap_use_theme_core = "auto"
    config.doxtr_semantic_palette = {"primary": "#183060", "secondary": "#78D8F0"}
    config.doxtr_globals = {"light": {}}
    # Dict-valued options: registered with DEFAULT_CONFIG values (non-None!).
    config.doxtr_roadmap_bar = copy.deepcopy(DEFAULT_CONFIG["bar"])
    config.doxtr_roadmap_fonts = copy.deepcopy(DEFAULT_CONFIG["fonts"])
    config.doxtr_roadmap_today = copy.deepcopy(DEFAULT_CONFIG["today"])
    config.doxtr_roadmap_closed = copy.deepcopy(DEFAULT_CONFIG["closed"])
    config.doxtr_roadmap_sections = copy.deepcopy(DEFAULT_CONFIG["sections"])
    # Scalar options: registered defaults; None where DEFAULT_CONFIG is None.
    config.doxtr_roadmap_default_scale = DEFAULT_CONFIG["default_scale"]
    config.doxtr_roadmap_scale_factor = DEFAULT_CONFIG["scale_factor"]
    config.doxtr_roadmap_default_start = None
    config.doxtr_roadmap_default_title = DEFAULT_CONFIG["default_title"]
    config.doxtr_roadmap_clean_style = DEFAULT_CONFIG["clean_style"]
    config.doxtr_roadmap_close_weekends_on_single_period = \
        DEFAULT_CONFIG["close_weekends_on_single_period"]
    config.doxtr_roadmap_collision_detection = DEFAULT_CONFIG["collision_detection"]
    config.doxtr_roadmap_collision_char_width_factor = \
        DEFAULT_CONFIG["collision_char_width_factor"]
    config.doxtr_roadmap_collision_gap_days = DEFAULT_CONFIG["collision_gap_days"]
    config.doxtr_roadmap_column_zoom = DEFAULT_CONFIG["column_zoom"]
    config.doxtr_roadmap_diagram_background_color = \
        DEFAULT_CONFIG["diagram_background_color"]
    config.doxtr_roadmap_foreground_color = DEFAULT_CONFIG["foreground_color"]
    config.doxtr_roadmap_link_appendix = DEFAULT_CONFIG["link_appendix"]
    config.doxtr_roadmap_link_appendix_builders = \
        list(DEFAULT_CONFIG["link_appendix_builders"])
    config.doxtr_roadmap_link_appendix_title = DEFAULT_CONFIG["link_appendix_title"]
    config.doxtr_roadmap_figure = DEFAULT_CONFIG["figure"]
    config.doxtr_roadmap_figure_caption = DEFAULT_CONFIG["figure_caption"]
    config.doxtr_roadmap_html_format = DEFAULT_CONFIG["html_format"]
    config.doxtr_roadmap_latex_format = DEFAULT_CONFIG["latex_format"]
    config.doxtr_roadmap_period_calendars = dict(DEFAULT_CONFIG["period_calendars"])
    config.doxtr_roadmap_period_resolver_hooks = list(DEFAULT_CONFIG["period_resolver_hooks"])
    config.doxtr_roadmap_business_days = DEFAULT_CONFIG["business_days"]
    config.doxtr_roadmap_renderer = DEFAULT_CONFIG["renderer"]
    config.doxtr_roadmap_color_resolver = DEFAULT_CONFIG["color_resolver"]
    return config


def test_registered_defaults_do_not_clobber_dark_theme(monkeypatch):
    """The core bug: doxtr_roadmap_bar / _today are registered with non-None
    DEFAULT_CONFIG dicts, so a naive 'if getattr(...) is not None' merge
    re-applies the LIGHT defaults on top of the dark theme partial, turning
    dark bars back to #FF8C00. get_effective_style must diff against the
    default and keep the dark theme colours.
    """
    dark_palette = {
        "primary": "#AABBDE", "secondary": "#165B6C", "page": "#242424",
    }
    ctx = {
        "active": True, "strategy": "invert", "palette": dark_palette,
        "page_color": "#242424", "text_color": "#DBDBDB",
        "invert_color": lambda c: c,
    }
    monkeypatch.setattr(
        "doxtr_pdf_layout_core.get_dark_mode_context", lambda c: ctx, raising=False
    )
    config = _dark_config_via_get_effective_style()
    eff = theme_adapter.get_effective_style(config)

    # Dark theme values must survive the (default-valued) user merge.
    assert eff["bar"]["done_color"] == "#AABBDE"      # NOT the light #FF8C00
    assert eff["today"]["color"] == "#165B6C"         # NOT the light #E53935
    assert eff["diagram_background_color"] == "transparent"
    config.doxtr_image_transparent = False
    assert theme_adapter.get_effective_style(config)["diagram_background_color"] == "#242424"
    config.doxtr_image_transparent = True
    assert eff["foreground_color"] == "#DBDBDB"       # root FontColor/LineColor
    assert eff["fonts"]["task"]["color"] == "#DBDBDB"
    assert eff["fonts"]["title"]["color"] == "#DBDBDB"
    # The undone (remaining) colour is now ALWAYS derived from the done colour:
    # in dark mode it is undone_brightness_delta percent DARKER than the done
    # colour (#AABBDE), overriding the theme adapter's inverted-default undone.
    # This is the authoritative behaviour for the "undone always darker than
    # done in dark mode" rule.
    from doxtr_roadmap.color_resolver import derive_undone_color
    from doxtr_pdf_layout_core.utils import _get_luminance
    expected_undone = derive_undone_color("#AABBDE", 88.7, dark_mode=True)
    assert eff["bar"]["undone_color"] == expected_undone
    # And it must actually be dark (much lower luminance than the done bar).
    assert _get_luminance(eff["bar"]["undone_color"]) < _get_luminance("#AABBDE")


def test_genuine_user_bar_override_still_wins(monkeypatch):
    """A real user override (value differs from DEFAULT_CONFIG) must still take
    precedence over theme-core, even in dark mode."""
    ctx = {
        "active": True, "strategy": "invert",
        "palette": {"primary": "#AABBDE", "page": "#242424"},
        "page_color": "#242424", "text_color": "#DBDBDB",
        "invert_color": lambda c: c,
    }
    monkeypatch.setattr(
        "doxtr_pdf_layout_core.get_dark_mode_context", lambda c: ctx, raising=False
    )
    config = _dark_config_via_get_effective_style()
    # User genuinely overrides the done colour in conf.py.
    user_bar = copy.deepcopy(DEFAULT_CONFIG["bar"])
    user_bar["done_color"] = "#123456"
    config.doxtr_roadmap_bar = user_bar
    eff = theme_adapter.get_effective_style(config)
    assert eff["bar"]["done_color"] == "#123456"  # user wins over theme dark


def test_dict_diff_helper():
    assert theme_adapter._dict_diff({"a": 1, "b": 2}, {"a": 1, "b": 9}) == {"b": 9}
    assert theme_adapter._dict_diff({"x": {"y": 1}}, {"x": {"y": 1, "z": 2}}) == {"x": {"z": 2}}
    assert theme_adapter._dict_diff({"a": 1}, {"a": 1}) == {}
    assert theme_adapter._dict_diff({}, {"new": 5}) == {"new": 5}
    # None-override: a None value in actual is a genuine override, not "absent"
    assert theme_adapter._dict_diff({"a": "#FF8C00"}, {"a": None}) == {"a": None}
    # Type-mismatch: if actual replaces a dict with a scalar, the scalar wins
    assert theme_adapter._dict_diff({"a": {"x": 1}}, {"a": "replaced"}) == {"a": "replaced"}


# ---------------------------------------------------------------------------
# generator: foreground_color root FontColor/LineColor
# ---------------------------------------------------------------------------


def test_foreground_color_emitted_as_root_fontcolor():
    out = generator.generate_puml(
        _items_one_task(), _cfg(foreground_color="#DBDBDB"),
        project_start=datetime.date(2026, 1, 1),
    )
    style = out[out.index("<style>"):out.index("</style>")]
    # Root-level (not inside a task {} sub-block) FontColor + LineColor.
    assert "   FontColor #DBDBDB" in style
    assert "   LineColor #DBDBDB" in style


def test_foreground_color_absent_by_default():
    cfg = _cfg()
    cfg["foreground_color"] = None
    out = generator.generate_puml(_items_one_task(), cfg)
    style = out[out.index("<style>"):out.index("</style>")]
    # No root-level FontColor line (task sub-block may still have one only if
    # fonts.task.color is set, which the default config leaves as None).
    assert "   FontColor" not in style


def test_default_config_has_foreground_color_key():
    assert "foreground_color" in DEFAULT_CONFIG
    assert DEFAULT_CONFIG["foreground_color"] is None


def test_title_color_via_creole():
    """fonts.title.color renders as an inline <color:...> creole tag."""
    cfg = _cfg()
    cfg["fonts"]["title"] = {"name": None, "size": 24, "style": "bold", "color": "#DBDBDB"}
    out = generator.generate_puml(
        _items_one_task(), cfg, project_start=datetime.date(2026, 1, 1),
        title="My Title",
    )
    assert "<color:#DBDBDB>" in out
    assert "My Title" in out


# ---------------------------------------------------------------------------
# adapter: real hex_dark_invert path for undone + foreground + title
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not hasattr(_dptc, "hex_dark_invert")
    or not hasattr(_dptc, "get_dark_mode_context"),
    reason="requires doxtr-pdf-layout-core with hex_dark_invert and "
    "get_dark_mode_context (>=1.1.9)",
)
def test_dark_undone_and_foreground_with_real_invert(monkeypatch):
    """Using theme-core's real get_dark_mode_context (real hex_dark_invert),
    the dark path must set foreground_color, a dark undone bar, and a title
    colour so timeline headers, milestone labels, in-bar labels and the title
    are all legible on the dark page."""
    import doxtr_pdf_layout_core as core

    config = MagicMock()
    config.doxtr_dark_mode = True
    config.doxtr_dark_mode_strategy_resolved = "invert"
    config.doxtr_dark_semantic_palette = {
        "primary": "#AABBDE", "secondary": "#165B6C", "page": "#242424",
    }
    config.doxtr_dark_text_color = "#DBDBDB"
    config.doxtr_semantic_palette = {"primary": "#183060", "secondary": "#78D8F0"}
    config.doxtr_globals = {"light": {}}

    partial = theme_adapter._read_theme_core(config)

    assert partial["foreground_color"] == "#DBDBDB"
    assert partial["fonts"]["title"]["color"] == "#DBDBDB"
    # Undone cream #FFF3E0 must be soft-inverted to a dark shade (not left light).
    undone = partial["bar"]["undone_color"]
    assert undone != "#FFF3E0"
    assert undone.lower() == core.hex_dark_invert("#FFF3E0").lower()
    # The dark undone must actually be dark (low luminance).
    from doxtr_pdf_layout_core.utils import _get_luminance
    assert _get_luminance(undone) < 0.3


# ---------------------------------------------------------------------------
# D3. invert(seed) fallback when text_color is None
# ---------------------------------------------------------------------------


def test_read_theme_core_dark_invert_fallback_for_text_color(monkeypatch):
    """dark active, text_color=None → label_color = invert(_DARK_LABEL_INVERT_SEED)."""
    invert_fn = lambda c: "#DBDBDB" if c == "#000000" else c  # noqa: E731
    config, ctx = _fake_config_with_dark_ctx(
        active=True,
        palette={"primary": "#E8E8E8"},
        page="#242424",
        text=None,  # text_color absent
    )
    ctx["invert_color"] = invert_fn
    monkeypatch.setattr(
        "doxtr_pdf_layout_core.get_dark_mode_context", lambda c: ctx, raising=False
    )
    partial = theme_adapter._read_theme_core(config)
    # label_color = None or invert("#000000") = "#DBDBDB"
    assert partial["fonts"]["task"]["color"] == "#DBDBDB"
    assert partial["fonts"]["separator"]["color"] == "#DBDBDB"


# ---------------------------------------------------------------------------
# D4. bar.frame_color setdefault semantics
# ---------------------------------------------------------------------------


def test_read_theme_core_dark_frame_color_set_to_text_color(monkeypatch):
    """(a) frame_color not pre-existing → set to text_color."""
    config, ctx = _fake_config_with_dark_ctx(
        active=True,
        palette={"primary": "#E8E8E8"},
        page="#242424",
        text="#DBDBDB",
    )
    monkeypatch.setattr(
        "doxtr_pdf_layout_core.get_dark_mode_context", lambda c: ctx, raising=False
    )
    partial = theme_adapter._read_theme_core(config)
    assert partial["bar"]["frame_color"] == "#DBDBDB"  # text_color wins


def test_read_theme_core_dark_frame_color_falls_back_to_primary(monkeypatch):
    """(a) frame_color not pre-existing, text_color=None → set to primary."""
    config, ctx = _fake_config_with_dark_ctx(
        active=True,
        palette={"primary": "#E8E8E8"},
        page="#242424",
        text=None,
    )
    monkeypatch.setattr(
        "doxtr_pdf_layout_core.get_dark_mode_context", lambda c: ctx, raising=False
    )
    partial = theme_adapter._read_theme_core(config)
    assert partial["bar"]["frame_color"] == "#E8E8E8"  # falls back to primary


# ---------------------------------------------------------------------------
# D5. separator sans_font mapping
# ---------------------------------------------------------------------------


def test_read_theme_core_separator_sans_font(monkeypatch):
    """globals_light sans_font → partial['fonts']['separator']['name']."""
    config, ctx = _fake_config_with_dark_ctx(
        active=False,
        globals_light={"sans_font": "SomeSans"},
    )
    monkeypatch.setattr(
        "doxtr_pdf_layout_core.get_dark_mode_context", lambda c: ctx, raising=False
    )
    partial = theme_adapter._read_theme_core(config)
    assert partial["fonts"]["separator"]["name"] == "SomeSans"


# ---------------------------------------------------------------------------
# D6. Smoke-test the real get_dark_mode_context (skipped on core < 1.1.9)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not hasattr(_dptc, "get_dark_mode_context"),
    reason="requires doxtr-pdf-layout-core >= 0.1.0",
)
def test_real_get_dark_mode_context_returns_dict_with_active():
    """Real get_dark_mode_context returns a dict-like with an 'active' key."""
    config = MagicMock()
    ctx = _dptc.get_dark_mode_context(config)
    assert isinstance(ctx, dict)
    assert "active" in ctx


# ---------------------------------------------------------------------------
# D7. get_effective_style string values for use_theme_core
# ---------------------------------------------------------------------------


_COMMON_NONE_ATTRS = (
    "doxtr_roadmap_default_scale", "doxtr_roadmap_scale_factor",
    "doxtr_roadmap_default_start", "doxtr_roadmap_default_title",
    "doxtr_roadmap_clean_style", "doxtr_roadmap_close_weekends_on_single_period",
    "doxtr_roadmap_bar", "doxtr_roadmap_sections", "doxtr_roadmap_today",
    "doxtr_roadmap_fonts", "doxtr_roadmap_closed",
    "doxtr_roadmap_allowed_tags", "doxtr_roadmap_allowed_tag_patterns",
    "doxtr_roadmap_collision_detection",
    "doxtr_roadmap_collision_char_width_factor",
    "doxtr_roadmap_collision_gap_days", "doxtr_roadmap_column_zoom",
    "doxtr_roadmap_diagram_background_color",
)


def test_effective_style_use_theme_core_string_true(monkeypatch):
    """use_theme_core='true' (string) enables theme-core integration."""
    monkeypatch.setattr(
        "doxtr_pdf_layout_core.get_dark_mode_context",
        lambda c: {"active": False},
        raising=False,
    )
    config = MagicMock()
    config.extensions = ["doxtr_pdf_layout_core"]
    config.doxtr_roadmap_use_theme_core = "true"
    config.doxtr_semantic_palette = {"primary": "#AABBCC", "secondary": "#112233"}
    config.doxtr_globals = {"light": {}}
    for attr in _COMMON_NONE_ATTRS:
        setattr(config, attr, None)
    style = theme_adapter.get_effective_style(config)
    # Theme-core enabled: done_color sourced from light primary (dark inactive)
    assert style["bar"]["done_color"] == "#AABBCC"


def test_effective_style_use_theme_core_string_false():
    """use_theme_core='false' (string) disables theme-core integration."""
    config = MagicMock()
    config.extensions = ["doxtr_pdf_layout_core"]
    config.doxtr_roadmap_use_theme_core = "false"
    config.doxtr_semantic_palette = {"primary": "#AABBCC"}
    config.doxtr_globals = {"light": {}}
    for attr in _COMMON_NONE_ATTRS:
        setattr(config, attr, None)
    style = theme_adapter.get_effective_style(config)
    # Theme-core disabled: done_color stays at the DEFAULT_CONFIG value
    assert style["bar"]["done_color"] == DEFAULT_CONFIG["bar"]["done_color"]


def test_effective_style_and_color_resolver_force_dark_in_auto_mode():
    """force_dark=True uses the theme's dark palette even when dark mode is off."""
    from types import SimpleNamespace
    from doxtr_roadmap.color_resolver import ColorResolver
    from doxtr_roadmap.color_resolver import derive_undone_color

    config = SimpleNamespace(
        extensions=["doxtr_theme_core"],
        doxtr_theme_brand=None,
        doxtr_color_scheme="auto",
        doxtr_dark_mode=False,
        doxtr_semantic_palette={
            "primary": "#5B21B6",
            "secondary": "#1D4ED8",
            "dark": {"primary": "#C4B5FD", "secondary": "#60A5FA", "page": "#111015", "text": "#F3F1F8"},
        },
        doxtr_dark_semantic_palette={},
        doxtr_globals={"light": {}},
        doxtr_roadmap_use_theme_core="auto",
    )
    light_style = theme_adapter.get_effective_style(config, force_dark=False)
    dark_style = theme_adapter.get_effective_style(config, force_dark=True)

    assert light_style["bar"]["done_color"] == "#5B21B6"
    assert light_style["diagram_background_color"] == "transparent"

    assert dark_style["bar"]["done_color"] == "#C4B5FD"
    assert dark_style["diagram_background_color"] == "transparent"
    assert dark_style["foreground_color"] == "#F3F1F8"
    config.doxtr_image_transparent = False
    assert theme_adapter.get_effective_style(config, force_dark=True)["diagram_background_color"] == "#111015"
    config.doxtr_image_transparent = True
    assert dark_style["bar"]["undone_color"] == derive_undone_color("#C4B5FD", 88.7, dark_mode=True)

    resolver_dark = ColorResolver.from_config(config, force_dark=True)
    done_hex, _ = resolver_dark.resolve("dd:primary", dark_style["bar"]["done_color"], None)
    assert done_hex.upper() == "#C4B5FD"
    raw_hex, _ = resolver_dark.resolve("#000000", dark_style["bar"]["done_color"], None)
    assert raw_hex != "#000000"


def test_epub_auto_emits_dual_light_and_dark_plantuml_nodes(tmp_path):
    """In EPUB auto mode, RoadmapDirective emits native light+dark nodes inside a figure."""
    from types import SimpleNamespace
    from docutils import nodes as docutils_nodes
    from docutils.parsers.rst import Parser
    from docutils.utils import new_document
    from docutils.frontend import OptionParser
    import sphinxcontrib.plantuml as scp
    from doxtr_roadmap.directive import RoadmapDirective

    config = SimpleNamespace(
        extensions=["doxtr_theme_core", "doxtr_epub_layout_core"],
        doxtr_theme_brand=None,
        doxtr_color_scheme="auto",
        doxtr_dark_mode=False,
        doxtr_epub_dark_images=True,
        doxtr_semantic_palette={
            "primary": "#5B21B6",
            "dark": {"primary": "#C4B5FD", "page": "#111015", "text": "#F3F1F8"},
        },
        doxtr_dark_semantic_palette={},
        doxtr_globals={"light": {}},
        doxtr_roadmap_use_theme_core="auto",
        doxtr_roadmap_figure=True,
    )
    app = SimpleNamespace(builder=SimpleNamespace(name="epub", format="epub"), config=config)
    env = SimpleNamespace(
        config=config,
        app=app,
        srcdir=str(tmp_path),
        docname="roadmap_doc",
        doc2path=lambda dn, base=None: "roadmap_doc.rst",
    )

    doc = new_document("roadmap_doc.rst", OptionParser(components=(Parser,)).get_default_values())
    doc.settings.env = env
    state = MagicMock()
    state.document = doc
    state.nested_parse = MagicMock()
    state.inline_text = MagicMock(return_value=([docutils_nodes.Text("EPUB Roadmap")], []))

    directive = RoadmapDirective(
        name="roadmap",
        arguments=[],
        options={"caption": "EPUB Roadmap"},
        content=["Section, Task A, 2026-01-01, 2026-02-01"],
        lineno=1,
        content_offset=0,
        block_text=".. roadmap::",
        state=state,
        state_machine=MagicMock(),
    )
    # Bypass add_name side effects for minimal mock doc
    directive.add_name = MagicMock()

    out_nodes = directive.run()
    assert len(out_nodes) == 1
    fig = out_nodes[0]
    assert isinstance(fig, docutils_nodes.figure)
    puml_nodes = [c for c in fig.children if isinstance(c, scp.plantuml)]
    assert len(puml_nodes) == 2
    light_node, dark_node = puml_nodes
    assert "doxtr-img-light" in light_node["classes"]
    assert "doxtr-img-dark" in dark_node["classes"]
    assert light_node.get("html_format") == "svg_img"
    assert dark_node.get("html_format") == "svg_img"
    assert "BackGroundColor transparent" in light_node["uml"]
    assert "BackGroundColor transparent" in dark_node["uml"]
    assert light_node.get("_doxtr_image_themed") is True
    assert dark_node.get("_doxtr_image_themed") is True

    skip_set = getattr(env, "_doxtr_epub_image_skip", set())
    assert len(skip_set) == 4
    assert sum(1 for name in skip_set if name.startswith("plantuml-") and name.endswith(".png")) == 2
    assert sum(1 for name in skip_set if name.startswith("plantuml-") and name.endswith(".svg")) == 2


def test_html_auto_emits_dual_transparent_plantuml_nodes_inside_single_figure(tmp_path):
    """In HTML auto mode with layout core, RoadmapDirective emits dual nodes wrapped in one figure."""
    from types import SimpleNamespace
    from docutils import nodes as docutils_nodes
    from docutils.parsers.rst import Parser
    from docutils.utils import new_document
    from docutils.frontend import OptionParser
    import sphinxcontrib.plantuml as scp
    from doxtr_roadmap.directive import RoadmapDirective

    config = SimpleNamespace(
        extensions=["doxtr_theme_core", "doxtr_html_layout_core"],
        doxtr_theme_brand=None,
        doxtr_color_scheme="auto",
        doxtr_dark_mode=False,
        doxtr_html_dark_images=True,
        doxtr_image_reference_bg="#FAF7F0",
        doxtr_image_reference_bg_dark="#101820",
        doxtr_semantic_palette={
            "primary": "#5B21B6",
            "dark": {"primary": "#C4B5FD", "page": "#111015", "text": "#F3F1F8"},
        },
        doxtr_dark_semantic_palette={},
        doxtr_globals={"light": {}},
        doxtr_roadmap_use_theme_core="auto",
        doxtr_roadmap_figure=True,
    )
    app = SimpleNamespace(builder=SimpleNamespace(name="html", format="html"), config=config)
    env = SimpleNamespace(
        config=config,
        app=app,
        srcdir=str(tmp_path),
        docname="roadmap_html",
        doc2path=lambda dn, base=None: "roadmap_html.rst",
    )
    doc = new_document("roadmap_html.rst", OptionParser(components=(Parser,)).get_default_values())
    doc.settings.env = env
    state = MagicMock()
    state.document = doc
    state.nested_parse = MagicMock()
    state.inline_text = MagicMock(return_value=([docutils_nodes.Text("HTML Roadmap")], []))

    directive = RoadmapDirective(
        name="roadmap",
        arguments=[],
        options={"caption": "HTML Roadmap"},
        content=["Section, Task A, 2026-01-01, 2026-02-01"],
        lineno=1,
        content_offset=0,
        block_text=".. roadmap::",
        state=state,
        state_machine=MagicMock(),
    )
    directive.add_name = MagicMock()
    out_nodes = directive.run()
    assert len(out_nodes) == 1
    fig = out_nodes[0]
    assert isinstance(fig, docutils_nodes.figure)
    puml_nodes = [c for c in fig.children if isinstance(c, scp.plantuml)]
    assert len(puml_nodes) == 2
    assert "doxtr-img-light" in puml_nodes[0]["classes"]
    assert "doxtr-img-dark" in puml_nodes[1]["classes"]
    assert puml_nodes[0].get("_doxtr_image_themed") is True
    assert puml_nodes[1].get("_doxtr_image_themed") is True
    assert "BackGroundColor transparent" in puml_nodes[0]["uml"]
    assert "BackGroundColor transparent" in puml_nodes[1]["uml"]


def test_epub_respects_explicit_html_format_png_override(tmp_path):
    from types import SimpleNamespace
    from docutils import nodes as docutils_nodes
    from docutils.parsers.rst import Parser
    from docutils.utils import new_document
    from docutils.frontend import OptionParser
    import sphinxcontrib.plantuml as scp
    from doxtr_roadmap.directive import RoadmapDirective

    config = SimpleNamespace(
        extensions=[],
        doxtr_color_scheme="light",
        doxtr_roadmap_figure=False,
    )
    app = SimpleNamespace(builder=SimpleNamespace(name="epub", format="epub"), config=config)
    env = SimpleNamespace(
        config=config,
        app=app,
        srcdir=str(tmp_path),
        docname="rm_png",
        doc2path=lambda dn, base=None: "rm_png.rst",
    )
    doc = new_document("rm_png.rst", OptionParser(components=(Parser,)).get_default_values())
    doc.settings.env = env
    state = MagicMock()
    state.document = doc

    d_png = RoadmapDirective(
        name="roadmap",
        arguments=[],
        options={"html-format": "png"},
        content=["section,name,start,end", "Work,Task A,2026-01-01,2026-02-01"],
        lineno=1,
        content_offset=0,
        block_text=".. roadmap::",
        state=state,
        state_machine=MagicMock(),
    )
    d_png.add_name = MagicMock()
    out_nodes = d_png.run()
    puml = next(c for c in out_nodes if isinstance(c, scp.plantuml))
    assert puml.get("html_format") == "png"


def test_mark_roadmap_dark_ready_registers_png_and_svg():
    from types import SimpleNamespace
    from doxtr_roadmap.directive import _mark_roadmap_dark_ready

    env = SimpleNamespace(config=SimpleNamespace(doxtr_color_scheme="dark", doxtr_dark_mode=True))
    _mark_roadmap_dark_ready(None, env, "plantuml-abc123.png", epub_skip=False)
    assert "plantuml-abc123.png" in env._doxtr_dark_substituted
    assert "plantuml-abc123.svg" in env._doxtr_dark_substituted


def test_directive_type_hints_resolve_without_pep649():
    import typing
    from doxtr_roadmap.directive import RoadmapDirective

    hints = typing.get_type_hints(RoadmapDirective._load_from_file_option)
    assert "reader_options" in hints
    assert hints["return"] is tuple

