"""Presentation-only palette shared by CSS, native widgets and chart renderers."""

import json
from pathlib import Path

_tokens = json.loads(Path(__file__).with_suffix(".json").read_text())
FONT = _tokens["font"]
PALETTES = _tokens["palettes"]
OVERLAY_TOKENS = _tokens["overlayTokens"]
TOKEN_CSS = ':root { color-scheme: light dark;\n' + '\n'.join(
    f'--{name}: light-dark({PALETTES["light"][name]}, {PALETTES["dark"][name]});'
    for name in PALETTES['dark']
) + f'\n--mono: {FONT}; --ui: var(--mono); --raise: var(--card); --gold: var(--accent); --critical: var(--rose); --selected: var(--header); }}'


def native_theme_options():
    """Leave base-theme choice and persistence to Streamlit."""
    options = {"client.toolbarMode": "minimal", "theme.font": FONT,
               "theme.headingFont": FONT, "theme.codeFont": FONT,
               "theme.baseRadius": "none", "theme.buttonRadius": "none"}
    fields = {"primaryColor": "accent", "backgroundColor": "bg", "secondaryBackgroundColor": "card",
              "textColor": "ink", "borderColor": "line", "dataframeHeaderBackgroundColor": "header",
              "redColor": "rose", "redTextColor": "rose", "greenColor": "mint", "greenTextColor": "mint",
              "yellowColor": "warning", "yellowTextColor": "warning", "blueColor": "cyan", "blueTextColor": "cyan"}
    for mode, palette in PALETTES.items():
        options.update({f"theme.{mode}.{field}": palette[token] for field, token in fields.items()})
    return options


def active_palette(st):
    mode = getattr(getattr(getattr(st, "context", None), "theme", None), "type", None) or "light"
    return PALETTES.get(mode, PALETTES["light"])


def style_plot(figure, st):
    """Style a Plotly figure without altering its samples or interactions."""
    palette = active_palette(st)
    figure.update_layout(font=dict(family=FONT, color=palette["ink"]),
                         paper_bgcolor=palette["panel"], plot_bgcolor=palette["panel"],
                         hoverlabel=dict(font_family=FONT, bgcolor=palette["card"], bordercolor=palette["line"]))
    figure.update_xaxes(gridcolor=palette["line"], zerolinecolor=palette["line"])
    figure.update_yaxes(gridcolor=palette["line"], zerolinecolor=palette["line"])
    mapping = {color: palette[key] for source in PALETTES.values() for key, color in source.items()}
    for trace in figure.data:
        for property_name in ("line", "marker"):
            prop = getattr(trace, property_name, None)
            color = getattr(prop, "color", None)
            if isinstance(color, str) and color in mapping:
                prop.color = mapping[color]
