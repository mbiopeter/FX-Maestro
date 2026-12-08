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


def main() -> None:
    orch = terminal.active_orchestrator or get_orchestrator()
    render_dashboard(orch)


if __name__ == "__main__":
    main()
