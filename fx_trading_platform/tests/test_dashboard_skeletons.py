import pytest

from fx_trading_platform.dashboard.skeletons import loading_page, loading_skeleton, skeleton_markup


@pytest.mark.parametrize("page", [
    "Overview", "Markets", "Signals", "Intelligence", "Positions", "Performance",
    "Journal", "Settings", "Controls", "backtest", "comparison",
])
def test_skeletons_have_accessible_status_and_layout(page):
    markup = skeleton_markup(page)
    assert f'aria-label="Loading {page}"' in markup
    assert 'class="skeleton-panel' in markup


@pytest.mark.parametrize("page", [
    "Signals", "Intelligence", "Positions", "Performance", "Journal", "Settings", "Controls", "backtest", "comparison",
])
def test_expandable_sections_use_collapsed_placeholders(page):
    assert 'class="skeleton-panel skeleton-collapsed"' in skeleton_markup(page)


def test_skeleton_clears_when_work_fails():
    class Placeholder:
        cleared = False

        def markdown(self, markup, **kwargs):
            assert 'Loading backtest' in markup

        def empty(self):
            self.cleared = True

    class Streamlit:
        def __init__(self):
            self.placeholder = Placeholder()

        def empty(self):
            return self.placeholder

    st = Streamlit()
    with pytest.raises(ValueError), loading_skeleton(st, "backtest"):
        raise ValueError("failed")
    assert st.placeholder.cleared


def test_page_loader_clears_and_only_shows_again_on_navigation():
    class Placeholder:
        def __init__(self):
            self.shown = False
            self.cleared = False

        def markdown(self, markup, **kwargs):
            self.shown = True

        def empty(self):
            self.cleared = True

    class Streamlit:
        def __init__(self):
            self.session_state = {}
            self.placeholders = []

        def container(self, **kwargs):
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def empty(self):
            placeholder = Placeholder()
            self.placeholders.append(placeholder)
            return placeholder

    st = Streamlit()
    with loading_page(st, "Overview"):
        assert st.placeholders[-1].shown
        assert not st.placeholders[-1].cleared
    assert st.placeholders[-1].cleared
    with loading_page(st, "Overview"):
        assert not st.placeholders[-1].shown
    with pytest.raises(ValueError), loading_page(st, "Markets"):
        raise ValueError("failed")
    assert st.placeholders[-1].cleared
    assert st.session_state["_loaded_terminal_page"] == "Overview"
