"""Streamlit application entrypoint."""

from __future__ import annotations

import streamlit as st

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.application import terminal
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
                    st.toast(f"{new_message.title}: {new_message.body}")
                break
    if history:
        st.session_state.last_service_notification = history[-1]


def main() -> None:
    orch = terminal.active_orchestrator or get_orchestrator()
    if orch.notifier.desktop_toasts_in_dashboard and orch.notifier.settings.desktop_enabled:
        show_service_notifications(orch)
    render_dashboard(orch)


if __name__ == "__main__":
    main()
