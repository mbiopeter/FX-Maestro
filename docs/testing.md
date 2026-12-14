# Testing without a broker

Use a clean checkout with no credentials, data directory from an operating account or LIVE authorization. Run from the repository root. Native Python can run the offline tests on Unix without Wine. The Windows dependency marker installs the MT5 binding on Windows. Exclude the real terminal test explicitly.

## Linux and macOS

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
python -m pytest -q -k "not real_mt5_terminal_readonly_integration"
```

## Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q -k "not real_mt5_terminal_readonly_integration"
```

## Focused checks

In an activated environment run the relevant checks first. The chart test uses Node.js with the built-in test runner.

```sh
python -m pytest -q fx_trading_platform/tests/test_signals_risk_execution.py
python -m pytest -q fx_trading_platform/tests/test_trade_management_recovery.py
python -m pytest -q fx_trading_platform/tests/test_financial_migrations.py
python -m pytest -q fx_trading_platform/tests/test_database_backup.py
python -m pytest -q fx_trading_platform/tests/test_performance.py
node --test fx_trading_platform/tests/test_trade_chart.mjs
```

## Inject a terminal double

```python
from fx_trading_platform.config.settings import MT5Settings
from fx_trading_platform.mt5 import MT5Client
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend, MockMT5Config

backend = MockMT5Backend(MockMT5Config(trade_mode=0, balance=15000.0))
client = MT5Client(MT5Settings(), backend=backend)
assert client.connect()
account = client.get_account_info()
assert account and account.is_demo and account.balance == 15000.0
```

Use pytest `tmp_path` for repositories and `monkeypatch` for quotes, missing positions, timeouts and ambiguous sends. Reopen the same temporary ledger to verify recovery without a second order. Compare [broker tests](../fx_trading_platform/tests/test_mt5_and_market_data.py) and [performance fixtures](../fx_trading_platform/tests/test_performance.py). Passing mocks cannot establish broker compatibility, fill quality or profitability.

[Documentation index](README.md)
