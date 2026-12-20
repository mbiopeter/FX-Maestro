"""Frozen v1, isolated from operational signals, account history and broker APIs."""
from datetime import datetime
from math import floor, isfinite
from statistics import mean, pstdev
from zoneinfo import ZoneInfo


def identify(snap):
    """Stage one. Emit frozen levels only from completed, consecutive M15 candles."""
    now = snap["at"]
    bars = snap["bars"]
    if len(bars) < 23 or not 0 <= now-bars[-1][0]-900 < 900:
        return
    if any(b[0]-a[0] != 900 for a, b in zip(bars, bars[1:])):
        return
    if any(not all(map(isfinite, bar)) or not 0 < bar[3] <= min(bar[1], bar[4])
           <= max(bar[1], bar[4]) <= bar[2] for bar in bars):
        return
    stamp, op, high, low, close = zip(*bars)
    end = stamp[-1]+900
    previous, price = close[-2:]
    widths = [h-l for h, l in zip(high, low)]
    vol = mean(widths[-21:-1])
    if vol <= 0:
        return
    avg, old = mean(close[-20:]), mean(close[-21:-1])
    dev, prior_dev = pstdev(close[-20:]), pstdev(close[-21:-1])
    line = close[0]
    gain = loss = 0.
    for a, b in zip(close, close[1:]):
        prior_line, line = line, line+(b-line)*2/21
        old_rsi = 100*gain/(gain+loss) if gain+loss else 50.
        gain, loss = (13*gain+max(0, b-a))/14, (13*loss+max(0, a-b))/14
    rsi = 100*gain/(gain+loss) if gain+loss else 50.
    for side in (1, -1):
        good, bad = (high, low) if side > 0 else (low, high)
        far = lambda n: side*max(side*v for v in good[-n-1:-1])
        back = lambda n: side*min(side*v for v in bad[-n-1:-1])
        default = side*min(side*v for v in bad[-6:])
        impulse = side*(price-close[-4])/vol
        run = all(side*(b-a) > 0 for a, b in zip(close[-4:-1], close[-3:]))
        trend = side*(previous-close[-21]) > 0
        phase = ("exhausted" if run and impulse > 2 else "correction" if trend and impulse < 0
                 else "continuation" if trend else "emerging")

        def setup(name, kind="trend", invalid=default, target=None, level=None, key=end):
            stop = invalid-side*.15*vol
            return dict(name=name, side=side, kind=kind, key=str(key), anchor=price,
                        invalid=invalid, stop=stop, goal=target if target is not None else price+3*(price-stop),
                        level=level, expiry=end+900, end=end, phase=phase, expansion=widths[-1]/vol,
                        volatility=vol, impulse=impulse)

        if side*(price-line) > 0 >= side*(previous-prior_line) and side*(line-prior_line) > 0:
            yield setup("ma_trend")
        if side*(price-close[-13]) > vol and side*(previous-close[-14]) <= mean(widths[-22:-2]):
            yield setup("time_series_momentum")
        if snap["rank"] == side and side*snap["gap"] > 0 and side*(price-op[-1]) > 0:
            yield setup("currency_momentum")
        top, base = far(20), back(20)
        if trend and top != base and .382 <= (top-price)/(top-base) <= .618:
            yield setup("fibonacci_trend", invalid=base, target=top)
        if side*(price-top) > 0:
            yield setup("donchian_turtle", "break", bad[-1], level=top)
        if max(widths[-5:-1]) < vol and side*(price-far(12)) > 0:
            yield setup("compression", "break", back(12), level=far(12))
        for zone in ("Europe/London", "America/New_York"):
            local = datetime.fromtimestamp(end, ZoneInfo(zone))
            start = local.replace(hour=8, minute=0, second=0, microsecond=0).timestamp()
            if local.weekday() < 5 and 900 < end-start <= 7200 and start in stamp:
                i = stamp.index(start)
                if side*(price-good[i]) > 0 >= side*(previous-good[i]):
                    yield setup("opening_range", "break", bad[-1], good[i]+side*widths[i], good[i], start)
        if side*(previous-old) < -2*prior_dev and abs(price-avg) < 2*dev:
            yield setup("mean_reversion", "fade", target=avg)
        if side*(old_rsi-50) <= -18 < side*(rsi-50):
            yield setup("rsi_reversion", "fade", target=avg)


def production(snap):
    p = snap.get("native")
    if p:
        yield dict(p, kind="native", phase="native", end=snap["at"], level=None)


def confirm(event, snap, policy):
    """Stage two. Expired and invalidated are terminal even when prices subsequently recover."""
    d = event["side"]
    quote, price = (snap["bid"], snap["ask"]) if d > 0 else (snap["ask"], snap["bid"])
    room = d*(event["goal"]-price)
    original = d*(event["goal"]-event["anchor"])
    if snap["at"] >= event["expiry"]:
        return "expired"
    if original <= 0 or room <= 0 or d*(quote-event["invalid"]) <= 0:
        return "breach"
    if snap["blackout"]:
        return "blackout"
    if policy == "location":
        if room < original/2:
            return "late"
        if snap["macro"] == -d or event["phase"] == "exhausted":
            return "contradiction"
        if event["name"] == "currency_momentum" and (snap["rank"] != d or d*snap["gap"] <= 0):
            return "rank_lost"
        if event["kind"] == "trend":
            if d*(price-event["anchor"]) > 0:
                return "developing"
        else:
            at, close = snap["five"]
            if not event["end"] < at <= snap["at"] or snap["at"]-at >= 300:
                return "developing"
            if event["kind"] == "break" and d*(close-event["level"]) <= 0:
                return "failed_break"
            if event["kind"] == "fade" and d*(close-event["anchor"]) <= 0:
                return "developing"
    return "ready"


def feasibility(event, snap):
    """Stage three. A cost and contract proxy, never an order approval."""
    side = event["side"]
    step, point, value, lot, minimum, maximum, distance, mode = snap["contract"]
    if not all(isfinite(x) and x > 0 for x in (step, point, value, lot, minimum, maximum)):
        return {}, "contract"
    if mode not in (4, 1 if side > 0 else 2):
        return {}, "side"
    spread = snap["ask"]-snap["bid"]
    if not 0 < snap["bid"] < snap["ask"] or not isfinite(spread):
        return {}, "quote"
    slip, fee = 2*point, 7*step/value
    entry = (snap["ask"] if side > 0 else snap["bid"])+side*slip
    stop, target = (side*floor(side*event[k]/step+1e-8)*step for k in ("stop", "goal"))
    room = side*(target-entry)
    risk = side*(entry-stop)+fee+slip
    cost = spread+fee+2*slip
    levels = dict(entry=entry, stop=stop, target=target, room=room, risk=risk, cost=cost,
                  slip=slip, fee=fee, invalid_distance=side*(entry-event["invalid"]))
    if risk <= cost+distance*point or room <= distance*point:
        return levels, "distance"
    levels["rr"] = (room-fee-slip)/risk
    levels["lots"] = lot*floor(min(maximum, 50*step/(risk*value))/lot)
    if levels["lots"] < minimum:
        return levels, "volume"
    if spread > .2*event["volatility"] or room < 4*cost:
        return levels, "cost"
    if event["kind"] == "native" and levels["rr"] < event["floor"]:
        return levels, "native_floor"
    return levels, None
