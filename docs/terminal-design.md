# Terminal presentation

The dashboard uses Streamlit with one light and dark palette in `fx_trading_platform/dashboard/design_tokens.json`. `design_tokens.py` supplies CSS tokens, native Streamlit theme options and Plotly styling. `theme.py` applies the shared geometry and typography to all ten routes, their tabs, forms, expanders, notifications and portal controls.

The native theme selector and its stored preference remain owned by Streamlit. No frontend framework, font download, account setting or trading behaviour is introduced. The monospace stack falls back to locally installed fonts.

## Reusable presentation components

- `details` preserves nested records as bordered parent sections and individual metric cards.
- `metrics` supplies a titled responsive metric grid.
- `metric_section` groups native metrics beneath a section header.
- `status` distinguishes direction from outcome. BUY and SELL use information blue and violet. Approval and failure use green and red.
- `alert` places warnings and errors in semantic bordered panels.
- `table` preserves sortable numeric values, readable structured cells and content-sized table heights.
- `style_plot` changes chart appearance without changing samples, ranges or interactions.

Numeric detail values keep their full representation on one line. An exceptionally long value can be scrolled within its card with the keyboard. Descriptive text wraps. Parent containers, individual cards, badges and interactive controls retain sharp corners.

The Windows startup screen reads the same palette asset, follows the Windows appearance preference and uses static rectangular workflow panels. The installer includes that asset with the desktop application.

The local candlestick chart receives the central palette and font. The weekly Intelligence calendar receives the same CSS tokens and active theme in its iframe. The monthly Trades calendar uses the page palette directly, with a shared title bar, compact 34-pixel arrows, a Sunday-first grid and signed results. The hosted TradingView chart follows the selected light or dark theme, while its internal typography and controls remain owned by TradingView.

## Validation

Presentation regressions cover precision, field labels, status meaning, theme options, minimum 4.5:1 text contrast on all palette surfaces, unchanged chart samples and chart lifecycle behaviour. Existing tests cover routes, filtering, pagination, configuration interactions and financial panels using mock brokers and disposable databases.

Browser review uses an isolated synthetic dashboard. Review all ten routes at desktop, tablet and mobile widths in both themes, plus representative tab, expander and mobile-menu interactions. It never starts the production engine or changes production records.

Native Streamlit theme options are loaded through the existing application startup path. Updating these options takes effect on the next normal application start. Applying the UI code does not itself restart operational services.
