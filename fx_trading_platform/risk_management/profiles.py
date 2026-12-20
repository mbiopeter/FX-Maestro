"""Explicit portfolio proposals. Instrument feasibility remains a per-order check."""
from datetime import datetime, timezone
from math import floor, isfinite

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
    pct = floor(pct * capital / equity * 10000) / 10000
    if pct < .05 or account.margin * margin > equity * 100:
        raise ValueError("Insufficient free capital for this profile")
    aggregate = max(.25, count * pct)
    return type(current).model_validate(dict(
        current.model_dump(), risk_per_trade_pct=pct, fixed_lot_size=0.,
        max_simultaneous_positions=count, min_margin_level_pct=margin,
        max_currency_margin_pct=80. if "Aggressive" in profile and account.currency == "USD" and capital < 100
        else (15. if "Conservative" in profile else 25.),
        max_aggregate_open_risk_pct=aggregate, max_currency_exposure_pct=max(.5, min(aggregate, 2*pct)),
        max_gold_exposure_pct=max(.25, pct), daily_loss_limit_pct=daily, max_drawdown_pct=drawdown,
    ))


def sizing_examples(orch, account, proposal):
    """Price active structural stops using the execution sizing routine without sending orders."""
    from fx_trading_platform.risk_management.risk_manager import PortfolioRiskManager
    manager = PortfolioRiskManager(proposal, orch.settings.sessions, orch.repository, orch.settings.mt5.magic_number)
    for symbol, signal in orch._latest_signals.copy().items():
        mapped = orch.symbol_mapper.mapped_symbols.get(symbol)
        expiry = signal.evidence.get("strategy_setup", {}).get("expires_at")
        if (not mapped or not expiry or signal.decision.value not in ("BUY", "SELL")
                or datetime.fromisoformat(expiry) <= datetime.now(timezone.utc)):
            continue
        snapshot = orch.market_data.get_live_snapshot(mapped)
        if not snapshot or not snapshot.market_open or not snapshot.spec.allows(signal.direction):
            continue
        spec = snapshot.spec
        sell = signal.direction == "SELL"
        quote = snapshot.tick.bid if sell else snapshot.tick.ask
        stop = signal.sl_price
        if not stop or abs(quote-stop) <= spec.min_stop_distance() + snapshot.spread_price:
            continue
        try:
            stressed = orch.mt5_client.stop_loss_amount(mapped.broker_symbol, int(sell), spec.volume_min,
                                                       quote, stop, proposal)
        except ValueError:
            continue
        lots, loss, reason = manager.calculate_position_size(
            account.equity, quote, stop, spec, mapped.definition, stressed_per_lot=stressed/spec.volume_min)
        try:
            margin = orch.mt5_client.standalone_margin(mapped.broker_symbol, int(sell), lots or spec.volume_min, quote)
        except ValueError:
            margin = None
        yield dict(symbol=symbol, stop=stop, lots=lots, estimated_loss=loss, standalone_margin=margin,
                   broker_minimum=spec.volume_min,
                   volume_step=spec.volume_step, contract_size=spec.trade_contract_size, sizing=reason)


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
    st.write(f"Gross standalone margin allowance per currency "
             f"{proposal.max_currency_margin_pct*account.equity/100:.2f} {account.currency}. "
             "The account-wide margin ceiling and free margin also apply.")
    st.caption("Currency exposure counts estimated stop loss on each leg. Actual losses can exceed estimates. "
               "Instrument minimum volume and margin may prevent all entries.")
    changes = {k: v for k, v in proposal.model_dump().items() if v != getattr(orch.settings.risk, k)}
    from fx_trading_platform.dashboard.presentation import risk_comparison, table
    risk_comparison(st, orch.settings.risk, changes)
    examples = list(sizing_examples(orch, account, proposal))
    if examples:
        table(st, examples, hide_index=True)
    else:
        st.caption("No current confirmed setups available for broker sizing.")
    signature = (account.ledger_identity, profile, proposal.model_dump_json(), account.balance)
    previous = st.session_state.get(key + "_displayed")
    st.session_state[key + "_displayed"] = signature
    if "Aggressive" in profile and not st.checkbox(f"I accept aggressive limits for {mode}", key=f"accept_{mode}"):
        return None
    if changes and st.button(f"Apply {profile} to {mode}"):
        latest = client.get_account_info()
        if (previous != signature or not latest or latest.ledger_identity != account.ledger_identity
                or latest != account):
            st.warning("Account changed. Review the updated proposal.")
            return None
        st.session_state.pop(key, None)
        return proposal
