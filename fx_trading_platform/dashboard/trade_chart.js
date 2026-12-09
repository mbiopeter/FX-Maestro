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
    ["position", "Long / short", "#50d49a"],
    ["zones", "ICT / SMC zones", "#73a9e2"],
    ["structure", "Support / resistance", "#ff2e93"],
    ["trend", "Trend / EMAs", "#ad9ad4"],
    ["volume", "Volume", "#87929d"],
];

function appearance(dark) {
    return {
        layout: {
            background: { type: "solid", color: dark ? "#101215" : "#ffffff" },
            textColor: dark ? "#b6bec8" : "#394554",
            fontFamily: "Consolas, monospace",
            attributionLogo: true,
        },
        grid: {
            vertLines: { color: dark ? "#252a31" : "#e8edf2" },
            horzLines: { color: dark ? "#252a31" : "#e8edf2" },
        },
    };
}

function candleColors(dark) {
    const upColor = dark ? "#50d49a" : "#16724e";
    const downColor = dark ? "#ff6b76" : "#b42337";
    return { upColor, wickUpColor: upColor, downColor, wickDownColor: downColor };
}

const lightOverlayColors = new Map([
    ["#50d49a", "#16724e"], ["#ff6b76", "#b42337"], ["#ff2e93", "#a2125a"],
    ["#73a9e2", "#245e91"], ["#ad9ad4", "#664d93"],
]);

function overlayColor(color, dark) {
    return dark ? color : lightOverlayColors.get(color) ?? color;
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
            timeVisible: true, secondsVisible: false, rightOffset: 8,
            tickMarkFormatter: (time, type) => timeLabel[type]?.format(new Date(time * 1000)) ?? null,
        },
    });
    const candles = chart.addSeries(tv.CandlestickSeries, {
        ...candleColors(dark), borderVisible: false,
    });
    const state = { key, dark, chart, candles, bars: [], visibility: new Map(), clearLayers: [], generation: 0 };
    const onChange = event => updateAppearance(state, event.matches, tv);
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
    if (!previous.length && bars.length) state.chart.timeScale().setVisibleLogicalRange({ from: 0, to: bars.length + 8 });
}

function showRecent(state) {
    if (!state.bars.length) return;
    const end = state.bars.length - 1;
    state.chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, end - 104), to: end + 9 });
}

function positionPrimitive(chart, candles, position) {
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
                        [position.target, "rgba(80,212,154,.16)", "rgba(80,212,154,.65)"],
                        [position.stop, "rgba(255,107,118,.15)", "rgba(255,107,118,.65)"],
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
            const band = chart.addSeries(tv.BaselineSeries, {
                baseValue: { type: "price", price: zone.bottom },
                topFillColor1: zone.fill, topFillColor2: zone.fill, topLineColor: zone.fill, lineWidth: 1,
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
        const primitive = positionPrimitive(chart, candles, data.position);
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
        volume.setData(data.volumes);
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
    const signature = [...available].sort().join();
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
        toggle.style.setProperty("--layer-color", color);
        toggle.setAttribute("aria-pressed", String(state.visibility.get(name) !== false));
        toggles.set(name, toggle);
    }
    button("Reset layers", () => {
        state.visibility.clear();
        toggles.forEach(toggle => toggle.setAttribute("aria-pressed", "true"));
        syncLayers(state, state.data, tv);
    });
    button("Fit history", () => state.chart.timeScale().fitContent());
    button("Recent", () => showRecent(state));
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
