# Dashboard field guide

The screenshots show the current dashboard with synthetic DEMO data. Market values and available controls depend on the selected ledger and broker connection. Verify calendar coverage and account authorization separately in **Controls**.

## Overview

![Overview showing the price workspace and account summary](screenshots/overview.webp)

Check account and portfolio metrics and read the status strip for MT5 connectivity and the next scheduled scan. The Price Chart opens on the instrument of the first open position with a broker mapping. If there is no such position, it opens on the first mapped instrument. Picking another instrument keeps that selection during dashboard refreshes.

Select **Full screen** on the Price Chart to open TradingView with its drawing tools and indicators. The expanded chart uses TradingView market data, which may differ from your broker's quotes. To return to the broker chart, select the collapse icon just left of the camera. On phones, look beside **Menu** in the top bar.

## Markets

![Markets showing Forex and gold instruments](screenshots/markets.webp)

Compare broker symbols, bids and asks, quote freshness, spreads, trends across time frames, and the last signal for each instrument.

## Signals

![Signals showing filters and the signal feed](screenshots/signals.webp)

Filter the recorded decisions and open a signal to inspect the score, strategy, entry reasons, and risk evidence.

## Intelligence

![Intelligence showing the weekly economic calendar and financial news](screenshots/intelligence.webp)

Review the news and economic calendar, currency strength, and financial research. Check availability before interpreting an empty feed.

## Positions

![Positions showing the open-position workspace](screenshots/positions.webp)

Review tracked exposure, position charts, current stops and targets, and management decisions for open positions.

## Performance

![Performance showing the DEMO filters, executed-trade metrics, cumulative P&L and drawdown](screenshots/performance.webp)

Choose a DEMO or LIVE ledger, then filter by UTC date range, instrument, strategy, session and direction. Use **Executed trades** for realized P&L, account equity, drawdown and periodic returns. Open **Signal accuracy**, **Execution quality** or **SL / TP management** for the corresponding records. [Metric definitions and filter rules](performance.md)

## Journal

![Journal showing trade history and audit controls](screenshots/journal.webp)

Inspect saved trades and the associated signal, execution, management history, and screenshots where available.

## Settings

![Settings showing the Portfolio Risk tab and its configuration fields](screenshots/settings.webp)

Review the enabled strategies, signal thresholds, position management, and portfolio risk limits. Apply changes from the relevant panel.

### Data backup and restore

![Data Backup & Restore showing the export passphrase fields and the backup file, fingerprint and passphrase fields for restore](screenshots/backup.webp)

In **Settings → Data Backup & Restore**, create an encrypted `.fxbackup` and save the source fingerprint separately. On the destination, upload the file and enter the fingerprint and passphrase. **Validate backup** previews new records, duplicates, conflicts and compatibility issues before you restore. [Backup and restore guide](database.md#backup-and-restore)

## Controls

![Controls showing trading engine actions and system diagnostics](screenshots/controls.webp)

Start, pause, resume, or stop scheduled scans and review diagnostics. The emergency stop blocks new entries. Closing positions is a separate action that requires confirmation.

## Investigate one decision

1. Check Controls for mode, engine status and connection. Inspect Intelligence for account locks, calendar coverage and pending intents.
2. Match the Signals record by instrument, timestamp and signal ID. Compare its approval threshold, structural levels and M5 reclaim with the Director's advisory opinion. A BUY or SELL is a candidate.
3. Look for the execution outcome and linked ticket. Compare the broker position with Positions. If exposure is unknown follow [recovery](order-execution.md#restart-recovery).
4. For closed trades use Journal to compare net R, management actions and sampled excursions. Use Performance to inspect recorded results for a single ledger. Intelligence holds historical setup evidence and score calibration.

[Documentation index](README.md)
