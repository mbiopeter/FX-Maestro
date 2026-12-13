from types import SimpleNamespace as NS

from fx_trading_platform.signals.intraday import choose_direction


def frame(buy, shift=False, sweep=False):
    bias = "BULLISH" if buy else "BEARISH"
    return NS(
        indicators=NS(adx_14=25, macd_hist=1 if buy else -1),
        structure=NS(trend=bias, bos_bullish=False, bos_bearish=False,
                     choch_bullish=shift and buy, choch_bearish=shift and not buy),
        liquidity=NS(recent_sweep=NS(direction=bias + "_SWEEP") if sweep else None),
    )


def test_opposed_direction_needs_shift_even_with_sweeps_and_many_votes():
    rows = [NS(direction="SELL")] * 5
    mtf = NS(timeframes={"M30": frame(False, sweep=True), "M15": frame(False)})
    assert not choose_direction(rows, mtf, "BUY")[0]
    mtf.timeframes["M15"] = frame(False, shift=True)
    mtf.timeframes["M15"].structure.trend = "BULLISH"
    assert choose_direction(rows, mtf, "BUY")[0] == rows


def test_ties_abstain_and_only_winning_side_can_supply_lead():
    buy, sell = NS(direction="BUY"), NS(direction="SELL")
    rows = [sell, buy, sell]
    mtf = NS(timeframes={"H4": frame(False), "H1": frame(False),
                         "M30": frame(True), "M15": frame(True)})
    assert not choose_direction(rows, mtf, None)[0]
    mtf.timeframes["M30"] = frame(True, sweep=True)
    assert not choose_direction(rows, mtf, None)[0]
    mtf.timeframes["M15"] = frame(True, shift=True)
    for order in (rows, rows[::-1], [buy, sell]):
        assert choose_direction(order, mtf, None)[0] == [buy]
    assert not choose_direction([sell], mtf, None)[0]


def test_account_switch_preserves_entry_policy_but_replay_baseline_is_distinct():
    from fx_trading_platform.config.settings import AppSettings, TradingMode
    from fx_trading_platform.financial_engineering.experience import policy_version

    settings = AppSettings(trading_mode=TradingMode.DEMO)
    version = policy_version(settings)
    settings.trading_mode = TradingMode.LIVE
    assert policy_version(settings) == version
    assert policy_version(settings, baseline=True) != version
