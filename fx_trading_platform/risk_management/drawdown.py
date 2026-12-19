"""Replay broker settlements and observed equity into cash-flow-adjusted guard levels."""

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import math


@dataclass
class Levels:
    day: str
    baseline: float
    peak: float
    day_basis: float
    peak_basis: float
    daily_locked: bool = False
    drawdown_locked: bool = False

    breach: str = ""
    settlements: dict | None = None

    def observe(self, day, equity, capital, risk, stamp=None):
        if day < self.day:
            raise ValueError("Stale equity observation")
        if day != self.day:
            self.day = day
            self.baseline = self.day_basis = max(capital, equity)
            self.daily_locked = False
        if equity >= self.peak:
            self.peak = self.peak_basis = equity
        if equity == self.baseline:
            self.day_basis = equity

        def loss(level, basis):
            deficit = max(0., level - equity)
            return 100 * deficit / basis if basis > 0 else (100. if deficit else 0.)

        daily = loss(self.baseline, self.day_basis)
        total = loss(self.peak, self.peak_basis)
        self.daily_locked |= daily >= risk.daily_loss_limit_pct
        if not self.drawdown_locked and total >= risk.max_drawdown_pct:
            self.breach = f"{total:.2f}% against {risk.max_drawdown_pct:.2f}% at {(stamp or datetime.now(timezone.utc)).isoformat()}"
        self.drawdown_locked |= total >= risk.max_drawdown_pct
        return daily, total


def reconcile(conn, mode, guard, account, deals, day, risk):
    checkpoint = conn.execute("SELECT * FROM drawdown_checkpoint WHERE mode=?", (mode,)).fetchone()
    entries = []
    tickets = {}
    for deal in deals:
        previous = tickets.setdefault(deal.ticket, deal)
        if previous != deal:
            raise ValueError("Conflicting broker deal ticket")
    deals = list(tickets.values())
    totals = dict(deposits=0., withdrawals=0., credits=0., bonuses=0., trading=0.,
                  commissions=0., swaps=0., fees=0., other=0.)
    digest = hashlib.sha256()
    count = checkpoint["deal_count"] if checkpoint else 0
    if count > len(deals):
        raise ValueError("Broker history is incomplete")
    for index, d in enumerate(sorted(deals, key=lambda d: (d.time, d.ticket))):
        if d.ticket <= 0 or d.type not in range(18) or d.type in (5, 13, 14):
            raise ValueError("Ambiguous broker deal history")
        amount = math.fsum((d.profit, d.commission, d.swap, d.fee))
        if not math.isfinite(amount):
            raise ValueError("Invalid settlement")
        category = {0: "trading", 1: "trading", 2: "deposits" if d.profit >= 0 else "withdrawals",
                    3: "credits", 6: "bonuses", 7: "commissions", 8: "commissions",
                    9: "commissions", 10: "commissions", 11: "commissions"}.get(d.type, "other")
        totals[category] += d.profit
        totals["commissions"] += d.commission
        totals["swaps"] += d.swap
        totals["fees"] += d.fee
        flow = d.profit if d.type in (2, 3, 6) else 0.
        digest.update(repr((d.ticket, d.time.timestamp(), d.type, amount, flow)).encode())
        if index + 1 == count and digest.hexdigest() != checkpoint["digest"]:
            raise ValueError("Previously reconciled deal history changed")
        if index >= count:
            entries.append((d.time, amount, flow))

    totals["net_external"] = math.fsum(totals[k] for k in ("deposits", "withdrawals", "credits", "bonuses"))
    totals["net_realized"] = math.fsum(totals[k] for k in ("trading", "commissions", "swaps", "fees", "other"))
    capital = account.balance + account.credit
    if not math.isfinite(capital):
        raise ValueError("Invalid account capital")
    opening = capital - math.fsum(amount for _, amount, _ in entries)
    if checkpoint:
        if not math.isclose(opening, checkpoint["capital"], abs_tol=1e-6, rel_tol=1e-12):
            raise ValueError("Broker balance and settlements disagree")
        levels = Levels(guard["day"], guard["baseline"], guard["peak"], checkpoint["day_basis"],
                        checkpoint["peak_basis"], bool(guard["daily_locked"]), bool(guard["drawdown_locked"]))
    else:
        levels = Levels("", opening, opening, opening, opening)

    # Legacy snapshots record floating equity that closed deals alone cannot reconstruct.
    observations = []
    if not checkpoint and guard["day"]:
        for row in conn.execute("SELECT captured_at, equity, balance FROM account_snapshots WHERE mode=?", (mode,)):
            stamp = datetime.fromisoformat(row[0].replace("Z", "+00:00"))
            observations.append((stamp.replace(tzinfo=stamp.tzinfo or timezone.utc), row[1], row[2]))
    events = [(stamp, 0, amount, flow) for stamp, amount, flow in entries]
    events.extend((stamp, 1, equity, balance) for stamp, equity, balance in observations)
    running = raw_peak = opening
    pure_funding = bool(entries) and abs(opening) < 1e-6 and all(d.type in (2, 3, 5, 6) for d in deals)
    matched = abs(opening) < 1e-6 and all(d.type in (0, 1, 2) for d in deals)
    prior_snapshot = None
    withdrawal = 0.
    first_raw_breach = None
    for stamp, observation, amount, flow in sorted(events, key=lambda e: (e[0], e[1])):
        event_day = stamp.date().isoformat()
        if observation:
            matched &= math.isclose(flow, running, abs_tol=1e-6)
            pure_funding &= math.isclose(amount, running, abs_tol=1e-6)
            if raw_peak > 0 and 100 * (raw_peak - amount) >= risk.max_drawdown_pct * raw_peak:
                if first_raw_breach is None:
                    first_raw_breach = (prior_snapshot is not None and withdrawal < 0
                                        and math.isclose(prior_snapshot + withdrawal, amount, abs_tol=.005))
            prior_snapshot, withdrawal = amount, 0.
            levels.observe(event_day, amount, running, risk, stamp)
            raw_peak = max(raw_peak, amount)
            continue
        if levels.day != event_day:
            levels.observe(event_day, running, running, risk, stamp)
        if amount != flow or flow > 0:
            prior_snapshot = None
        withdrawal += flow
        at_peak = running == levels.peak
        at_baseline = running == levels.baseline
        running += amount
        levels.baseline += flow
        levels.peak += flow
        raw_peak = max(raw_peak, running)
        # Funding alone says nothing about the value of open positions.
        if amount != flow:
            levels.observe(event_day, running, running, risk, stamp)
        if flow and at_peak and not observations and (not checkpoint or not checkpoint["total_pct"]):
            levels.peak_basis = levels.peak
        if flow and at_baseline and not observations and (not checkpoint or not checkpoint["daily_pct"]):
            levels.day_basis = levels.baseline

    if not checkpoint and guard["day"]:
        proven = ((pure_funding or (matched and first_raw_breach)) and math.isclose(raw_peak, guard["peak"], abs_tol=1e-6)
                  and any(flow < 0 for _, _, flow in entries))
        if not proven:
            levels.peak += max(0., guard["peak"] - raw_peak)
            levels.peak_basis = max(levels.peak_basis, levels.peak)
            levels.drawdown_locked |= bool(guard["drawdown_locked"])
            if guard["day"] == day:
                levels.daily_locked |= bool(guard["daily_locked"])
                if not entries and not observations:
                    levels.day = day
                    levels.baseline = levels.day_basis = guard["baseline"]
    levels.settlements = totals
    result = levels.observe(day, account.equity, capital, risk)
    if levels.drawdown_locked:
        if levels.breach and not guard["drawdown_locked"]:
            conn.execute("""INSERT INTO risk_events(event_type,severity,message,action_taken)
                            VALUES ('DRAWDOWN_ACTIVATED','CRITICAL',?,'BLOCK_NEW_ENTRIES')""",
                         (levels.breach,))
        else:
            activation = conn.execute("""SELECT message FROM risk_events WHERE event_type='DRAWDOWN_ACTIVATED'
                                         ORDER BY id DESC LIMIT 1""").fetchone()
            levels.breach = activation[0] if activation else "legacy breach pending verification"
    if not checkpoint and guard["drawdown_locked"] and not levels.drawdown_locked:
        conn.execute("""INSERT INTO risk_events(event_type,severity,message,action_taken)
                        VALUES ('MAX_DRAWDOWN_RECONCILED','INFO',?,'RELEASE_LOCK')""",
                     (f"{mode} {account.server}/{account.login} {account.currency}: "
                      f"funding history reconciled, drawdown {result[1]:.2f}%",))
    conn.execute("UPDATE account_guard SET day=?,baseline=?,peak=?,daily_locked=?,drawdown_locked=? WHERE mode=?",
                 (day, levels.baseline, levels.peak, levels.daily_locked, levels.drawdown_locked, mode))
    conn.execute("INSERT OR REPLACE INTO drawdown_checkpoint VALUES (?,?,?,?,?,?,?,?)",
                 (mode, len(deals), digest.hexdigest(), capital, levels.peak_basis, levels.day_basis, *result))
    return levels, result
