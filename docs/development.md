# Development and contributions

Start with [offline tests](testing.md). Use a separate checkout, temporary database and mock terminal. Read [architecture](architecture.md) for timing and ownership boundaries.

## Directory map

Paths below are relative to [the package](../fx_trading_platform/), except where noted.

| Path | Responsibility |
| --- | --- |
| `main.py`, `application/` | CLI, orchestration, scheduling, process leases and shared terminal |
| `config/`, `database/` | Models, instrument definitions, repository and versioned schema |
| `mt5/`, `market_data/` | Terminal adapter, broker symbols, quotes and candle cache |
| `technical_analysis/`, `currency_strength/` | Structure, indicators and relative currency evidence |
| `economic_calendar/`, `news_intelligence/`, `fundamental_analysis/`, `gold_analysis/` | Event availability, news and instrument context |
| `strategies/`, `signals/` | Setup proposals, scoring, confirmation and structural prices |
| `risk_management/`, `execution/`, `trade_monitoring/` | Exposure, order lifecycle and management |
| `financial_engineering/` | Advisory analysis and historical learning |
| `reporting/` | Recorded trade, signal and execution analytics |
| `dashboard/`, `charting/`, `notifications/`, `reporting/` | Interface, chart artifacts, delivery and analytics |
| `tests/` | Pytest fixtures, MT5 double and JavaScript chart checks |
| Root [packaging](../packaging/), `run.bat`, `run.sh`, `service.sh`, `Build-Installer.ps1` | Boot, desktop distribution and launchers |

## Workflow

1. Branch from the intended base. Reproduce the issue with deterministic inputs. Include UTC event time and when the data became available.
2. Follow nearby Python conventions with four-space indentation, typed interfaces, small pure calculations and explicit unavailable states. Keep broker I/O inside adapters. Maintain stable strategy names and ledger identifiers.
3. Change [requirements.txt](../requirements.txt) only when needed. Retain Windows platform markers, verify a clean install and run `python -m pip check`. Check installer and Wine bootstrap assumptions when changing dependencies.
4. Run focused tests and then the offline suite. For trading changes document the baseline, costs, paired sample and uncertainty. Keep unvalidated decisions in research. Review `git diff --check` and stage only intended files.
5. Submit focused commits and a pull request with motivation, changed defaults, compatibility, tests, failure behavior, migration and rollback steps. Remove credentials, account IDs, databases and private screenshots.

## Extension recipes

- **Strategy.** Follow [BaseStrategy](../fx_trading_platform/strategies/base.py). Implement `evaluate(mtf, current_price)` returning a StrategyResult or `no_signal` with a reason. Register through the [catalog](../fx_trading_platform/strategies/__init__.py). Check settings, lookback bounds, dashboard selection and persisted configuration. Test both directions, missing bars and conflicting setups with the strategy disabled by default.
- **Indicator.** Add a series calculation to [indicators.py](../fx_trading_platform/technical_analysis/indicators.py). Expose it through [multi-timeframe analysis](../fx_trading_platform/technical_analysis/mtf_analyzer.py). Test flat data, warm-up and prefix invariance by appending future bars and comparing earlier outputs. Check overlap with existing evidence before scoring.
- **Analyst.** Follow [the Director](../fx_trading_platform/financial_engineering/director.py). Return timestamped evidence with a missing-data reason. Preserve existing serialized readers and test that advisory output cannot send an order.
- **Risk rule.** Add the bound in [settings](../fx_trading_platform/config/settings.py), a reasoned decision in the [risk manager](../fx_trading_platform/risk_management/risk_manager.py) and applicable final rechecks. Test below, at and above the limit, missing inputs and restart. Exercise the same checks through the broker test double.
- **Dashboard component.** Build a read-only renderer in [financial_views.py](../fx_trading_platform/dashboard/financial_views.py) or [pages_impl.py](../fx_trading_platform/dashboard/pages_impl.py). Wire page navigation through [app.py](../fx_trading_platform/dashboard/app.py) when needed. Scope queries by ledger, label samples and handle empty history. Verify a rerun cannot duplicate a mutation.
- **Migration.** Inspect [schema](../fx_trading_platform/database/schema.py) and [repository](../fx_trading_platform/database/repository.py). Append a versioned change, preserve old rows and use nullable fields for unknown historical values. Exercise fresh creation, upgrade from a fixture and reopening twice. Check indexes, account isolation and old-reader behavior. Rehearse [restore](database.md#backup-and-restore) before release.

For debugging, follow one symbol and UTC decision hour from signal through risk event, intent, ticket and closing deals. Inspect a backup before setting breakpoints. A paused debugger can prevent timely reconciliation. See [troubleshooting](troubleshooting.md).

[Documentation index](README.md)
