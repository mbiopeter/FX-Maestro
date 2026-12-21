"""Presentation contracts for the terminal palette and semantic information."""
from copy import deepcopy
from types import SimpleNamespace

import plotly.graph_objects as go

from fx_trading_platform.dashboard.design_tokens import PALETTES, native_theme_options, style_plot
from fx_trading_platform.dashboard.presentation import details, label, metrics, status


def luminance(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in channels]
    return sum(v * weight for v, weight in zip(linear, (.2126, .7152, .0722)))


def test_text_and_status_contrast_in_both_themes():
    for palette in PALETTES.values():
        for text in ('ink', 'muted', 'accent', 'mint', 'rose', 'warning', 'cyan', 'sell'):
            for surface in ('bg', 'panel', 'card', 'header'):
                low, high = sorted((luminance(palette[text]), luminance(palette[surface])))
                assert (high + .05) / (low + .05) >= 4.5, (text, surface)


def test_theme_options_preserve_native_preference_and_match_palette():
    options = native_theme_options()
    assert 'theme.base' not in options
    for mode, palette in PALETTES.items():
        assert options[f'theme.{mode}.backgroundColor'] == palette['bg']
        assert options[f'theme.{mode}.dataframeHeaderBackgroundColor'] == palette['header']
    assert options['theme.baseRadius'] == 'none'


def test_direction_does_not_imply_approval_or_failure():
    assert 'status-buy' in status('BUY') and 'status-up' not in status('BUY')
    assert 'status-sell' in status('SELL') and 'status-down' not in status('SELL')
    assert 'status-up' in status('APPROVED')
    assert 'status-down' in status('REJECTED')
    assert 'status-muted' in status('UNAVAILABLE')


def test_metric_heading_and_exact_values_survive_nested_rendering():
    rows = [('Balance', '123456789.123456789', 'USD', 'flat'), ('Win Rate', '—', 'No trades', 'muted')]
    html = metrics(rows, title='Account overview')
    assert 'aria-level="4">Account overview</div>' in html
    assert '123456789.123456789' in html
    value = {'entry_atr': .001234567891, 'expected_net_rr': 2.123456789, 'confirmation_tf': 'M5'}
    saved = deepcopy(value)
    html = details(value)
    assert 'fx-number' in html and '0.001234567891' in html and '2.123456789' in html
    assert 'Entry ATR' in html and 'Expected Net R:R' in html
    assert label('confirmation_tf') == 'Confirmation Timeframe'
    assert value == saved


def test_plot_theme_preserves_financial_samples_and_interactions():
    fig = go.Figure(go.Scatter(x=[1, 2], y=[1.123456789, -2.123456789], name='Net R',
                              line={'color': PALETTES['dark']['mint']}))
    fig.update_layout(uirevision='same-chart', hovermode='closest')
    before = (list(fig.data[0].x), list(fig.data[0].y))
    for mode in ('light', 'dark'):
        style_plot(fig, SimpleNamespace(context=SimpleNamespace(theme=SimpleNamespace(type=mode))))
        assert (list(fig.data[0].x), list(fig.data[0].y)) == before
        assert fig.layout.uirevision == 'same-chart' and fig.layout.hovermode == 'closest'
        assert fig.layout.paper_bgcolor == PALETTES[mode]['panel']
