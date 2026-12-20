"""Streamlit application entrypoint."""

from __future__ import annotations

import streamlit as st

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.application import terminal
from fx_trading_platform.dashboard.presentation import text
from fx_trading_platform.dashboard.pages_impl import render_dashboard


@st.cache_resource
def get_orchestrator() -> TradingOrchestrator:
    orch = TradingOrchestrator()
    orch.initialize()
    return orch


@st.fragment(run_every=2)
def show_service_notifications(orch: TradingOrchestrator) -> None:
    history = orch.notifier.history[:]
    last = st.session_state.get("last_service_notification")
    if last is not None:
        for index, message in enumerate(history):
            if message is last:
                for new_message in history[index + 1:]:
                    st.toast(f"{text(new_message.title)} · {text(new_message.body)}")
                break
    if history:
        st.session_state.last_service_notification = history[-1]


def main() -> None:
    from fx_trading_platform.dashboard.skeletons import loading_skeleton
    from fx_trading_platform.dashboard.theme import SHELL_CSS, TERMINAL_CSS, brand_path

    st.set_page_config(page_title="FX-Maestro", page_icon=str(brand_path), layout="wide")
    st.markdown(SHELL_CSS, unsafe_allow_html=True)
    st.markdown(TERMINAL_CSS, unsafe_allow_html=True)
    if terminal.active_orchestrator or st.session_state.get("_terminal_initialized"):
        orch = terminal.active_orchestrator or get_orchestrator()
    else:
        with loading_skeleton(st, "Overview"):
            orch = get_orchestrator()
        st.session_state["_terminal_initialized"] = True
    if orch.notifier.desktop_toasts_in_dashboard and orch.notifier.settings.desktop_enabled:
        show_service_notifications(orch)
    render_dashboard(orch)


if __name__ == "__main__":
    main()
