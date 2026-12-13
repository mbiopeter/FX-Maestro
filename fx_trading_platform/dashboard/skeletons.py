"""Layout-shaped placeholders for work that blocks a Streamlit render."""

from contextlib import contextmanager
from html import escape


def _line(width="100%", height=".8rem"):
    return f'<span class="skeleton-line" style="width:{width};height:{height}"></span>'


def _panel(content):
    return f'<div class="skeleton-panel">{content}</div>'


def _collapsed():
    return '<div class="skeleton-panel skeleton-collapsed">' + _line("30%") + '<span aria-hidden="true">›</span></div>'


def _table(rows=5):
    return _panel(_line("38%") + ''.join(
        '<div class="skeleton-table-row">' + ''.join(_line(width) for width in ("75%", "55%", "65%", "50%")) + '</div>'
        for _ in range(rows)
    ))


def _chart(height=300):
    return _panel(_line("30%") + f'<div class="skeleton-chart" style="height:{height}px"></div>')


def _cards(count):
    return '<div class="skeleton-cards">' + ''.join(
        _panel(_line("55%") + _line("75%", "1.35rem") + _line("45%")) for _ in range(count)
    ) + '</div>'


def skeleton_markup(kind):
    """Return a responsive approximation of the requested destination's layout."""
    title = _line("27%", "1.2rem")
    control = _line("35%", "2.2rem")
    layouts = {
        "Overview": _line("50%", "1.8rem") + _cards(6) +
        '<div class="skeleton-workspace">' + _table(8) + _chart(330) + _panel(_line("55%") + _line("80%", "1.5rem") + _chart(110)) + '</div>' +
        '<div class="skeleton-split">' + _table(3) + _table(3) + '</div>',
        "Markets": title + _table(3) + _table(8),
        "Signals": title + control + _table(7) + _panel(_cards(4) + _collapsed() * 3),
        "Intelligence": title + control + _collapsed() + _panel(_line("45%") + _table(7)),
        "Positions": title + _table(5) + control + _chart(420) + _collapsed(),
        "Performance": title + control + _cards(8) + '<div class="skeleton-split">' + _table(3) + _table(3) + '</div>' + control + _collapsed(),
        "Journal": title + control + _table(7) + control + _chart(350) + _collapsed() * 2,
        "Settings": title + control + _panel(_cards(4) + _table(4)) + _collapsed() * 3,
        "Controls": title + _cards(5) + _panel(control + _line("70%")) + _collapsed() * 3,
        "chart": _chart(330),
        "backtest": _panel(title + _cards(6) + _collapsed() * 3) + _chart(280),
        "comparison": _collapsed(),
    }
    body = layouts.get(kind, layouts["Overview"])
    return f'<div class="terminal-skeleton" data-skeleton-kind="{escape(kind, quote=True)}" role="status" aria-label="Loading {escape(kind, quote=True)}"><span class="skeleton-sr">Loading {escape(kind)}…</span>{body}</div>'


@contextmanager
def loading_skeleton(st, kind):
    """Keep a placeholder visible until the corresponding synchronous work ends."""
    placeholder = st.empty()
    placeholder.markdown(skeleton_markup(kind), unsafe_allow_html=True)
    try:
        yield
    finally:
        placeholder.empty()


@contextmanager
def loading_page(st, kind):
    """Render a page in place behind its placeholder until its first render finishes."""
    show = st.session_state.get("_loaded_terminal_page") != kind
    with st.container(key="terminal_page_frame"):
        with st.container(key="terminal_page_loading"):
            placeholder = st.empty()
            if show:
                placeholder.markdown(skeleton_markup(kind), unsafe_allow_html=True)
        try:
            with st.container(key="terminal_page_content"):
                yield
        finally:
            placeholder.empty()
        st.session_state["_loaded_terminal_page"] = kind
