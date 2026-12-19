"""Broker-wide relative performance from volatility-normalised closed returns."""

from collections import defaultdict
from datetime import timedelta

import numpy as np

from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.strategies.market import normalized_return


def _ranks(observations, min_peers):
    peers = defaultdict(set)
    for base, quote, _, _ in observations:
        peers[base].add(quote)
        peers[quote].add(base)
    eligible = {currency for currency, values in peers.items() if len(values) >= min_peers}
    if len(eligible) < 3:
        return {}
    # Use the largest connected market so disconnected currencies share no arbitrary baseline.
    remaining = set(peers)
    components = []
    while remaining:
        reachable = {min(remaining)}
        frontier = list(reachable)
        for currency in frontier:
            neighbours = peers[currency] - reachable
            reachable.update(neighbours)
            frontier.extend(sorted(neighbours))
        remaining.difference_update(reachable)
        components.append(reachable)
    market = max(components, key=lambda component: (len(component & eligible), len(component), sorted(component)))
    currencies = sorted(market)
    indices = {currency: i for i, currency in enumerate(currencies)}
    edges, values = [], []
    for base, quote, current, previous in observations:
        if base in market and quote in market:
            edge = np.zeros(len(currencies))
            edge[indices[base]], edge[indices[quote]] = 1, -1
            edges.append(edge)
            values.append((current, previous))
    scores = np.linalg.lstsq(np.asarray(edges), np.asarray(values), rcond=None)[0]
    return {currency: tuple(float(value) for value in scores[i])
            for i, currency in enumerate(currencies) if currency in eligible}


def market_strength(mapped, frames, as_of, rules):
    output = defaultdict(dict)
    for label, timeframe, horizons in (
        ("intraday", "H1", rules.strength_intraday), ("position", "D1", rules.strength_position),
    ):
        rows = {}
        interval = timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
        for symbol, item in mapped.items():
            definition = item.definition
            if definition.is_metal:
                continue
            frame = frames.get(symbol, {}).get(timeframe)
            if frame is None or not interval <= as_of - frame.timestamp.iloc[-1] < interval * 2:
                continue
            base, quote = definition.base_currency, definition.quote_currency
            current = [normalized_return(frame.close, period) for period in horizons]
            previous = [normalized_return(frame.close, period, offset=1) for period in horizons]
            if None in current or None in previous:
                continue
            # Reciprocal listings represent the same peer and get one vote.
            row = (base, quote, sum(current) / len(current), sum(previous) / len(previous))
            rows.setdefault(tuple(sorted((base, quote))), row)
        ranks = _ranks(rows.values(), rules.strength_min_peers)
        if len(ranks) < 3:
            continue
        ordered = sorted(ranks, key=lambda currency: (-ranks[currency][0], currency))
        band = max(1, len(ordered) // 3)
        strong, weak = set(ordered[:band]), set(ordered[-band:])
        for symbol, item in mapped.items():
            base, quote = item.definition.base_currency, item.definition.quote_currency
            if item.definition.is_metal:
                # Metal/USD returns are already relative. Require independent USD breadth
                # in the opposite direction without adding the dollar move twice.
                metal = frames.get(base + "USD", {}).get(timeframe)
                if (metal is None or "USD" not in ranks or quote not in ranks
                        or not interval <= as_of - metal.timestamp.iloc[-1] < 2 * interval):
                    continue
                gaps = []
                for offset in (0, 1):
                    returns = [normalized_return(metal.close, period, offset) for period in horizons]
                    if None in returns:
                        break
                    gaps.append(sum(returns)/len(returns) + ranks["USD"][offset] - ranks[quote][offset])
                if len(gaps) == 2:
                    direction = int("USD" in weak and gaps[0] > 0) - int("USD" in strong and gaps[0] < 0)
                    output[symbol][label] = dict(gap=gaps[0], previous_gap=gaps[1], direction=direction)
                continue
            if base not in ranks or quote not in ranks:
                continue
            direction = int(base in strong and quote in weak) - int(quote in strong and base in weak)
            output[symbol][label] = {
                "gap": ranks[base][0] - ranks[quote][0],
                "previous_gap": ranks[base][1] - ranks[quote][1],
                "direction": direction,
                "base_rank": ordered.index(base) + 1, "quote_rank": ordered.index(quote) + 1,
            }
    return dict(output)
