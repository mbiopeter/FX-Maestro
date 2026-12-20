"""Context v2. Closed-bar evidence and a single hypothetical opportunity selector."""
from math import isfinite
from statistics import mean, median

from fx_trading_platform.backtesting.opportunities import confirm, feasibility, identify


def swings(values, direction):
    """A pivot at i first exists at the close of i+2."""
    return [(i, values[i]) for i in range(2, len(values)-2)
            if all(direction*(values[i]-values[j]) > 0 for j in (i-2, i-1, i+1, i+2))]


def describe(snap):
    bars = snap["bars"]
    if (len(bars) < 23 or not 0 <= snap["at"]-bars[-1][0]-900 < 900
            or any(b[0]-a[0] != 900 for a,b in zip(bars,bars[1:]))
            or any(not all(map(isfinite, b)) or not 0 < b[3] <= min(b[1],b[4])
                   <= max(b[1],b[4]) <= b[2] for b in bars)):
        return None
    times, _, highs, lows, closes = zip(*bars)
    price = closes[-1]
    # Prior levels must already have been knowable before the trigger bar.
    peaks, troughs = swings(highs[:-1], 1), swings(lows[:-1], -1)
    widths = [h-l for h,l in zip(highs,lows)]
    normal = mean(widths[-20:-4])
    recent = mean(widths[-4:])
    ratio = recent/normal if normal else 0.
    inactive = median(widths[-4:]) <= 2*(snap["ask"]-snap["bid"])
    squeeze = max(highs[-4:])-min(lows[-4:]) < max(highs[-8:-4])-min(lows[-8:-4])
    volatility = ("inactive" if inactive else "compression" if ratio < .6 and squeeze
                  else "expansion" if ratio > 1.5 else "ordinary")
    changes = [b-a for a,b in zip(closes[-13:-1], closes[-12:])]
    length = sum(map(abs, changes))
    efficiency = sum(changes)/length if length else 0.
    high = peaks[-1][1] if peaks else max(highs[-21:-1])
    low = troughs[-1][1] if troughs else min(lows[-21:-1])
    up = down = False
    if min(len(peaks),len(troughs)) >= 2:
        up = peaks[-1][1] > peaks[-2][1] and troughs[-1][1] > troughs[-2][1]
        down = peaks[-1][1] < peaks[-2][1] and troughs[-1][1] < troughs[-2][1]
    progression = int(up)-int(down)
    ceiling, floor = max(highs[-21:-1]), min(lows[-21:-1])
    middle = mean(closes[-21:-1])
    deviations = [x-middle for x in closes[-21:-1] if x != middle]
    crosses = sum(a*b < 0 for a,b in zip(deviations,deviations[1:]))
    sweep = (1 if lows[-1] < low < price else 0) - (1 if highs[-1] > high > price else 0)
    # A wick alone cannot establish a reversal.
    broken = (1 if price > high >= closes[-2] else 0) - (1 if price < low <= closes[-2] else 0)
    structural = bool(peaks and troughs and high > low)
    reversal = structural and progression and broken == -progression
    side = broken or progression or (1 if efficiency > 0 else -1 if efficiency < 0 else 0)
    persistence = sum(side*x > 0 for x in changes[-6:])/6
    start = (troughs if side > 0 else peaks)
    index = start[-1][0] if start else len(bars)-13
    extreme = max(highs[index:]) if side > 0 else min(lows[index:])
    origin = lows[index] if side > 0 else highs[index]
    leg = abs(extreme-origin)
    depth = abs(extreme-price)/leg if leg else 0.
    exhausted = (normal > 0 and side*(closes[-2]-closes[-8]) >= 2*normal and
                 ((highs[-1] > max(highs[-7:-1]) and price < max(highs[-7:-1])) if side > 0
                  else (lows[-1] < min(lows[-7:-1]) and price > min(lows[-7:-1]))))
    intact = bool(progression and structural and (price > low if up else price < high))
    if inactive or not normal:
        phase = "inactive"
    elif reversal:
        phase = "structural_reversal"
    elif exhausted:
        phase = "exhausted"
    elif broken:
        phase = "established" if progression == side else "emerging"
    elif volatility == "compression":
        phase = "compression"
    elif intact and side*(price-closes[-4]) < 0 and 0 < depth <= 2/3:
        phase = "correction"
    elif intact and side*efficiency > 0 and persistence >= .5:
        phase = "established"
    elif not progression and crosses >= 2 and floor < price < ceiling:
        phase = "equilibrium"
    elif not progression and side*efficiency > 0 and persistence >= 2/3:
        phase = "emerging"
    else:
        phase = "unresolved"
    return dict(phase=phase, direction=side, progression=progression, sweep=sweep, broken=broken,
                efficiency=efficiency, persistence=persistence, age=len(bars)-1-index, depth=depth,
                displacement=leg/normal if normal else None, volatility=volatility, expansion=ratio,
                high=high, low=low, ceiling=ceiling, floor=floor, crossings=crosses, intact=intact,
                peaks=[(times[i+2]+900,v) for i,v in peaks], troughs=[(times[i+2]+900,v) for i,v in troughs])


def macro_state(snap, side):
    value = snap["macro"]
    if value is None:
        return "unavailable"
    if value not in (-1,0,1) or snap["blackout"]:
        return "uncertain"
    return "neutral" if not value else "directional" if value == side else "contradictory"


EXPECT = {
    "acceptance": "Hold beyond the boundary and progress toward the measured objective",
    "reversal": "Defend the broken opposing swing and establish a new directional leg",
    "correction": "Hold the protected swing and revisit the prior extreme",
    "continuation": "Extend the directional leg before violating its origin",
    "deviation": "Return toward the frozen mean without losing the range edge",
}


def mechanism(event, ctx, snap):
    phase, side = ctx["phase"], event["side"]
    if phase in ("inactive","exhausted","unresolved","compression"):
        return None
    if event["kind"] == "fade":
        _, _, h, l, _ = snap["bars"][-1]
        span = ctx["ceiling"]-ctx["floor"]
        edge = l <= ctx["floor"]+.25*span if side > 0 else h >= ctx["ceiling"]-.25*span
        return "deviation" if phase == "equilibrium" and edge else None
    if side != ctx["direction"]:
        return None
    if phase == "structural_reversal":
        return "reversal" if event["kind"] == "break" or event["name"] == "ma_trend" else None
    if event["kind"] == "break":
        return "acceptance" if phase in ("emerging","established") else None
    if phase == "correction":
        return "correction" if event["name"] in ("fibonacci_trend","ma_trend") else None
    if phase in ("emerging","established") and event["name"] != "fibonacci_trend":
        if event["name"] == "currency_momentum" and snap["rank"] != side:
            return None
        return "continuation"
    return None


def thesis(event, snap, ctx, frozen=None):
    side = event["side"]
    why = mechanism(event, ctx, snap)
    levels, veto = feasibility(event, snap)
    price = levels.get("entry", snap["ask"] if side > 0 else snap["bid"])
    walls = ctx["peaks"] if side > 0 else ctx["troughs"]
    ahead = [v for _,v in walls if side*(v-event["anchor"]) > 0]
    limit = min([event["goal"], *ahead], key=lambda v: side*v)
    if frozen:
        limit = min(limit, frozen["limit"], key=lambda v: side*v)
    room = side*(limit-price)
    initial = side*((frozen or {"limit":limit})["limit"]-event["anchor"])
    fraction = room/initial if initial > 0 else 0.
    burden = levels.get("cost")
    state = confirm(event, snap, "essential")
    reason = None
    if state != "ready":
        reason = state
    elif not why or (frozen and frozen["mechanism"] != why):
        reason = "unsupported_phase"
    elif event["kind"] == "break" and side*(snap["bid"]-event["level"]) <= 0:
        reason = "lost_boundary"
    elif fraction < .5:
        reason = "late"
    elif veto or not burden:
        reason = veto or "cost"
    elif room < 4*burden:
        reason = "obstacle"
    return dict(mechanism=why, expected=EXPECT.get(why), phase=ctx["phase"], side=side,
                macro=macro_state(snap,side), trigger=event["name"], invalidate=event["invalid"],
                objective=event["goal"], limit=limit, available=room, fraction=fraction,
                net_room=room-levels["fee"]-levels["slip"] if burden else None,
                cover=room/burden if burden else None, levels=levels, reason=reason)


SPECIALIST = {"acceptance": "opening_range", "reversal": "donchian_turtle",
              "correction": "fibonacci_trend", "deviation": "mean_reversion"}


def select(snap, ctx):
    """Choose a representative per behavior without counting sibling signals."""
    choices = [(e, thesis(e, snap, ctx)) for e in identify(snap)]
    def priority(pair):
        event, idea = pair
        specialist = SPECIALIST.get(idea["mechanism"]) == event["name"]
        return not specialist, -(idea["cover"] or 0.), event["name"]
    seen = set()
    for event, idea in sorted(choices, key=priority):
        key = (event["side"], idea["mechanism"])
        if not idea["reason"]:
            if key in seen:
                idea["reason"] = "shared_mechanism"
            else:
                seen.add(key)
        yield event, idea
