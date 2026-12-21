import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const tokens = JSON.parse(await readFile(new URL("../dashboard/design_tokens.json", import.meta.url), "utf8"));
const rawSource = await readFile(new URL("../dashboard/trade_chart.js", import.meta.url));
const source = Buffer.from(`const terminalPalettes = ${JSON.stringify(tokens.palettes)}; const terminalFont = ${JSON.stringify(tokens.font)}; const terminalOverlayTokens = ${JSON.stringify(tokens.overlayTokens)};\n${rawSource}`);
const { default: render } = await import(`data:text/javascript;base64,${source.toString("base64")}`);

test("live refresh updates one canvas and only unmount disposes it", async () => {
    let mounts = 0;
    let disposals = 0;
    const updates = [];
    const node = { style: {}, isConnected: true, replaceChildren() {} };
    const scope = { querySelector: selector => selector === ".price-chart" ? node : null };
    globalThis.window = { LightweightCharts: {
        createChart() {
            mounts++;
            return {
                addSeries: () => ({
                    applyOptions() {}, setData() {}, update: bar => updates.push(bar),
                }),
                timeScale: () => ({ setVisibleLogicalRange() {} }),
                remove: () => disposals++,
            };
        },
    } };
    const bar = { time: 60, open: 1.1, high: 1.2, low: 1.1, close: 1.15 };
    const data = { candles: [bar], precision: 5, height: 420, dark: true,
        markers: [], levels: [], zones: [], emas: [], volumes: [] };
    const firstCleanup = render({ parentElement: scope, data, key: "market" });
    firstCleanup();
    await new Promise(resolve => setTimeout(resolve, 5));
    assert.equal(disposals, 0);
    const revised = { ...bar, close: 1.16 };
    const next = { ...bar, time: 120 };
    const cleanup = render({ parentElement: scope, key: "market", data: { ...data, candles: [revised, next] } });
    assert.equal(mounts, 1);
    assert.deepEqual(updates, [revised, next]);
    node.isConnected = false;
    cleanup();
    await new Promise(resolve => setTimeout(resolve, 5));
    assert.equal(disposals, 1);
});

test("the system appearance recolors the same chart and removes its listener on unmount", async () => {
    let listener;
    let mounts = 0;
    let disposals = 0;
    const layouts = [];
    const candleOptions = [];
    const node = { style: {}, isConnected: true, replaceChildren() {} };
    globalThis.window = {
        matchMedia(query) {
            assert.equal(query, "(prefers-color-scheme: dark)");
            return {
                matches: false,
                addEventListener(type, callback) {
                    assert.equal(type, "change");
                    listener = callback;
                },
                removeEventListener(type, callback) {
                    assert.equal(type, "change");
                    assert.equal(callback, listener);
                    listener = undefined;
                },
            };
        },
        LightweightCharts: {
            createChart(_, options) {
                mounts++;
                layouts.push(options.layout);
                return {
                    addSeries(_, colors) {
                        candleOptions.push(colors);
                        return { applyOptions: options => candleOptions.push(options), setData() {} };
                    },
                    applyOptions: options => layouts.push(options.layout),
                    remove: () => disposals++,
                };
            },
        },
    };
    const cleanup = render({
        parentElement: { querySelector: selector => selector === ".price-chart" ? node : null },
        key: "appearance",
        data: { candles: [], height: 420, precision: 5, dark: true, zones: [], levels: [], markers: [], emas: [], volumes: [] },
    });
    assert.equal(layouts[0].background.color, tokens.palettes.light.panel);
    assert.equal(candleOptions[0].upColor, tokens.palettes.light.mint);
    listener({ matches: true });
    listener({ matches: false });
    assert.deepEqual(layouts.map(layout => layout.background.color), [tokens.palettes.light.panel, tokens.palettes.dark.panel, tokens.palettes.light.panel]);
    assert.equal(mounts, 1);
    assert.equal(disposals, 0);
    node.isConnected = false;
    cleanup();
    await new Promise(resolve => setTimeout(resolve, 5));
    assert.equal(listener, undefined);
    assert.equal(disposals, 1);
});

test("a short position shades reward below the fill and risk above it", () => {
    let primitive;
    const node = { style: {}, isConnected: true, replaceChildren() {} };
    const scope = { querySelector: selector => selector === ".price-chart" ? node : null };
    globalThis.window = { LightweightCharts: {
        createChart: () => ({
            addSeries: () => ({
                applyOptions() {}, setData() {},
                attachPrimitive: value => { primitive = value; },
                priceToCoordinate: price => (150 - price) * 10,
            }),
            timeScale: () => ({ setVisibleLogicalRange() {}, logicalToCoordinate: index => index * 20 }),
        }),
    } };
    render({ parentElement: scope, key: "short", data: {
        candles: [{ time: 60, open: 100, high: 105, low: 95, close: 100 }],
        position: { entry: 100, target: 95, stop: 105, start: 0, end: 5 },
        precision: 2, height: 420, dark: true, markers: [], levels: [], zones: [], emas: [], volumes: [],
    } });
    const rectangles = [];
    const context = {
        fillRect(x, y, width, height) { rectangles.push([this.fillStyle, y, height]); },
        strokeRect() {},
    };
    primitive.paneViews()[0].renderer().draw({ useMediaCoordinateSpace: draw => draw({ context }) });
    assert.deepEqual(rectangles, [
        [tokens.palettes.dark.mint + "29", 500, 50],
        [tokens.palettes.dark.rose + "26", 450, 50],
    ]);
});
