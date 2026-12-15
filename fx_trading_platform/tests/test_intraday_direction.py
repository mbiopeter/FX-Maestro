def test_account_switch_preserves_entry_policy():
    from fx_trading_platform.config.settings import AppSettings, TradingMode
    from fx_trading_platform.financial_engineering.experience import policy_version

    settings = AppSettings(trading_mode=TradingMode.DEMO)
    version = policy_version(settings)
    settings.trading_mode = TradingMode.LIVE
    assert policy_version(settings) == version
