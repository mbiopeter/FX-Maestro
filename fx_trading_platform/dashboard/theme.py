"""Financial terminal dark theme CSS and formatting helpers for Streamlit."""

from __future__ import annotations

TERMINAL_CSS = """
<style>
    .stApp {
        background-color: #0b111e;
        color: #e2e8f0;
    }
    section[data-testid="stSidebar"] {
        background-color: #0f172a;
        border-right: 1px solid #1e293b;
    }
    div[data-testid="stMetric"] {
        background-color: #111827;
        border: 1px solid #1e293b;
        border-radius: 6px;
        padding: 10px 14px;
    }
    div[data-testid="stMetricValue"] {
        font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
        font-size: 1.25rem;
        color: #f8fafc;
    }
    .status-banner {
        background-color: #111827;
        border: 1px solid #1e293b;
        border-radius: 6px;
        padding: 10px 16px;
        margin-bottom: 14px;
        font-family: ui-monospace, monospace;
        font-size: 0.85rem;
    }
    .badge-demo {
        background-color: #064e3b;
        color: #6ee7b7;
        padding: 2px 8px;
        border-radius: 4px;
        font-weight: 600;
    }
    .badge-live {
        background-color: #7f1d1d;
        color: #fca5a5;
        padding: 2px 8px;
        border-radius: 4px;
        font-weight: 600;
    }
</style>
"""
