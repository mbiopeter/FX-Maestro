"""Trading terminal styles that follow the browser's operating-system appearance."""

from base64 import b64encode
from functools import lru_cache
from pathlib import Path

from fx_trading_platform.dashboard.design_tokens import TOKEN_CSS, native_theme_options

brand_path = Path(__file__).with_name("assets") / "fx-maestro.png"


@lru_cache(maxsize=1)
def brand_markup() -> str:
    encoded = b64encode(brand_path.read_bytes()).decode("ascii")
    return (
        '<div class="terminal-brand">'
        f'<img src="data:image/png;base64,{encoded}" alt="">'
        '<span>FX-Maestro</span>'
        '</div>'
    )


def streamlit_theme() -> dict[str, str]:
    return native_theme_options()


SHELL_CSS = """
<style>
    [data-testid="stHeader"] { display: none; }
    .stApp :where(*, *::before, *::after),
    [data-baseweb="popover"], [data-baseweb="popover"] *,
    [data-baseweb="menu"], [data-baseweb="menu"] *,
    [data-testid="stDialog"], [data-testid="stDialog"] *,
    [data-testid="stPopoverBody"], [data-testid="stPopoverBody"] * { border-radius: 0 !important; }
    [data-testid="stMainBlockContainer"] { padding: 0 .55rem 2.2rem; max-width: none; }
    /* Streamlit dims the previous values while a refresh is in flight. */
    .stApp [data-testid="stElementContainer"][data-stale="true"] { opacity: 1 !important; }
    .st-key-terminal_chrome,
    [data-testid="stLayoutWrapper"]:has(> .st-key-terminal_chrome) {
        position: sticky;
        top: 0;
        z-index: 20;
        background: var(--bg, var(--st-background-color, Canvas));
    }
    .st-key-terminal_nav { padding: .45rem .65rem; }
    @media (width > 760px) {
        .st-key-terminal_mobile_nav,
        [data-testid="stLayoutWrapper"]:has(> .st-key-terminal_mobile_nav),
        [data-testid="stPopoverBody"]:has(.st-key-terminal_mobile_routes) { display: none; }
    }
    .st-key-terminal_chrome { anchor-name: --terminal-chrome; }
    .st-key-calendar_toolbar { width: 100%; }
    .st-key-calendar_legend {
        flex: 1 1 auto;
        text-align: right;
    }
    .st-key-calendar_legend [data-testid="stCaptionContainer"] { text-align: right; }
    .st-key-expanded_chart {
        position: fixed;
        inset: 6rem 0 2.2rem;
        top: anchor(--terminal-chrome bottom, 6rem);
        z-index: 19;
        box-sizing: border-box;
        padding: .5rem .65rem;
        background: var(--bg, var(--st-background-color, Canvas));
        overflow: auto;
        container-type: size;
        --expanded-chart-height: max(8rem, calc(100cqh - 5.5rem));
    }
    .st-key-expanded_chart:has(.st-key-workspace_tradingview) {
        top: anchor(--terminal-ticker bottom, 6rem);
        bottom: env(safe-area-inset-bottom, 0px);
        padding: 0;
        overflow: hidden;
    }
    .st-key-expanded_chart .st-key-expand_chart_workspace {
        position: absolute;
        top: 2px;
        right: 44px;
        z-index: 1;
    }
    .st-key-expanded_chart .st-key-expand_chart_workspace button {
        width: 36px;
        height: 36px;
        padding: 0;
        color: var(--ink);
        background: var(--panel);
        border: 1px solid var(--line);
        box-shadow: none;
    }
    .st-key-expanded_chart .st-key-expand_chart_workspace button:hover {
        background: var(--header);
        color: var(--ink);
    }
    .st-key-expanded_chart .st-key-expand_chart_workspace button [data-testid="stMarkdownContainer"] {
        position: absolute;
        clip-path: inset(50%);
        width: 1px;
        height: 1px;
    }
    .stApp:has(.st-key-workspace_tradingview) .workstation-footer {
        display: none;
    }
    .stApp:has(.st-key-workspace_tradingview) .st-key-terminal_chrome {
        position: fixed;
        inset: 0 0 auto;
    }
    /* Keep the scrolling chart toolbar accessible on narrow phones. */
    @media (max-width: 640px) {
        .stApp:has(.st-key-workspace_tradingview) .st-key-terminal_chrome .st-key-terminal_nav {
            padding-right: 3.25rem;
            anchor-name: --workspace-nav;
        }
        .st-key-expanded_chart:has(.st-key-workspace_tradingview) {
            z-index: 21;
            overflow: visible;
        }
        .st-key-expanded_chart .st-key-expand_chart_workspace {
            position: fixed;
            top: anchor(--workspace-nav center, 30px);
            transform: translateY(-50%);
            right: 8px;
        }
    }
    .st-key-expanded_chart [data-testid="stPlotlyChart"] {
        height: var(--expanded-chart-height) !important;
    }
    .st-key-expanded_chart [data-testid="stImage"] img {
        max-height: var(--expanded-chart-height);
        object-fit: contain;
    }
    .terminal-skeleton { display: grid; gap: .55rem; }
    .st-key-terminal_page_frame { position: relative; }
    .st-key-terminal_page_frame:has(.st-key-terminal_page_loading .terminal-skeleton)
    .st-key-terminal_page_content {
        position: absolute; top: 0; left: 0; width: 100%;
        pointer-events: none;
    }
    .st-key-terminal_page_frame:has(.st-key-terminal_page_loading .terminal-skeleton)
    .st-key-terminal_page_content,
    .st-key-terminal_page_frame:has(.st-key-terminal_page_loading .terminal-skeleton)
    .st-key-terminal_page_content * { visibility: hidden !important; }
    .skeleton-sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
    .skeleton-line { display: block; max-width: 100%; background: var(--line); opacity: .5; }
    .skeleton-panel { min-width: 0; display: grid; align-content: start; gap: .55rem; padding: .65rem;
        border: 1px solid var(--line); background: var(--panel, Canvas); }
    .skeleton-collapsed { display: flex; align-items: center; justify-content: space-between; min-height: 2.75rem; }
    .skeleton-collapsed > span:last-child { color: var(--muted, CanvasText); font-size: 1.2rem; line-height: 1; }
    .skeleton-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 145px), 1fr)); gap: .28rem; }
    .skeleton-workspace { display: grid; grid-template-columns: 1.15fr 2.4fr 1fr; gap: .4rem; }
    .skeleton-split { display: grid; grid-template-columns: 1fr 1fr; gap: .4rem; }
    .skeleton-table-row { display: grid; grid-template-columns: repeat(4, 1fr); gap: .5rem;
        padding: .4rem 0; border-bottom: 1px solid var(--line); }
    .skeleton-chart { background: repeating-linear-gradient(to bottom, transparent 0, transparent 24%,
        var(--line) 25%), repeating-linear-gradient(to right, transparent 0, transparent 19%,
        var(--line) 20%); opacity: .3; }
    .terminal-skeleton .skeleton-line { animation: none; }
    @keyframes skeleton-pulse { 50% { opacity: .2; } }
    @media (prefers-reduced-motion: reduce) { .terminal-skeleton .skeleton-line { animation: none; } }
    @media (max-width: 640px) { .skeleton-workspace, .skeleton-split { grid-template-columns: 1fr; } }
    [data-testid="stToastContainer"] {
        position: fixed !important;
        top: auto !important;
        left: auto !important;
        right: max(1rem, env(safe-area-inset-right)) !important;
        bottom: max(2.3rem, env(safe-area-inset-bottom)) !important;
        z-index: 1000 !important;
        max-width: calc(100vw - 2rem);
    }
    .st-key-overview_grid .st-key-workspace_layout {
        margin-top: .25rem;
    }
    .st-key-overview_grid [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
        align-self: stretch;
    }
    @media (641px <= width <= 1050px) {
        .st-key-overview_grid [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(3)) {
            display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
        }
        .st-key-overview_grid [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
            width: auto; max-width: none;
        }
        .st-key-overview_grid [data-testid="stColumn"]:has(.st-key-price_workspace) {
            grid-column: 1 / -1; grid-row: 1;
        }
    }
    .terminal-ticker {
        anchor-name: --terminal-ticker;
        overflow: hidden; border-block: 1px solid var(--line);
        background: var(--panel, Canvas); font: .77rem var(--mono, monospace); color: var(--ink, CanvasText);
    }
    .ticker-track { animation: ticker-slide 85s linear infinite; display: flex; width: max-content; }
    .ticker-track > div { display: flex; }
    .ticker-track span { padding: .29rem .72rem; white-space: nowrap; border-right: 1px solid var(--line); }
    .ticker-track .ticker-strength b { color: var(--cyan); }
    .ticker-track b { color: var(--gold); margin-right: .35rem; }
    .terminal-ticker:hover .ticker-track, .terminal-ticker:focus-within .ticker-track { animation-play-state: paused; }
    @keyframes ticker-slide { to { transform: translateX(-50%); } }
    @media (prefers-reduced-motion: reduce) {
        .terminal-ticker { overflow-x: auto; }
        .ticker-track { animation: none; }
        .ticker-track > [aria-hidden="true"] { display: none; }
    }
    .compact-row {
        display: flex;
        align-items: baseline;
        flex-wrap: wrap;
        gap: .12rem .47rem;
        padding: .23rem 0;
        border-bottom: 1px solid var(--line);
    }
    .compact-row > span { color: var(--muted, CanvasText); font-size: .8rem; }
    .compact-row > .status-high-impact, .high-impact-title { color: var(--accent); }
    .compact-row > small { margin-inline-start: auto; font: .72rem var(--mono, monospace); }
    .workstation-footer {
        position: fixed; z-index: 25; left: 0; right: 0; bottom: 0;
        display: flex; align-items: center; gap: .3rem .8rem;
        background: var(--panel, Canvas); border-top: 1px solid var(--line);
        color: var(--ink, CanvasText); padding: .32rem .7rem;
        font: 600 .69rem var(--mono, monospace); white-space: nowrap; overflow-x: auto;
    }
    .workstation-footer strong { margin-inline-start: auto; color: var(--accent); }
    .terminal-brand {
        display: flex; align-items: center; gap: .55rem; width: max-content; white-space: nowrap;
        margin-bottom: .5rem;
    }
    .terminal-brand img {
        display: block; flex: none; width: 2.65rem; height: 2.65rem; object-fit: contain;
    }
    [data-testid="stMainBlockContainer"] :is(h1, h2, h3, h4, h5, h6) {
        margin-block: .65rem .6rem;
        padding-block: 0;
        line-height: 1.25;
    }
    .st-key-price_workspace [data-testid="stHeading"] h3 { margin-bottom: .9rem; }
    .session-strip[aria-label="Indicative market sessions"] { margin-block: .65rem; }
    .st-key-calendar_scroll, .st-key-news_scroll,
    [data-testid="stLayoutWrapper"]:has(> :is(.st-key-calendar_scroll, .st-key-news_scroll)) {
        overscroll-behavior-y: contain;
    }

    [data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] { gap: .45rem; }
    [data-testid="stButton"] button, [data-testid="stPopover"] button {
        min-height: 1.75rem; padding: .11rem .52rem;
    }
    .st-key-overview_settlement_details { margin-top: .5rem; }
    .st-key-refresh_intelligence { margin-top: .25rem; }
    [data-testid="stColumn"] { min-width: 0; }
    .detail-fields {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 11rem), 1fr));
        gap: .3rem;
        margin: .2rem 0 .6rem;
    }
    .detail-fields > div {
        min-width: 0;
        border: 1px solid var(--line);
        border-radius: 0;
        background: var(--raise, Canvas);
        padding: .5rem .65rem;
        font-variant-numeric: tabular-nums;
        overflow-wrap: anywhere;
    }
    .detail-fields dt { color: var(--muted, inherit); font-size: .78rem; font-weight: 650; }
    .detail-fields dd { margin: .2rem 0 0; overflow-wrap: anywhere; }
    .detail-fields > .group { grid-column: 1 / -1; background: transparent; }
    .detail-fields > .group > dt { color: var(--ink, inherit); font-size: .88rem; }
    .evidence-list { margin: 0; padding-inline-start: 1.2rem; }
    .evidence-list li { padding: .12rem 0; overflow-wrap: anywhere; }
    .evidence-list li::marker { color: var(--muted); }
    .detail-fields .detail-fields .group, .evidence-list .evidence-list {
        border: 0; padding-inline: 0; list-style: none;
    }
    .evidence-badge {
        display: inline-block; padding: .08rem .45rem; font-weight: 650;
        font-size: .8rem; border: 1px solid currentColor; border-radius: 0;
        background: color-mix(in srgb, currentColor 6%, transparent);
    }
    .evidence-badge.status-warn { color: var(--warning); }
    .detail-fields dd > :is(dl, ul) { margin-block: .25rem 0; }
    .detail-fields > div:has(dd > :is(dl, ul)) { grid-column: 1 / -1; }
    [data-testid="stToast"] {
        border: 1px solid var(--accent) !important;
        border-inline-start-width: 3px !important;
        max-width: calc(100vw - 2rem);
    }
    [data-testid="stToastDynamicIcon"],
    [data-testid="stToastDynamicIcon"] [data-testid="stIconMaterial"] {
        color: var(--accent) !important;
    }
    [data-testid="stToastText"] { overflow-wrap: anywhere; }
    @media (max-width: 640px) {
        [data-testid="stMainBlockContainer"] { padding-inline: .45rem; }
        [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]) {
            flex-direction: column;
            align-items: stretch;
        }
        [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
            flex: 0 0 auto;
            width: 100%;
            max-width: 100%;
        }
        [data-testid="stButton"] button,
        [data-testid="stPopover"] button { min-height: 2.25rem; }
        .account-grid > div { min-width: 0; overflow-wrap: anywhere; }
    }
    @media (max-width: 760px) {
        .st-key-terminal_nav { padding-inline: .45rem; }
        .st-key-terminal_nav .terminal-brand { margin-bottom: 0; }
        .st-key-terminal_desktop_nav,
        [data-testid="stLayoutWrapper"]:has(> .st-key-terminal_desktop_nav) { display: none; }
        .st-key-terminal_mobile_nav [data-testid="stPopover"] button,
        .st-key-terminal_mobile_routes button { min-height: 2.75rem; }
        .st-key-terminal_mobile_routes {
            width: min(16rem, calc(100vw - 3rem));
            max-height: min(28rem, 65dvh);
            overflow-y: auto;
            overscroll-behavior: contain;
        }
        .st-key-terminal_mobile_routes button {
            justify-content: flex-start;
            padding-inline: .75rem;
        }
        .st-key-expanded_chart {
            top: anchor(--terminal-chrome bottom, 14rem);
            bottom: env(safe-area-inset-bottom, 0px);
        }
        [data-testid="stMainBlockContainer"] { padding-bottom: env(safe-area-inset-bottom, 0px); }
        .workstation-footer {
            position: static;
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(min(100%, 8rem), 1fr));
            gap: .35rem .65rem;
            padding: .55rem .45rem;
            white-space: normal;
            overflow-wrap: anywhere;
        }
        .workstation-footer strong { margin-inline-start: 0; }
    }
</style>
"""

TERMINAL_CSS = """
<style>
    .stApp { background: var(--bg); color: var(--ink); font-family: var(--mono); }
    [data-testid="stMainBlockContainer"] h1 { color: var(--ink); font-size: 1.25rem; letter-spacing: -.045em; }
    [data-testid="stMainBlockContainer"] h3 { color: var(--ink); font-size: .92rem; letter-spacing: -.02em; }
    [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p { color: var(--muted) !important; opacity: 1 !important; }
    .terminal-brand span {
        color: var(--ink); font: 750 1.05rem/1 var(--ui); letter-spacing: -.025em;
    }
    .session-strip i {
        display: inline-block; width: .5rem; height: .5rem; margin-right: .6rem;
        background: var(--mint); box-shadow: none;
    }
    [data-testid="stSegmentedControl"] button {
        background: var(--panel); border-color: var(--line); color: var(--muted);
        font-weight: 650; padding-inline: .48rem; min-height: 1.58rem;
    }
    [data-testid="stSegmentedControl"] button[aria-pressed="true"] {
        background: var(--selected); border-color: var(--accent); color: var(--ink);
    }
    .session-strip { display: flex; flex-wrap: wrap; gap: .45rem 1rem; align-items: center; }
    .status-up { color: var(--mint); }
    .status-down { color: var(--rose); }
    .status-demo { color: var(--cyan); }
    .status-flat { color: var(--ink); }
    .session-strip span {
        background: var(--panel); border: 1px solid var(--line);
        padding: .15rem .38rem; font: .74rem var(--mono); color: var(--ink);
    }
    .session-strip small { margin-left: .5rem; color: var(--muted); }
    .session-strip .quiet i { background: var(--muted); box-shadow: none; }
    .session-strip i { height: .37rem; width: .37rem; }
    .account-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 145px), 1fr)); gap: .28rem; }
    .account-grid > div {
        background: var(--card); border: 1px solid var(--line);
        padding: .32rem .45rem;
    }
    .account-grid small, .account-grid span { display: block; color: var(--muted); font-size: .72rem; }
    .account-grid strong { display: block; margin-block: .12rem; font: 650 clamp(.9rem, 1.35vw, 1.25rem) var(--mono); }
    [data-testid="stVerticalBlockBorderWrapper"], [data-testid="stVerticalBlock"][style*="border"] {
        background: var(--panel);
    }
    .st-key-terminal_nav {
        background: var(--panel); border: 1px solid var(--line);
    }
    .st-key-operator_toolbar, .st-key-position_close_panel {
        background: var(--panel); border-color: var(--line);
    }
    .st-key-operator_toolbar button[kind="primary"] { background: var(--panel); border-color: var(--rose); color: var(--rose); }
    .status-muted { color: var(--muted); }
    .st-key-overview_grid [data-testid="stColumn"] {
        background: var(--panel);
        border-color: var(--line);
    }
    [data-testid="stToast"] {
        background: var(--raise);
        color: var(--ink);
    }
    .gold-label { font: 700 1.05rem var(--mono); color: var(--gold); }
    .gold-label span { font: 600 .68rem var(--mono); color: var(--muted); margin-left: .45rem; letter-spacing: .12em; }
    .gold-price { color: var(--ink); font: 650 clamp(1.45rem, 2.2vw, 2.1rem) var(--mono); }
    .gold-price span { font-size: .85rem; margin-left: .65rem; }
    .strength-row {
        display: grid; grid-template-columns: 1.35rem 2.5rem 1fr 3.35rem; gap: .45rem;
        align-items: center; padding: .16rem .1rem; border-bottom: 1px solid var(--line);
        color: var(--ink); font: .78rem var(--mono);
    }
    .strength-row small { color: var(--muted); }
    .strength-row b { text-align: right; }
    .strength-track { height: .36rem; background: var(--line); overflow: hidden; }
    .strength-track i { display: block; height: 100%; }
    .strength-track .up { background: var(--mint); }
    .strength-track .down { background: var(--rose); }
    [data-testid="stMetric"] {
        background: var(--raise); border: 1px solid var(--line); padding: .5rem .72rem;
    }
    [data-testid="stMetricValue"] { font: 650 1.18rem var(--mono); color: var(--ink); }
    [data-testid="stDataFrame"] { overflow: hidden; }
</style>
"""

# Shared visual treatment for every route and Streamlit's portal-based dialogs.
TERMINAL_CSS += """
<style>
    .stApp, [data-testid="stDialog"], [data-testid="stPopoverBody"] {
        font-variant-numeric: tabular-nums; font-family: var(--mono);
    }
    .detail-fields {
        gap: .75rem; padding: .75rem; margin: .5rem 0 1rem;
        border: 1px solid var(--line);
        background: var(--panel);
        grid-template-columns: repeat(auto-fit, minmax(min(100%, 15rem), 1fr));
    }
    .detail-fields > div {
        border: 0; background: transparent;
        padding: .8rem .9rem; min-width: 0;
    }
    .detail-fields dt { font-size: .76rem; font-weight: 500; line-height: 1.5; }
    .detail-fields dd { margin-top: .35rem; font-size: .94rem; line-height: 1.6; color: var(--ink); }
    .detail-fields > .group { border-top: 1px solid var(--line); }
    .detail-fields > .group:first-child { border-top: 0; }
    .detail-fields > .group > dt { font-size: .85rem; font-weight: 650; }
    .detail-fields .detail-fields { border: 0; margin: .25rem 0 0; padding: 0; background: transparent; }
    .evidence-list { padding-inline-start: 1.15rem; line-height: 1.65; }
    .evidence-list > li { padding: .3rem .2rem; }
    .evidence-list > li + li { border-top: 1px solid var(--line); }
    .evidence-badge { padding: .15rem .5rem; line-height: 1.4; max-width: 100%; overflow-wrap: anywhere; }
    .status-warn { color: var(--warning); }
    .status-critical { color: var(--critical); }
    .fx-card, .fx-alert { margin-block: .75rem; padding: 1rem; border: 1px solid var(--line); background: var(--panel); min-width: 0; overflow-wrap: anywhere; }
    .fx-card .fx-card-title, .fx-alert .fx-card-title { margin: 0 0 .55rem; font-size: .9rem; font-weight: 650; }
    .fx-card > .detail-fields { margin-bottom: 0; }
    .fx-alert { border-inline-start: 3px solid currentColor; margin-block: .5rem; }
    .fx-alert .fx-alert-body { color: var(--ink); line-height: 1.6; }
    .compact-row { padding-block: .55rem; gap: .3rem .65rem; overflow-wrap: anywhere; }
    .compact-row > * { min-width: 0; }
    .fx-metric-grid, .account-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 11rem), 1fr)); gap: .75rem; align-items: stretch; }
    /* Every scalar field remains a card, including deeply nested records. */
    .detail-fields > .fact, .fx-metric, .account-grid > div, [data-testid="stMetric"] {
        border: 1px solid var(--line); border-radius: 0;
        background: var(--card); padding: .85rem 1rem; min-width: 0;
        box-sizing: border-box;
    }
    .detail-fields > .fact > dd { font-size: 1.05rem; font-weight: 600; }
    .detail-fields > .fact > dt { color: var(--muted); font-weight: 500; }

    .fx-metric > small, .fx-metric > span, .account-grid small, .account-grid span { display: block; color: var(--muted); font-size: .76rem; line-height: 1.5; overflow-wrap: anywhere; }
    .fx-metric strong, .account-grid strong { display: block; margin: .4rem 0; font-size: clamp(1.05rem, 1.4vw, 1.4rem); font-weight: 650; line-height: 1.4; overflow-wrap: anywhere; }
    [data-testid="stMetricValue"], [data-testid="stMetricValue"] > div { white-space: normal; overflow: visible; text-overflow: clip; overflow-wrap: anywhere; line-height: 1.4; }
    [data-testid="stMetricLabel"] { color: var(--muted); height: auto; min-height: 1.5rem; }
    [data-testid="stMetricLabel"] :is(p, [data-testid="stMarkdownContainer"]) {
        white-space: normal !important; overflow: visible !important; text-overflow: clip !important;
    }
    [data-testid="stExpander"], [data-testid="stForm"], [data-testid="stVerticalBlockBorderWrapper"],
    [data-testid="stVerticalBlock"][style*="border"], [data-testid="stDialog"] [role="dialog"], [data-testid="stPopoverBody"] {
        border-color: var(--line); min-width: 0;
    }
    [data-testid="stExpander"] details { border-color: var(--line); }
    [data-testid="stExpander"] summary { padding-block: .75rem; font-weight: 600; }
    [data-testid="stAlert"] { border-inline-start: 3px solid currentColor; line-height: 1.6; overflow-wrap: anywhere; }
    .st-key-performance_metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr)); gap: .75rem; }
    .st-key-performance_metrics > * { width: auto !important; min-width: 0; }
    @media (max-width: 640px) {
        .detail-fields > div { padding: .65rem; }
        .fx-metric-grid, .account-grid { gap: .5rem; }
        .fx-card, .fx-alert { padding: .75rem; }
    }
</style>
"""

TERMINAL_CSS = "<style>" + TOKEN_CSS + "</style>" + TERMINAL_CSS

TERMINAL_CSS += """
<style>
    /* Native widgets, portal menus and custom panels share one terminal surface. */
    .stApp, [data-testid="stDialog"], [data-testid="stPopoverBody"], [data-baseweb="popover"] {
        font-family: var(--mono); color: var(--ink); font-variant-numeric: tabular-nums;
    }
    :is(.stApp, [data-testid="stDialog"], [data-testid="stPopoverBody"], [data-baseweb="popover"])
    :is(p, label, input, textarea, select, button, table, pre, code, h1, h2, h3, h4, h5, h6) {
        font-family: var(--mono);
    }
    [data-testid="stMarkdownContainer"] { line-height: 1.6; }
    [data-testid="stMainBlockContainer"] h1 { font-size: 1.6rem; letter-spacing: 0; font-weight: 750; }
    [data-testid="stMainBlockContainer"] :is(h2, h3, h4), .fx-card .fx-card-title, .fx-alert .fx-card-title,
    .detail-fields > .group > dt { text-transform: uppercase; letter-spacing: .065em; font-weight: 600; }
    [data-testid="stMainBlockContainer"] :is(h2, h3, h4) {
        padding: .65rem .8rem; border: 1px solid var(--line); background: var(--header); font-size: .95rem;
    }
    .st-key-trade_calendar_header {
        background: var(--header); border: 1px solid var(--line); padding: .25rem .5rem .25rem .8rem;
    }
    [data-testid="stMainBlockContainer"] .st-key-trade_calendar_header h2 {
        background: transparent; border: 0; margin: 0; padding: 0;
    }
    .st-key-trade_calendar_header button { min-width: 0; padding-inline: 0; }
    .fx-card, .fx-alert { padding: .75rem; }
    .fx-card > .fx-card-title, .fx-alert > .fx-card-title {
        background: var(--header); border-bottom: 1px solid var(--line);
        margin: -.75rem -.75rem .75rem; padding: .65rem .75rem;
    }
    .detail-fields > .group { border: 1px solid var(--line); padding: .75rem; background: var(--panel); }
    .detail-fields > .group:first-child { border-top: 1px solid var(--line); }
    .detail-fields .detail-fields .group { border: 1px solid var(--line); padding: .75rem; }
    .detail-fields > .group > dt { background: var(--header); padding: .6rem .75rem; margin: -.75rem -.75rem .65rem; border-bottom: 1px solid var(--line); }
    .detail-fields, .fx-metric-grid { grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr)); }
    .fx-metric-grid { grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr)); border: 0; background: transparent; padding: 0; }
    .fx-metric-grid > .fx-section-title { grid-column: 1 / -1; margin: -.75rem -.75rem 0; padding: .65rem .75rem; background: var(--header); border-bottom: 1px solid var(--line); font-size: .85rem; text-transform: uppercase; letter-spacing: .065em; }
    .fx-number { display: block; max-width: 100%; overflow-x: auto; white-space: nowrap; overflow-wrap: normal; font-variant-numeric: tabular-nums; }
    .fx-metric strong { overflow-x: auto; overflow-wrap: normal; }
    [data-testid="stMetricValue"] { overflow-x: auto; }
    [data-testid="stMetricValue"] > div { white-space: nowrap; overflow-wrap: normal; width: max-content; min-width: 100%; }
    .status-buy { color: var(--cyan); }
    .status-sell { color: var(--sell); }
    .status-info { color: var(--cyan); }
    .status-demo { color: var(--muted); }
    .evidence-badge { background: var(--card); font-size: .78rem; font-weight: 600; }
    [data-testid="stExpander"] details, [data-testid="stForm"], [data-testid="stDialog"] [role="dialog"],
    [data-testid="stPopoverBody"], [data-baseweb="popover"] [role="listbox"] {
        background: var(--panel); border: 1px solid var(--line); box-shadow: none;
    }
    [data-testid="stExpander"] summary { background: var(--header); padding: .65rem .75rem; text-transform: uppercase; font-size: .8rem; letter-spacing: .04em; }
    [data-testid="stTabs"] [role="tablist"] { gap: .3rem; flex-wrap: wrap; }
    [data-testid="stTabs"] [role="tab"], [data-testid="stSegmentedControl"] button { border: 1px solid var(--line); background: var(--panel); padding: .45rem .65rem; min-height: 2.2rem; }
    [data-testid="stTabs"] [role="tab"][aria-selected="true"], [data-testid="stSegmentedControl"] button[aria-pressed="true"] {
        color: var(--accent); border-color: var(--accent); background: var(--header);
    }
    :is([data-testid="stButton"], [data-testid="stFormSubmitButton"], [data-testid="stDownloadButton"], [data-testid="stPopover"]) button {
        background: var(--panel); color: var(--ink); border: 1px solid var(--line); min-height: 2.25rem; padding: .4rem .7rem; box-shadow: none;
    }
    button[kind="primary"], button[kind="primaryFormSubmit"] { background: var(--accent); color: var(--bg); border-color: var(--accent); }
    .st-key-operator_toolbar button[kind="primary"], .st-key-position_close_panel button {
        background: var(--panel); color: var(--rose); border-color: var(--rose);
    }
    button:not(:disabled):hover, [role="option"]:hover { background: var(--header); border-color: var(--accent); color: var(--ink); }
    button:disabled { opacity: .55; cursor: not-allowed; }
    :is(button, input, textarea, select, summary, a, [role="tab"], [role="switch"], [role="checkbox"]):focus-visible {
        outline: 2px solid var(--accent) !important; outline-offset: 2px;
    }
    [data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div,
    [data-testid="stNumberInputContainer"] { border: 1px solid var(--line); background: var(--card); box-shadow: none; }
    input, textarea, select { color: var(--ink); caret-color: var(--accent); accent-color: var(--accent); }
    input::placeholder, textarea::placeholder { color: var(--muted); opacity: 1; }
    [data-baseweb="input"]:focus-within, [data-baseweb="textarea"]:focus-within, [data-baseweb="select"]:focus-within { outline: 2px solid var(--accent); outline-offset: 1px; }
    [data-testid="stTable"] { border: 1px solid var(--line); }
    [data-testid="stTable"] th { background: var(--header); color: var(--ink); font-weight: 600; }
    [data-testid="stTable"] :is(th, td) { border-bottom: 1px solid var(--line); padding: .4rem .6rem; }
    [data-testid="stTable"] tr:hover td { background: var(--card); }
    [data-testid="stDataFrame"] { border: 1px solid var(--line); }
    [data-testid="stAlert"] { border: 1px solid currentColor; border-inline-start-width: 3px; box-shadow: none; }
    [data-testid="stToast"] { background: var(--panel); box-shadow: none; }
    [data-testid="stTooltipContent"], [role="tooltip"] { font-family: var(--mono); border-radius: 0; }
    [data-testid="stVerticalBlock"]:has(> [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] [data-testid="stMetric"]) { min-width: 0; }
    .st-key-performance_metrics { padding: 0; background: var(--panel); }
    .st-key-performance_metrics > * { align-self: stretch; }
    .st-key-performance_metrics [data-testid="stMetric"] { height: 100%; }
    #fx-stream { font-family: var(--mono) !important; color: var(--muted); line-height: 1.6; }
    @media (max-width: 640px) {
        .detail-fields, .fx-metric-grid { gap: .5rem; padding: .5rem; }
        .fx-metric-grid > .fx-section-title { margin: -.5rem -.5rem 0; }
        .detail-fields > .fact { padding: .75rem; }
        [data-testid="stTabs"] [role="tab"] { padding-inline: .5rem; }
    }
</style>
"""
