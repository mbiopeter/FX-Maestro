// TradingView Lightweight Charts receives only local MT5 and SQLite data.
const chartState = Symbol.for("fx.chartState");
const nairobiFormat = (options) => new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Nairobi", ...options,
});
const timeLabel = [
    nairobiFormat({ year: "numeric" }),
    nairobiFormat({ month: "short" }),
    nairobiFormat({ day: "numeric" }),
    nairobiFormat({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" }),
    nairobiFormat({ hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" }),
];
const crosshairTime = nairobiFormat({
    day: "numeric", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const layerOrder = [
    ["position", "Long / short", terminalPalettes.dark.mint],
    ["zones", "ICT / SMC zones", terminalPalettes.dark.cyan],
    ["structure", "Support / resistance", terminalPalettes.dark.accent],
    ["trend", "Trend / EMAs", terminalPalettes.dark.sell],
    ["volume", "Volume", terminalPalettes.dark.muted],
];

function appearance(dark) {
    const p = terminalPalettes[dark ? "dark" : "light"];
    return {
        layout: { background: { type: "solid", color: p.panel }, textColor: p.ink,
                  fontFamily: terminalFont, attributionLogo: true },
        grid: { vertLines: { color: p.line }, horzLines: { color: p.line } },
        crosshair: { vertLine: { color: p.muted, labelBackgroundColor: p.header },
                     horzLine: { color: p.muted, labelBackgroundColor: p.header } },
    };
}

function candleColors(dark) {
    const p = terminalPalettes[dark ? "dark" : "light"];
    const upColor = p.mint, downColor = p.rose;
    return { upColor, wickUpColor: upColor, downColor, wickDownColor: downColor };
}

function overlayColor(color, dark) {
    const alias = terminalOverlayTokens[color];
    if (alias) return terminalPalettes[dark ? "dark" : "light"][alias[0]] + alias[1];
    const key = Object.keys(terminalPalettes.dark).find(key => terminalPalettes.dark[key] === color);
    return key ? terminalPalettes[dark ? "dark" : "light"][key] : color;
}

function createState(node, tv, key, fallbackDark) {
    node.replaceChildren();
    const preference = window.matchMedia?.("(prefers-color-scheme: dark)");
    const dark = preference?.matches ?? fallbackDark;
    const chart = tv.createChart(node, {
        autoSize: true,
        ...appearance(dark),
        localization: {
            timeFormatter: (time) => crosshairTime.format(new Date(time * 1000)) + " EAT",
        },
        timeScale: {
            // Start at the newest candle. Let the plot width determine how many bars fit.
            timeVisible: true, secondsVisible: false, barSpacing: 10, rightOffset: 5,
            tickMarkFormatter: (time, type) => timeLabel[type]?.format(new Date(time * 1000)) ?? null,
        },
    });
    const candles = chart.addSeries(tv.CandlestickSeries, {
        ...candleColors(dark), borderVisible: false,
    });
    const state = { key, dark, chart, candles, bars: [], visibility: new Map(), clearLayers: [], generation: 0 };
    const onChange = event => updateAppearance(state, state.selectedTheme ? state.selectedTheme === "dark" : event.matches, tv);
    preference?.addEventListener("change", onChange);
    state.dispose = () => {
        preference?.removeEventListener("change", onChange);
        chart.remove();
    };
    return state;
}

function updateAppearance(state, dark, tv) {
    if (state.dark === dark) return;
    state.dark = dark;
    state.chart.applyOptions(appearance(dark));
    state.candles.applyOptions(candleColors(dark));
    syncLayers(state, state.data, tv);
    setupLegend(state.legend, state, state.data, tv);
}

function syncCandles(state, bars) {
    const previous = state.bars;
    if (!bars.length) {
        state.candles.setData([]);
    } else if (!previous.length || bars.length < previous.length || bars.length > previous.length + 1 ||
        previous.slice(0, -1).some((bar, i) => JSON.stringify(bar) !== JSON.stringify(bars[i])) ||
        previous.at(-1).time !== bars[previous.length - 1].time) {
        state.candles.setData(bars);
    } else {
        for (const bar of bars.slice(previous.length - 1)) state.candles.update(bar);
    }
    state.bars = bars;
}

function positionPrimitive(chart, candles, position, dark) {
    const palette = terminalPalettes[dark ? "dark" : "light"];
    const start = position.start;
    const end = position.end;
    const prices = [position.entry, position.stop, position.target].filter(Number.isFinite);
    const view = {
        zOrder: () => "bottom",
        renderer: () => ({
            draw(target) {
                target.useMediaCoordinateSpace(({ context: ctx }) => {
                    const x1 = chart.timeScale().logicalToCoordinate(start);
                    const x2 = chart.timeScale().logicalToCoordinate(end);
                    const entryY = candles.priceToCoordinate(position.entry);
                    if (x1 === null || x2 === null || entryY === null) return;
                    for (const [price, fill, border] of [
                        [position.target, palette.mint + "29", palette.mint + "a6"],
                        [position.stop, palette.rose + "26", palette.rose + "a6"],
                    ]) {
                        if (!Number.isFinite(price)) continue;
                        const y = candles.priceToCoordinate(price);
                        if (y === null) continue;
                        const top = Math.min(entryY, y);
                        const height = Math.abs(entryY - y);
                        ctx.fillStyle = fill;
                        ctx.strokeStyle = border;
                        ctx.fillRect(x1, top, x2 - x1, height);
                        ctx.strokeRect(x1, top, x2 - x1, height);
                    }
                });
            },
        }),
    };
    return {
        paneViews: () => [view],
        autoscaleInfo(from, to) {
            if (from > end || to < start) return null;
            return { priceRange: { minValue: Math.min(...prices), maxValue: Math.max(...prices) } };
        },
    };
}

function syncLayers(state, data, tv) {
    const { chart, candles } = state;
    const visible = name => state.visibility.get(name) !== false;
    const signature = JSON.stringify([
        state.dark, data.zones, data.levels, data.position, data.markers, data.emas, data.volumes, [...state.visibility],
    ]);
    if (signature === state.signature) return;
    state.signature = signature;
    state.clearLayers.splice(0).forEach(remove => remove());

    if (visible("zones") && data.candles.length > 1) {
        for (const zone of data.zones) {
            const fill = overlayColor(zone.fill, state.dark);
            const band = chart.addSeries(tv.BaselineSeries, {
                baseValue: { type: "price", price: zone.bottom },
                topFillColor1: fill, topFillColor2: fill, topLineColor: fill, lineWidth: 1,
                lastValueVisible: false, priceLineVisible: false,
            });
            band.setSeriesOrder(0);
            band.setData([
                { time: data.zoneStart ?? data.candles[0].time, value: zone.top },
                { time: data.candles.at(-1).time, value: zone.top },
            ]);
            state.clearLayers.push(() => chart.removeSeries(band));
        }
    }
    if (visible("position") && data.position) {
        const primitive = positionPrimitive(chart, candles, data.position, state.dark);
        candles.attachPrimitive(primitive);
        state.clearLayers.push(() => candles.detachPrimitive(primitive));
    }
    if (visible("position") && data.markers.length) {
        const markers = tv.createSeriesMarkers(candles, data.markers.map(marker => ({
            ...marker, color: overlayColor(marker.color, state.dark),
        })));
        state.clearLayers.push(() => markers.detach());
    }
    if (visible("volume") && data.volumes.length) {
        const volume = chart.addSeries(tv.HistogramSeries, {
            priceFormat: { type: "volume" }, priceScaleId: "",
            priceLineVisible: false, lastValueVisible: false,
        });
        volume.priceScale().applyOptions({ scaleMargins: { top: .84, bottom: 0 } });
        volume.setData(data.volumes.map(bar => ({ ...bar, color: overlayColor(bar.color, state.dark) })));
        state.clearLayers.push(() => chart.removeSeries(volume));
    }
    if (visible("trend")) {
        for (const ema of data.emas) {
            const series = chart.addSeries(tv.LineSeries, {
                title: ema.title, color: overlayColor(ema.color, state.dark), lineWidth: 1, priceLineVisible: false,
            });
            series.setData(ema.points);
            state.clearLayers.push(() => chart.removeSeries(series));
        }
    }
    for (const { layer, ...level } of data.levels) {
        if (visible(layer ?? "structure")) {
            const line = candles.createPriceLine({
                ...level, color: overlayColor(level.color, state.dark), lineStyle: tv.LineStyle.Dashed, lineWidth: 1,
            });
            state.clearLayers.push(() => candles.removePriceLine(line));
        }
    }
}

function setupLegend(legend, state, data, tv) {
    if (!legend || !data.showLayers) return;
    const available = new Set(data.levels.map(level => level.layer ?? "structure"));
    if (data.position) available.add("position");
    if (data.zones.length) available.add("zones");
    if (data.emas.length) available.add("trend");
    if (data.volumes.length) available.add("volume");
    const signature = [state.dark, ...[...available].sort()].join();
    if (state.legend === legend && state.legendSignature === signature) return;
    state.legend = legend;
    state.legendSignature = signature;
    legend.hidden = false;
    legend.replaceChildren();
    const doc = legend.ownerDocument;
    function button(label, action) {
        const el = doc.createElement("button");
        el.type = "button";
        el.textContent = label;
        el.addEventListener("click", action);
        legend.append(el);
        return el;
    }
    const toggles = new Map();
    for (const [name, label, color] of layerOrder) {
        if (!available.has(name)) continue;
        const toggle = button(label, () => {
            const show = state.visibility.get(name) === false;
            state.visibility.set(name, show);
            toggle.setAttribute("aria-pressed", String(show));
            syncLayers(state, state.data, tv);
        });
        toggle.style.setProperty("--layer-color", overlayColor(color, state.dark));
        toggle.setAttribute("aria-pressed", String(state.visibility.get(name) !== false));
        toggles.set(name, toggle);
    }
    button("Reset layers", () => {
        state.visibility.clear();
        toggles.forEach(toggle => toggle.setAttribute("aria-pressed", "true"));
        syncLayers(state, state.data, tv);
    });
    button("Fit history", () => state.chart.timeScale().fitContent());
    button("Recent", () => state.chart.timeScale().resetTimeScale());
}

export default function render({ parentElement, data, key }) {
    const node = parentElement.querySelector(".price-chart");
    const tv = window.LightweightCharts;
    if (!node || !data || !tv) return;
    node.style.height = `var(--expanded-chart-height, ${data.height}px)`;
    let state = node[chartState];
    if (!state || state.key !== key) {
        state?.dispose();
        state = node[chartState] = createState(node, tv, key, data.dark ?? false);
    }
    const generation = ++state.generation;
    state.data = data;
    state.selectedTheme = data.theme;
    if (data.theme) updateAppearance(state, data.theme === "dark", tv);
    if (state.precision !== data.precision) {
        state.precision = data.precision;
        state.candles.applyOptions({
            priceFormat: { type: "price", precision: data.precision, minMove: 10 ** -data.precision },
        });
    }
    syncCandles(state, data.candles);
    syncLayers(state, data, tv);
    setupLegend(parentElement.querySelector(".chart-layers"), state, data, tv);
    return () => {
        // Streamlit also calls cleanup between data updates. Only remove a detached mount.
        setTimeout(() => {
            if (node.isConnected || node[chartState] !== state || state.generation !== generation) return;
            state.dispose();
            delete node[chartState];
        }, 0);
    };
}
