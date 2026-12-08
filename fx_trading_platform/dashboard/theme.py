"""Visual styles for the dashboard's dark trading terminal."""

TERMINAL_CSS = """
<style>
    .stApp {
        --deck: #0b1622;
        --panel: #101e2b;
        --line: #233747;
        --ink: #e3edf5;
        --muted: #95aabd;
        --mint: #56d9ab;
        --rose: #ff8792;
        --gold: #e4b869;
        --mono: "Cascadia Code", Consolas, monospace;
        background: radial-gradient(ellipse at 82% -25%, #183344 0, #0b1622 55%);
        color: var(--ink);
        font-family: "Segoe UI", system-ui, sans-serif;
    }
    [data-testid="stAppHeader"] { background: transparent; }
    [data-testid="stMainBlockContainer"] { padding-top: 2.5rem; padding-bottom: 2.5rem; max-width: 1720px; }
    [data-testid="stMainBlockContainer"] h1 { color: var(--ink); font-size: 1.8rem; letter-spacing: -.045em; }
    [data-testid="stMainBlockContainer"] h3 { color: var(--ink); font-size: 1.05rem; letter-spacing: -.02em; }
    [data-testid="stCaptionContainer"] { color: var(--muted); }
    .terminal-brand { color: var(--muted); font-weight: 650; font-size: .95rem; letter-spacing: .145em; }
    .terminal-brand span { color: var(--ink); font-weight: 800; }
    .terminal-brand i, .session-strip i {
        display: inline-block; width: .5rem; height: .5rem; border-radius: 50%; margin-right: .6rem;
        background: var(--mint); box-shadow: 0 0 14px #56d9ab50;
    }
    [data-testid="stSegmentedControl"] button {
        background: #122230; border-color: var(--line); color: var(--muted);
        font-weight: 650; padding-inline: .85rem; min-height: 2.15rem;
    }
    [data-testid="stSegmentedControl"] button[aria-pressed="true"] {
        background: #1a3a3c; border-color: #32605b; color: var(--mint);
    }
    .terminal-status, .session-strip { display: flex; flex-wrap: wrap; gap: .45rem 1rem; align-items: center; }
    .terminal-status { font: 600 .72rem var(--mono); color: var(--muted); }
    .terminal-status span { background: #142330; border: 1px solid var(--line); border-radius: 4px; padding: .35rem .55rem; }
    .status-up { color: var(--mint); }
    .status-down { color: var(--rose); }
    .status-demo { color: #8dc9fb; }
    .status-flat { color: var(--ink); }
    .terminal-ticker {
        overflow: hidden; border-block: 1px solid var(--line);
        background: #0b1926; font: .77rem var(--mono); color: var(--ink);
    }
    .ticker-track { animation: ticker-slide 95s linear infinite; display: flex; width: max-content; }
    .ticker-track > div { display: flex; }
    .ticker-track span { padding: .58rem 1.15rem; white-space: nowrap; border-right: 1px solid var(--line); }
    .ticker-track b { color: var(--gold); margin-right: .35rem; }
    .terminal-ticker:hover .ticker-track, .terminal-ticker:focus-within .ticker-track { animation-play-state: paused; }
    @keyframes ticker-slide { to { transform: translateX(-50%); } }
    @media (prefers-reduced-motion: reduce) {
        .terminal-ticker { overflow-x: auto; }
        .ticker-track { animation: none; }
        .ticker-track > [aria-hidden="true"] { display: none; }
    }
    .session-strip span {
        background: #122230; border: 1px solid var(--line); border-radius: 4px;
        padding: .35rem .55rem; font: .74rem var(--mono); color: var(--ink);
    }
    .session-strip small { margin-left: .5rem; color: var(--muted); }
    .session-strip .quiet i { background: #647789; box-shadow: none; }
    .session-strip i { height: .37rem; width: .37rem; }
    .account-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(145px, 1fr)); gap: .65rem; }
    .account-grid > div {
        background: linear-gradient(145deg, #162838, #101d2a); border: 1px solid var(--line);
        border-radius: 7px; padding: .72rem .8rem;
    }
    .account-grid small, .account-grid span { display: block; color: var(--muted); font-size: .72rem; }
    .account-grid strong { display: block; margin-block: .3rem; font: 650 clamp(.9rem, 1.35vw, 1.25rem) var(--mono); }
    [data-testid="stVerticalBlockBorderWrapper"], [data-testid="stVerticalBlock"][style*="border"] {
        background: var(--panel);
    }
    .st-key-gold_panel { background: linear-gradient(145deg, #242629, #101e2b); border-radius: .5rem; }
    .gold-label { font: 700 1.05rem var(--mono); color: var(--gold); }
    .gold-label span { font: 600 .68rem "Segoe UI", sans-serif; color: var(--muted); margin-left: .45rem; letter-spacing: .12em; }
    .gold-price { color: var(--ink); font: 650 clamp(1.45rem, 2.2vw, 2.1rem) var(--mono); }
    .gold-price span { font-size: .85rem; margin-left: .65rem; }
    .strength-row {
        display: grid; grid-template-columns: 1.35rem 2.5rem 1fr 3.35rem; gap: .45rem;
        align-items: center; padding: .42rem .1rem; border-bottom: 1px solid var(--line);
        color: var(--ink); font: .78rem var(--mono);
    }
    .strength-row small { color: var(--muted); }
    .strength-row b { text-align: right; }
    .strength-track { height: .36rem; background: #253847; border-radius: 4px; overflow: hidden; }
    .strength-track i { display: block; height: 100%; border-radius: inherit; }
    .strength-track .up { background: var(--mint); }
    .strength-track .down { background: var(--rose); }
    [data-testid="stMetric"] {
        background: #142433; border: 1px solid var(--line); border-radius: 6px; padding: .5rem .72rem;
    }
    [data-testid="stMetricValue"] { font: 650 1.18rem var(--mono); color: var(--ink); }
    [data-testid="stDataFrame"] { border-radius: 6px; overflow: hidden; }
</style>
"""
