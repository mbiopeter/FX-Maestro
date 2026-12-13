import pytest

from fx_trading_platform.dashboard.skeletons import loading_skeleton, skeleton_markup


@pytest.mark.parametrize("page", [
    "Overview", "Markets", "Signals", "Intelligence", "Positions", "Performance",
    "Journal", "Settings", "Controls", "backtest", "comparison",
])
def test_skeletons_have_accessible_status_and_layout(page):
    markup = skeleton_markup(page)
    assert f'aria-label="Loading {page}"' in markup
    assert 'class="skeleton-panel"' in markup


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
