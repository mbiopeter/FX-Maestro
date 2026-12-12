# Security and account ownership

## LIVE authorization

**A real account can lose money.** Use DEMO for installation and acceptance. Selecting an account, selecting an execution ledger and granting permission to send broker mutations are separate checks.

1. Verify the broker server, login, account type, currency, open positions, protective orders and permitted instruments directly in MT5. Use a separate data directory and database for each account. See [binding and recovery](order-execution.md#restart-recovery).
2. Review [launch defaults](getting-started.md#launch-modes). A launcher can follow the signed-in account even when a configuration file specifies DEMO. Treat a change in MT5 identity as a shutdown and restart event.
3. Leave `FX_MAESTRO_LIVE_ACCOUNT` absent unless the operator has independently approved real trading. Both [entry](../fx_trading_platform/execution/order_executor.py) and [broker mutation](../fx_trading_platform/mt5/client.py) checks compare the **process environment** with the exact case-sensitive string `<server>/<login>`. The variable is read with `os.getenv`. Putting it in the application dotenv file alone does not grant permission. It is an operational guard, not authentication.
4. **Missing authorization also blocks LIVE protective adjustments, partial exits and close-all.** Verify positions through the broker and maintain an independent exit route. Stopping the engine does not cancel or flatten broker exposure. Removing a shell variable does not revoke a running service's inherited environment. Stop and restart with verified controls.

## Protect local state

- Keep the project, configuration, Wine prefix and service account private. Limit Windows file access to the operator and required service identity. Use a private regular file owned by the Ubuntu service user with mode 600 for `.env`. Rotate exposed credentials at the broker or Telegram provider.
- Do not commit dotenv files, trading databases, WAL files, screenshots, raw logs, account identifiers or exported trade histories. Logs may include server, login and equity. Scrub bug reports and review images before sharing.
- Prefer the combined terminal's loopback listener. Do not publish the Streamlit port to the internet. Restrict other local users and configure firewall or SSH tunnelling. A standalone Streamlit launch has its own network configuration.
- Review third-party dependencies, Wine executables and downloaded installer components before deployment. Test changes in isolation. Back up before imports or migrations. Protect backups at least as carefully as the original.
- Report suspected security defects privately to the repository maintainers. Include the revision, impact and sanitized reproduction. Do not include working credentials.

[Documentation index](README.md)
