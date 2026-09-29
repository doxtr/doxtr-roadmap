"""Unit tests for the :legend: feature.

Covers the three seams that make up the legend feature:

* ``generator._legend_lines`` — renders the ``legend ... endlegend`` block
  from the (already dd-resolved) config.
* ``directive._legend_validator`` — parses the :legend: option value.
* ``RoadmapDirective._resolve_legend_colors`` — rewrites creole colour
  swatches through the pluggable colour resolver.

These are pure-Python unit tests; they need neither Sphinx nor plantuml.
"""

import pytest

from doxtr_roadmap import generator
from doxtr_roadmap import directive
from doxtr_roadmap.directive import RoadmapDirective


# ---------------------------------------------------------------------------
# generator._legend_lines
# ---------------------------------------------------------------------------

def test_legend_lines_none_returns_empty():
    assert generator._legend_lines(None) == []


def test_legend_lines_plain_str_no_position():
    lines = generator._legend_lines("|=A|=B|")
    assert lines == ["", "legend", "|=A|=B|", "endlegend"]


def test_legend_lines_dict_with_position():
    lines = generator._legend_lines({"position": "right", "body": "|=A|=B|"})
    assert lines == ["", "legend right", "|=A|=B|", "endlegend"]


def test_legend_lines_dict_without_position():
    lines = generator._legend_lines({"position": None, "body": "|=A|"})
    assert lines == ["", "legend", "|=A|", "endlegend"]


def test_legend_lines_empty_body_returns_empty():
    assert generator._legend_lines({"position": "right", "body": ""}) == []


def test_legend_lines_whitespace_only_body_returns_empty():
    assert generator._legend_lines({"body": "   \n  \t "}) == []


def test_legend_lines_invalid_position_falls_back_to_bare_legend():
    lines = generator._legend_lines({"position": "sideways", "body": "|=A|"})
    assert lines == ["", "legend", "|=A|", "endlegend"]


def test_legend_lines_multiline_body_preserved():
    body = "|=A|=B|\n|1|2|\n|3|4|"
    lines = generator._legend_lines({"position": "left", "body": body})
    assert lines == ["", "legend left", "|=A|=B|", "|1|2|", "|3|4|", "endlegend"]


def test_legend_lines_dd_already_resolved_emitted_verbatim():
    # The generator never resolves dd: — it emits the body verbatim.  A body
    # that still contains a dd: token is passed through unchanged.
    body = "|<back:#183060></back>| Phase 1 |"
    lines = generator._legend_lines({"position": "right", "body": body})
    assert lines == ["", "legend right", body, "endlegend"]


def test_legend_lines_non_str_non_dict_returns_empty():
    assert generator._legend_lines(12345) == []


@pytest.mark.parametrize("pos", ["left", "right", "center", "top", "bottom"])
def test_legend_lines_each_position_keyword(pos):
    lines = generator._legend_lines({"position": pos, "body": "|=A|"})
    assert lines[1] == f"legend {pos}"


def test_normalize_legend_variants():
    assert generator.normalize_legend(None) == (None, "")
    assert generator.normalize_legend("body") == (None, "body")
    assert generator.normalize_legend({"position": "top", "body": "b"}) == ("top", "b")
    assert generator.normalize_legend({"body": None}) == (None, "")
    assert generator.normalize_legend(42) == (None, "")


# ---------------------------------------------------------------------------
# directive._legend_validator
# ---------------------------------------------------------------------------

def test_legend_validator_plain_body_no_position():
    result = directive._legend_validator("|=A|=B|\n|1|2|")
    assert result == {"position": None, "body": "|=A|=B|\n|1|2|"}


def test_legend_validator_leading_position_keyword_and_body():
    result = directive._legend_validator("right\n|=A|=B|\n|1|2|")
    assert result == {"position": "right", "body": "|=A|=B|\n|1|2|"}


def test_legend_validator_position_keyword_case_insensitive():
    result = directive._legend_validator("RIGHT\n|=A|")
    assert result == {"position": "right", "body": "|=A|"}


def test_legend_validator_leading_blank_lines_tolerated():
    result = directive._legend_validator("\n\nleft\n|=A|")
    assert result == {"position": "left", "body": "|=A|"}


@pytest.mark.parametrize("value", ["off", "none", "false", "0", "Off", "NONE"])
def test_legend_validator_suppression_returns_false(value):
    assert directive._legend_validator(value) is False


def test_legend_validator_none_argument_raises():
    with pytest.raises(ValueError):
        directive._legend_validator(None)


def test_legend_validator_empty_raises():
    with pytest.raises(ValueError):
        directive._legend_validator("   \n  ")


def test_legend_validator_position_only_no_body_raises():
    with pytest.raises(ValueError):
        directive._legend_validator("right")


# ---------------------------------------------------------------------------
# RoadmapDirective._resolve_legend_colors
# ---------------------------------------------------------------------------

def _stub_resolver_map(mapping):
    """Return a resolver honouring the (expr, default_done, default_frame)
    contract: known exprs resolve to a hex, unknown fall back to default_done.
    """
    def _resolve(expr, default_done, default_frame):
        if expr in mapping:
            return mapping[expr], None
        return default_done, default_frame
    return _resolve


def test_resolve_legend_colors_back_and_color_resolved():
    resolver = _stub_resolver_map({"dd:primary": "#183060"})
    legend = {
        "position": "right",
        "body": "|<back:dd:primary></back>| P1 |\n|<color:dd:primary>x</color>| P2 |",
    }
    result = RoadmapDirective._resolve_legend_colors(None, legend, resolver)
    assert result["position"] == "right"
    assert "<back:#183060>" in result["body"]
    assert "<color:#183060>" in result["body"]
    assert "dd:primary" not in result["body"]


def test_resolve_legend_colors_case_insensitive_keyword():
    resolver = _stub_resolver_map({"dd:primary": "#183060"})
    legend = {"position": None, "body": "|<BACK:dd:primary></back>|"}
    result = RoadmapDirective._resolve_legend_colors(None, legend, resolver)
    assert "<BACK:#183060>" in result["body"]


def test_resolve_legend_colors_unresolvable_left_verbatim():
    # Resolver mirrors ColorResolver: unresolved -> returns default_done (=expr).
    resolver = _stub_resolver_map({})  # nothing resolves
    legend = {"position": None, "body": "|<back:dd:missing></back>|"}
    result = RoadmapDirective._resolve_legend_colors(None, legend, resolver)
    assert result["body"] == "|<back:dd:missing></back>|"


def test_resolve_legend_colors_resolver_returns_falsy_left_verbatim():
    def resolver(expr, default_done, default_frame):
        return None, None
    legend = {"position": None, "body": "|<back:dd:x></back>|"}
    result = RoadmapDirective._resolve_legend_colors(None, legend, resolver)
    assert result["body"] == "|<back:dd:x></back>|"


def test_resolve_legend_colors_resolver_raises_left_verbatim():
    def resolver(expr, default_done, default_frame):
        raise RuntimeError("boom")
    legend = {"position": None, "body": "|<back:dd:x></back>|"}
    result = RoadmapDirective._resolve_legend_colors(None, legend, resolver)
    assert result["body"] == "|<back:dd:x></back>|"


def test_resolve_legend_colors_raw_hex_passthrough():
    # A resolver that returns a raw hex unchanged leaves the swatch verbatim.
    def resolver(expr, default_done, default_frame):
        return expr, None
    legend = {"position": None, "body": "|<back:#008000></back>|"}
    result = RoadmapDirective._resolve_legend_colors(None, legend, resolver)
    assert result["body"] == "|<back:#008000></back>|"


def test_resolve_legend_colors_non_dd_grammar_resolved():
    # Extensibility: a non-dd: grammar handled by the resolver is rewritten too.
    resolver = _stub_resolver_map({"theme:primary": "#abcdef"})
    legend = {"position": None, "body": "|<back:theme:primary></back>|"}
    result = RoadmapDirective._resolve_legend_colors(None, legend, resolver)
    assert "<back:#abcdef>" in result["body"]


def test_resolve_legend_colors_plain_str_returns_dict():
    resolver = _stub_resolver_map({})
    result = RoadmapDirective._resolve_legend_colors(None, "|=A|", resolver)
    assert result == {"position": None, "body": "|=A|"}


def test_resolve_legend_colors_non_str_non_dict_returns_empty_dict():
    resolver = _stub_resolver_map({})
    result = RoadmapDirective._resolve_legend_colors(None, 123, resolver)
    assert result == {"position": None, "body": ""}
