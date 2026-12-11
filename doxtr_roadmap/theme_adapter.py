"""Theme-core adapter for doxtr_roadmap.

Isolates all interaction with ``doxtr_pdf_layout_core``.  The extension operates
correctly without theme-core installed; when theme-core is active its semantic
palette and typography are mapped to roadmap style knobs.

In dark mode a guarded dynamic import of ``get_dark_mode_context`` is attempted
at runtime (with graceful fallback on older cores that do not expose the
helper).  All other interaction with theme-core reads config attributes set by
theme-core's own ``setup()`` via ``getattr(config, 'doxtr_semantic_palette',
None)``, avoiding a hard build-time dependency on the package.
"""

from sphinx.util import logging
from .config_defaults import DEFAULT_CONFIG, _deep_merge

logger = logging.getLogger(__name__)

# Package name of the optional PDF theme-core integration.  Defined here — in
# the integration-boundary module — so it is the single seam that names the
# theme-core package.  The auto-load helper in ``__init__`` imports this
# constant rather than repeating the literal, keeping the name in sync across
# the load (``__init__``) and read/detect (this module) touch points.
_THEME_CORE_PACKAGE = "doxtr_pdf_layout_core"
_UNIVERSAL_THEME_CORE_PACKAGE = "doxtr_theme_core"

# Seed colour used when the dark-mode context provides no text_color and we
# must derive a readable label by soft-inverting the default black.
_DARK_LABEL_INVERT_SEED = "#000000"


# Config attribute that doxtr_pdf_layout_core resolves in its ``config-inited``
# hook. Its presence on the Sphinx config object is an unambiguous signal that
# theme-core's ``setup()`` ran *and* fully initialised — even when theme-core
# was pulled in transitively (e.g. as a dependency of another extension that
# called ``app.setup_extension('doxtr_pdf_layout_core')``) and therefore never
# appears in the user's literal ``conf.py`` ``extensions`` list.
#
# This attribute is deliberately internal to theme-core (a *resolved* value,
# not a user-facing knob), so a project could not plausibly set it by hand
# without theme-core — unlike ``doxtr_semantic_palette``, which a user might
# conceivably define independently.
_THEME_CORE_MARKER_ATTR = "doxtr_dark_mode_strategy_resolved"


def _theme_core_loaded(config) -> bool:
    """Return True when doxtr_pdf_layout_core is active for this build.

    Detection is deliberately broader than a simple ``"doxtr_pdf_layout_core"
    in config.extensions`` check, because Sphinx only lists *user-declared*
    extensions in ``config.extensions``. When another extension loads
    theme-core transitively via ``app.setup_extension('doxtr_pdf_layout_core')``,
    theme-core is fully initialised (its ``setup()`` and ``config-inited`` hook
    run, dark mode resolves) yet it never appears in ``config.extensions``.
    Previously that made roadmap's ``"auto"`` detection miss theme-core, so
    dark-mode colours were never applied and users had to add theme-core to
    ``extensions`` (or set ``doxtr_roadmap_use_theme_core=True``) by hand in
    ``conf.py`` to get correct dark renders. This helper removes that manual
    workaround.

    Signals checked (any one is sufficient):

    1. ``"doxtr_pdf_layout_core"`` is in ``config.extensions`` (explicit load).
    2. :data:`_THEME_CORE_MARKER_ATTR` is present and set on ``config`` — proof
       that theme-core's ``config-inited`` hook ran (transitive or explicit
       load).

    Parameters
    ----------
    config:
        Sphinx config object.

    Returns
    -------
    bool
        True if theme-core is loaded and initialised for this build.
    """
    extensions = getattr(config, "extensions", None) or []
    if _UNIVERSAL_THEME_CORE_PACKAGE in extensions or _THEME_CORE_PACKAGE in extensions:
        return True
    # Transitive load: theme-core's config-inited hook set this resolved value
    # even though it is absent from the user's conf.py extensions list. A
    # MagicMock returns a truthy attribute for *any* name, so guard against
    # that in tests by requiring a real, non-callable string value.
    val = getattr(config, _THEME_CORE_MARKER_ATTR, None)
    return isinstance(val, str) and bool(val)


def _dict_diff(default: dict, actual: dict) -> dict:
    """Return the sub-tree of *actual* that differs from *default*.

    Used to recover the user's genuine ``conf.py`` overrides from a config
    value that was registered with a non-None default dict. Keys whose value
    equals the default are dropped; nested dicts are diffed recursively; keys
    present in *actual* but not *default* are kept as-is.

    A ``None`` value in *actual* is treated as a genuine override and
    included in the diff — it overrides the default / theme-core value.

    Examples
    --------
    >>> _dict_diff({"a": 1, "b": 2}, {"a": 1, "b": 9})
    {'b': 9}
    >>> _dict_diff({"x": {"y": 1}}, {"x": {"y": 1, "z": 2}})
    {'x': {'z': 2}}
    >>> _dict_diff({"a": 1}, {"a": 1})
    {}
    """
    diff: dict = {}
    for key, act_val in actual.items():
        if key not in default:
            diff[key] = act_val
            continue
        def_val = default[key]
        if isinstance(act_val, dict) and isinstance(def_val, dict):
            nested = _dict_diff(def_val, act_val)
            if nested:
                diff[key] = nested
        elif act_val != def_val:
            diff[key] = act_val
    return diff


def _is_transparent_enabled(config) -> bool:
    """Return True unless ``doxtr_image_transparent`` is explicitly False."""
    raw = getattr(config, "doxtr_image_transparent", None)
    if isinstance(raw, bool):
        return raw
    return True


def _get_dark_mode_context(config, *, force_dark: bool = False):
    """Guarded call to ``doxtr_pdf_layout_core.get_dark_mode_context``.

    This is the sole integration point used by ``_read_theme_core`` to
    determine whether dark mode is active and to retrieve the dark palette.

    When *force_dark* is ``True`` (e.g. generating the dark variant in an
    ``auto``-scheme EPUB build), resolves the dark palette via
    ``doxtr_theme_core.resolve_theme_palettes`` (or ``get_dark_palette``) even
    when global ``doxtr_dark_mode`` is inactive.
    """
    if force_dark:
        try:
            from doxtr_theme_core import hex_dark_invert, resolve_theme_palettes

            _, _, dark_pal, wcag_level, _, _ = resolve_theme_palettes(config)
            if isinstance(dark_pal, dict) and dark_pal:
                return {
                    "active": True,
                    "strategy": "invert",
                    "palette": dark_pal,
                    "page_color": dark_pal.get("page"),
                    "text_color": dark_pal.get("text"),
                    "wcag_level": wcag_level,
                    "invert_color": hex_dark_invert,
                }
        except (ImportError, AttributeError, TypeError, ValueError):
            logger.debug(
                "[doxtr-roadmap] resolve_theme_palettes unavailable for force_dark",
                exc_info=True,
            )
        try:
            from doxtr_pdf_layout_core import get_dark_palette, hex_dark_invert

            pal = get_dark_palette(config)
            if isinstance(pal, dict) and pal:
                return {
                    "active": True,
                    "strategy": "invert",
                    "palette": pal,
                    "page_color": pal.get("page"),
                    "text_color": pal.get("text"),
                    "invert_color": hex_dark_invert,
                }
        except (ImportError, AttributeError, TypeError, ValueError):
            logger.debug(
                "[doxtr-roadmap] get_dark_palette unavailable for force_dark",
                exc_info=True,
            )

    extensions = getattr(config, "extensions", None) or []
    use_universal_first = _UNIVERSAL_THEME_CORE_PACKAGE in extensions and (
        _THEME_CORE_PACKAGE not in extensions
    )
    get_dark_mode_context = None
    if use_universal_first:
        try:
            from doxtr_theme_core import get_dark_mode_context
        except ImportError:
            get_dark_mode_context = None
    if get_dark_mode_context is None:
        try:
            from doxtr_pdf_layout_core import get_dark_mode_context
        except ImportError:
            try:
                from doxtr_theme_core import get_dark_mode_context
            except ImportError:
                return None
    try:
        return get_dark_mode_context(config)
    except Exception:
        logger.debug(
            "[doxtr-roadmap] get_dark_mode_context failed; "
            "falling back to light palette",
            exc_info=True,
        )
        return None


def _read_theme_core(config, *, force_dark: bool = False) -> dict:
    """Extract style knobs from a loaded doxtr_pdf_layout_core config.

    Reads ``config.doxtr_semantic_palette`` and
    ``config.doxtr_globals['light']`` and maps them to roadmap style keys.
    Returns only the keys that could be read; missing keys are not included,
    so callers can merge with a lower-priority base dict.

    Dark mode
    ~~~~~~~~~
    When theme-core reports that dark mode is active (via its public
    ``get_dark_mode_context`` helper), the *dark* semantic palette is used
    instead of the light one, and additional dark-appropriate knobs are set:
    the diagram background is set to the dark page colour, and task /
    separator / timeline fonts are given a readable light colour. This lets
    the generated Gantt render natively for the dark PDF instead of relying on
    theme-core's lossy per-pixel image inversion (roadmap generates its
    PlantUML source *inline*, so the ``_dark`` file-swap cannot help it).

    Parameters
    ----------
    config:
        Sphinx config object (already confirmed to have theme-core attributes).

    Returns
    -------
    dict
        Partial style dict with any of: ``bar.done_color``, ``bar.frame_color``,
        ``today.color``, ``diagram_background_color``, ``foreground_color``,
        ``fonts.*.name``, ``fonts.*.color``, ``fonts.task.size``.
    """
    doxtr_globals = getattr(config, "doxtr_globals", None) or {}
    globals_light = doxtr_globals.get("light", {}) or {}

    partial: dict = {
        "bar": {},
        "today": {},
        "fonts": {
            "task": {},
            "separator": {},
        },
    }

    # --- Resolve the effective palette (light vs dark) --------------------
    # Prefer theme-core's public dark-mode context helper. It encodes the
    # correct activation logic (dark mode on AND strategy 'invert'); in
    # 'passthrough' mode it reports inactive so light colours stay in use.
    # Fall back gracefully if the installed core predates the helper.
    dark_ctx = _get_dark_mode_context(config, force_dark=force_dark)

    dark_active = bool(dark_ctx and dark_ctx.get("active"))
    if dark_active:
        palette = dark_ctx.get("palette") or {}
        page_color = dark_ctx.get("page_color")
        text_color = dark_ctx.get("text_color")
        _raw_invert = dark_ctx.get("invert_color")
        invert = _raw_invert if callable(_raw_invert) else (lambda c: c)
    else:
        palette = getattr(config, "doxtr_semantic_palette", None) or {}
        page_color = None
        text_color = None
        invert = lambda c: c  # noqa: E731  (identity; never called in light mode)

    primary = palette.get("primary")
    if primary:
        partial["bar"]["done_color"] = primary

    secondary = palette.get("secondary")
    danger = palette.get("danger")
    today_color = secondary or danger
    if today_color:
        partial["today"]["color"] = today_color

    main_font = globals_light.get("main_font")
    if main_font:
        partial["fonts"]["task"]["name"] = main_font

    main_font_size = globals_light.get("main_font_size")
    if main_font_size is not None:
        try:
            partial["fonts"]["task"]["size"] = int(str(main_font_size).replace("pt", ""))
        except (ValueError, AttributeError):
            pass

    sans_font = globals_light.get("sans_font")
    if sans_font:
        partial["fonts"]["separator"]["name"] = sans_font

    # --- Dark-mode / WCAG contrast / transparency knobs --------------------
    transparent = _is_transparent_enabled(config)
    if transparent:
        partial["diagram_background_color"] = "transparent"
    elif dark_active and page_color:
        partial["diagram_background_color"] = page_color

    # Optional WCAG derivation via doxtr_theme_core for dark & custom light ref bgs
    img_ctx = None
    ref_light = getattr(config, "doxtr_image_reference_bg", None)
    ref_dark = getattr(config, "doxtr_image_reference_bg_dark", None)
    has_explicit_light_bg = isinstance(ref_light, str) and bool(ref_light.strip())
    has_explicit_dark_bg = isinstance(ref_dark, str) and bool(ref_dark.strip())
    if dark_active or has_explicit_light_bg:
        try:
            from doxtr_theme_core import resolve_image_theme_contexts

            light_img_ctx, dark_img_ctx = resolve_image_theme_contexts(config)
            img_ctx = dark_img_ctx if dark_active else light_img_ctx
        except Exception:
            img_ctx = None

    if dark_active:
        if has_explicit_dark_bg and img_ctx is not None:
            text_color = img_ctx.text
            page_color = img_ctx.reference_bg
            if not transparent and page_color:
                partial["diagram_background_color"] = page_color
        # Give the frame a subtle light border so bars read on dark bg.
        if primary:
            partial["bar"].setdefault("frame_color", text_color or primary)
        # Invert the "undone" (remaining-work) bar background so the light task
        # label rendered on top of it stays legible.
        _default_undone = DEFAULT_CONFIG["bar"].get("undone_color")
        if _default_undone:
            _dark_undone = invert(_default_undone)
            if _dark_undone:
                partial["bar"]["undone_color"] = _dark_undone
        label_color = text_color or (img_ctx.text if img_ctx is not None else None) or invert(_DARK_LABEL_INVERT_SEED)
        if label_color:
            partial["foreground_color"] = label_color
            partial["fonts"]["task"]["color"] = label_color
            partial["fonts"]["separator"]["color"] = label_color
            partial["fonts"]["month"] = {"color": label_color}
            partial["fonts"]["year"] = {"color": label_color}
            partial["fonts"].setdefault("title", {})["color"] = label_color
    elif has_explicit_light_bg and img_ctx is not None and img_ctx.reference_bg.upper() != "#FFFFFF":
        partial["foreground_color"] = img_ctx.text
        partial["fonts"]["task"]["color"] = img_ctx.text
        partial["fonts"]["separator"]["color"] = img_ctx.text
        partial["fonts"]["month"] = {"color": img_ctx.text}
        partial["fonts"]["year"] = {"color": img_ctx.text}
        partial["fonts"].setdefault("title", {})["color"] = img_ctx.text

    return partial


def get_effective_style(config, *, force_dark: bool = False) -> dict:
    """Return the effective style knobs for the gantt generator.

    Merges (lowest to highest priority):

    1. ``DEFAULT_CONFIG`` values from :mod:`config_defaults`.
    2. Theme-core adapter output (if ``use_theme_core`` is active).
    3. ``doxtr_roadmap_*`` config values set by the user in ``conf.py``.

    Parameters
    ----------
    config:
        Sphinx config object.

    Returns
    -------
    dict
        Flat-ish style dict suitable for passing to
        :func:`generator.generate_puml` (keys: ``bar``, ``fonts``, ``today``,
        ``closed``, ``clean_style``, ``close_weekends_on_single_period``,
        ``default_scale``, ``default_start``, ``default_title``,
        ``scale_factor``, ``sections``).
    """
    # Start from defaults
    effective = {
        "default_scale": DEFAULT_CONFIG["default_scale"],
        "scale_factor": DEFAULT_CONFIG["scale_factor"],
        "default_start": DEFAULT_CONFIG["default_start"],
        "default_title": DEFAULT_CONFIG["default_title"],
        "clean_style": DEFAULT_CONFIG["clean_style"],
        "close_weekends_on_single_period": DEFAULT_CONFIG["close_weekends_on_single_period"],
        "bar":     dict(DEFAULT_CONFIG["bar"]),
        "diagram_background_color": DEFAULT_CONFIG["diagram_background_color"],
        "foreground_color": DEFAULT_CONFIG["foreground_color"],
        "sections": dict(DEFAULT_CONFIG["sections"]),
        "today":   dict(DEFAULT_CONFIG["today"]),
        "fonts":   {k: dict(v) for k, v in DEFAULT_CONFIG["fonts"].items()},
        "closed":  dict(DEFAULT_CONFIG["closed"]),
        "collision_detection": DEFAULT_CONFIG["collision_detection"],
        "collision_char_width_factor": DEFAULT_CONFIG["collision_char_width_factor"],
        "collision_gap_days": DEFAULT_CONFIG["collision_gap_days"],
        "column_zoom": DEFAULT_CONFIG["column_zoom"],
        "html_format": DEFAULT_CONFIG["html_format"],
        "latex_format": DEFAULT_CONFIG["latex_format"],
        "link_appendix": DEFAULT_CONFIG["link_appendix"],
        "link_appendix_builders": list(DEFAULT_CONFIG["link_appendix_builders"]),
        "link_appendix_title": DEFAULT_CONFIG["link_appendix_title"],
        "legend": DEFAULT_CONFIG["legend"],
        "figure": DEFAULT_CONFIG["figure"],
        "figure_caption": DEFAULT_CONFIG["figure_caption"],
        "period_calendars": dict(DEFAULT_CONFIG["period_calendars"]),
        "period_calendars_options": dict(DEFAULT_CONFIG["period_calendars_options"]),
        "period_resolver_hooks": list(DEFAULT_CONFIG["period_resolver_hooks"]),
        "business_days": DEFAULT_CONFIG["business_days"],
        "renderer": DEFAULT_CONFIG["renderer"],
        "color_resolver": DEFAULT_CONFIG["color_resolver"],
        "row_resolver": DEFAULT_CONFIG["row_resolver"],
        "ignorable_columns": list(DEFAULT_CONFIG["ignorable_columns"]),
    }

    # Resolve use_theme_core: "auto" → True iff core is in extensions
    raw_use_theme_core = getattr(config, "doxtr_roadmap_use_theme_core", "auto")
    if isinstance(raw_use_theme_core, str):
        if raw_use_theme_core.lower() in ("true", "1"):
            use_theme_core = True
        elif raw_use_theme_core.lower() in ("false", "0"):
            use_theme_core = False
        else:  # "auto"
            use_theme_core = _theme_core_loaded(config)
    else:
        use_theme_core = bool(raw_use_theme_core)

    if use_theme_core:
        # Check core is actually loaded
        core_present = _theme_core_loaded(config)
        if not core_present:
            logger.warning(
                "doxtr-roadmap: doxtr_roadmap_use_theme_core=True but "
                "'%s' is not in extensions; "
                "falling back to default style.",
                _THEME_CORE_PACKAGE,
            )
        else:
            theme_partial = _read_theme_core(config, force_dark=force_dark)
            effective = _deep_merge(effective, theme_partial)
    elif _is_transparent_enabled(config) and effective.get("diagram_background_color") is None:
        effective["diagram_background_color"] = "transparent"

    # Apply user-configured doxtr_roadmap_* values on top (highest priority)
    def _attr(name, fallback):
        val = getattr(config, name, None)
        return val if val is not None else fallback

    def _user_delta(name, default_dict):
        """Return only the sub-keys the user actually changed from the default.

        ``doxtr_roadmap_bar`` / ``_today`` / ``_fonts`` / ``_closed`` /
        ``_sections`` are registered with ``DEFAULT_CONFIG`` values as their
        Sphinx config defaults, so ``getattr`` returns a *non-None* dict even
        when the user set nothing in ``conf.py``. Merging that whole default
        dict on top of the theme-core partial would clobber theme-core's
        colours (e.g. re-apply the light ``#FF8C00`` done-bar over the dark
        palette). Instead we diff the config value against the registered
        default and return only the genuinely-overridden sub-keys, recursing
        into nested dicts. Returns ``{}`` when the user changed nothing.
        """
        val = getattr(config, name, None)
        if not isinstance(val, dict):
            return {}
        return _dict_diff(default_dict or {}, val)

    user_bar = _user_delta("doxtr_roadmap_bar", DEFAULT_CONFIG["bar"])
    if user_bar:
        effective["bar"] = _deep_merge(effective["bar"], user_bar)

    user_fonts = _user_delta("doxtr_roadmap_fonts", DEFAULT_CONFIG["fonts"])
    if user_fonts:
        effective["fonts"] = _deep_merge(effective["fonts"], user_fonts)

    user_today = _user_delta("doxtr_roadmap_today", DEFAULT_CONFIG["today"])
    if user_today:
        effective["today"] = _deep_merge(effective["today"], user_today)

    user_closed = _user_delta("doxtr_roadmap_closed", DEFAULT_CONFIG["closed"])
    if user_closed:
        effective["closed"] = _deep_merge(effective["closed"], user_closed)

    user_sections = _user_delta("doxtr_roadmap_sections", DEFAULT_CONFIG["sections"])
    if user_sections:
        effective["sections"] = _deep_merge(effective["sections"], user_sections)

    for simple_key, cfg_key in (
        ("default_scale", "doxtr_roadmap_default_scale"),
        ("scale_factor", "doxtr_roadmap_scale_factor"),
        ("default_start", "doxtr_roadmap_default_start"),
        ("default_title", "doxtr_roadmap_default_title"),
        ("clean_style", "doxtr_roadmap_clean_style"),
        ("close_weekends_on_single_period",
         "doxtr_roadmap_close_weekends_on_single_period"),
        ("collision_detection", "doxtr_roadmap_collision_detection"),
        ("collision_char_width_factor",
         "doxtr_roadmap_collision_char_width_factor"),
        ("collision_gap_days", "doxtr_roadmap_collision_gap_days"),
        ("column_zoom", "doxtr_roadmap_column_zoom"),
        ("diagram_background_color", "doxtr_roadmap_diagram_background_color"),
        ("foreground_color", "doxtr_roadmap_foreground_color"),
        ("html_format", "doxtr_roadmap_html_format"),
        ("latex_format", "doxtr_roadmap_latex_format"),
        ("link_appendix", "doxtr_roadmap_link_appendix"),
        ("link_appendix_builders", "doxtr_roadmap_link_appendix_builders"),
        ("link_appendix_title", "doxtr_roadmap_link_appendix_title"),
        ("legend", "doxtr_roadmap_legend"),
        ("figure", "doxtr_roadmap_figure"),
        ("figure_caption", "doxtr_roadmap_figure_caption"),
        ("renderer", "doxtr_roadmap_renderer"),
        ("color_resolver", "doxtr_roadmap_color_resolver"),
        ("row_resolver", "doxtr_roadmap_row_resolver"),
        ("ignorable_columns", "doxtr_roadmap_ignorable_columns"),
    ):
        val = getattr(config, cfg_key, None)
        if val is not None:
            effective[simple_key] = val

    from doxtr_data_core import get_merged_period_config
    merged_period = get_merged_period_config(config, prefix="doxtr_roadmap_")
    effective["period_calendars"] = merged_period["period_calendars"]
    effective["period_calendars_options"] = merged_period["period_calendars_options"]
    effective["period_resolver_hooks"] = merged_period["period_resolver_hooks"]
    effective["business_days"] = merged_period["business_days"]

    # ----- Derive the undone (remaining) bar colour from the done colour -----
    # The undone colour is ALWAYS ``undone_brightness_delta`` percent lighter
    # than the done colour in light mode and that much darker in dark mode, so
    # the completed/remaining portions of every bar keep a consistent look
    # regardless of the done colour.  A genuine user override of
    # ``undone_color`` (detected via the bar delta above) always wins, and
    # setting the delta to 0 disables derivation entirely.
    #
    # PlantUML gantt only supports a single global undone background, so this
    # uses the global ``done_color`` and applies to every bar.
    #
    # This built-in derivation only runs for the built-in renderer.  A child
    # theme that replaces the renderer (``doxtr_roadmap_renderer``) receives
    # the raw ``undone_color`` untouched and owns all colour maths itself, so
    # it can opt out of the built-in behaviour simply by supplying its own
    # renderer (or, for the built-in renderer, by setting the delta to 0).
    user_set_undone = isinstance(user_bar, dict) and "undone_color" in user_bar
    delta = effective.get("bar", {}).get("undone_brightness_delta", 0)
    if delta and not user_set_undone and not effective.get("renderer"):
        from .color_resolver import derive_undone_color
        dark_ctx = _get_dark_mode_context(config, force_dark=force_dark)
        dark_active = bool(dark_ctx and dark_ctx.get("active"))
        done_color = effective.get("bar", {}).get("done_color")
        derived = derive_undone_color(done_color, delta, dark_active)
        if derived:
            effective["bar"]["undone_color"] = derived

    return effective
