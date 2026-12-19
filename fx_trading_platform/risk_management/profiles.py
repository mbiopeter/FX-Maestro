"""Explicit portfolio proposals. Instrument feasibility remains a per-order check."""
from math import isfinite

PROFILES = {"Balanced": (.5, 3, 300., 2., 8.),
            "Professional / Conservative": (.25, 4, 500., 1., 5.),
            "Small Account / Aggressive": (1., 2, 250., 3., 10.)}


def propose(account, profile, current):
    equity = account.equity
    amounts = (account.balance, equity, account.margin_free)
    if not all(isfinite(x) and x > 0 for x in amounts) or account.leverage <= 0:
        raise ValueError("Positive balance, equity, free margin and leverage required")
    pct, count, margin, daily, drawdown = PROFILES[profile]
    capital = min(amounts)
    # Avoid interpreting an arbitrary account currency as dollars.
    if account.currency == "USD":
        if capital < 100:
            count = 1
        elif capital < 500:
            count = min(count, 2)
        if capital >= 1000:
            pct *= .5
    pct = round(pct * capital / equity, 4)
    if pct < .05 or account.margin * margin > equity * 100:
        raise ValueError("Insufficient free capital for this profile")
    aggregate = max(.25, count * pct)
    return type(current).model_validate(dict(
        current.model_dump(), risk_per_trade_pct=pct, fixed_lot_size=0.,
        max_simultaneous_positions=count, min_margin_level_pct=margin,
        max_aggregate_open_risk_pct=aggregate, max_currency_exposure_pct=max(.5, min(aggregate, 2*pct)),
        max_gold_exposure_pct=max(.25, pct), daily_loss_limit_pct=daily, max_drawdown_pct=drawdown,
    ))


def preview(st, orch):
    client = orch.mt5_client
    mode = orch.settings.trading_mode.value
    profile = st.selectbox("Risk profile", tuple(PROFILES), key=f"profile_{mode}")
    key = f"risk_preview_{mode}"
    if st.button("Auto Configure Risk"):
        st.session_state[key] = profile
    if st.session_state.get(key) != profile:
        st.session_state.pop(key, None)
        return None
    account = client.get_account_info() if client.is_connected else None
    if not account or not orch.repository.bind_ledger(mode, account):
        st.warning("Connect the matching broker account to preview limits.")
        return None
    try:
        proposal = propose(account, profile, orch.settings.risk)
    except ValueError as error:
        st.warning(str(error))
        return None
    st.write(f"{mode} · {account.currency} · Balance {account.balance:.2f} · Equity {account.equity:.2f} · "
             f"Free margin {account.margin_free:.2f} · Leverage 1:{account.leverage}")
    st.write(f"Estimated stop budget {proposal.risk_per_trade_pct*account.equity/100:.4f} per trade · "
             f"Portfolio {proposal.max_aggregate_open_risk_pct*account.equity/100:.4f} · "
             f"Used margin ceiling {10000/proposal.min_margin_level_pct:.1f}% of equity")
    st.caption("Currency limits count stop risk on each leg. Actual losses can exceed estimates. "
               "Instrument minimum volume and margin may prevent all entries.")
    changes = {k: v for k, v in proposal.model_dump().items() if v != getattr(orch.settings.risk, k)}
    st.json(changes)
    if "Aggressive" in profile and not st.checkbox(f"I accept aggressive limits for {mode}", key=f"accept_{mode}"):
        return None
    if changes and st.button(f"Apply {profile} to {mode}"):
        latest = client.get_account_info()
        if not latest or latest.ledger_identity != account.ledger_identity or latest != account:
            st.warning("Account changed. Review the updated proposal.")
            return None
        st.session_state.pop(key, None)
        return proposal
