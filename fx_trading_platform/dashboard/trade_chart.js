// TradingView Lightweight Charts receives only local MT5 and SQLite data.
const viewports = new WeakMap();

export default function render({ parentElement, data }) {
    const node = parentElement.querySelector(".price-chart");
    const tv = window.LightweightCharts;
    if (!node || !data || !tv) return;
    node.style.height = `${data.height}px`;
    const dark = data.dark;
    const chart = tv.createChart(node, {
        autoSize: true,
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
        timeScale: { timeVisible: true, secondsVisible: false, rightOffset: 6 },
    });

    for (const zone of data.zones) {
        if (data.candles.length < 2) break;
        const band = chart.addSeries(tv.BaselineSeries, {
            baseValue: { type: "price", price: zone.bottom },
            topFillColor1: zone.fill, topFillColor2: zone.fill,
            topLineColor: zone.fill, lineWidth: 1,
            lastValueVisible: false, priceLineVisible: false,
        });
        band.setData([
            { time: data.candles[0].time, value: zone.top },
            { time: data.candles.at(-1).time, value: zone.top },
        ]);
    }
    const candles = chart.addSeries(tv.CandlestickSeries, {
        upColor: "#50d49a", wickUpColor: "#50d49a",
        downColor: "#ff6b76", wickDownColor: "#ff6b76", borderVisible: false,
        priceFormat: { type: "price", precision: data.precision, minMove: 10 ** -data.precision },
    });
    candles.setData(data.candles);
    if (data.volumes.length) {
        const volume = chart.addSeries(tv.HistogramSeries, {
            priceFormat: { type: "volume" }, priceScaleId: "",
            priceLineVisible: false, lastValueVisible: false,
        });
        volume.priceScale().applyOptions({ scaleMargins: { top: .84, bottom: 0 } });
        volume.setData(data.volumes);
    }
    for (const ema of data.emas) {
        const series = chart.addSeries(tv.LineSeries, {
            title: ema.title, color: ema.color, lineWidth: 1, priceLineVisible: false,
        });
        series.setData(ema.points);
    }
    for (const level of data.levels) {
        candles.createPriceLine({ ...level, lineStyle: tv.LineStyle.Dashed, lineWidth: 1 });
    }
    if (data.markers.length) tv.createSeriesMarkers(candles, data.markers);

    const timeScale = chart.timeScale();
    const previous = viewports.get(parentElement);
    if (previous?.range) timeScale.setVisibleRange(previous.range);
    else if (data.candles.length > 105) {
        timeScale.setVisibleLogicalRange({ from: data.candles.length - 105, to: data.candles.length + 5 });
    } else {
        timeScale.fitContent();
    }
    return () => {
        const logical = timeScale.getVisibleLogicalRange();
        const range = logical && logical.to < data.candles.length - 2 ? timeScale.getVisibleRange() : null;
        viewports.set(parentElement, { range });
        chart.remove();
    };
}
