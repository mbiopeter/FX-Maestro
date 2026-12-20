# Offline ablation protocol

Freeze before outcome inspection. All previously available files are exploratory. Use calendar 2020–21 for development and expanding training windows followed by 2022, 2023 and 2024 separately. Future evaluation is reserved for new timestamped data after 2026-12-20. Do not refit on a year before its end. No broker interface, live settings writes or model deployment.

## Essential hypotheses

Use completed M15 unless stated. Suppress consecutive bars of the same event. London and New York openings use their separate local clocks. Restrict to weekdays inside either eight-hour session. Reversal objectives are the 20-bar equilibrium. Continuation objectives are three gross structural risks unless specified. Invalidation is the six-bar adverse extreme buffered by 0.15 ATR unless specified.

|Family|Minimal event|Objective or exception|
|---|---|---|
|MA|Reclaim EMA20 in the direction of its slope|Continuation|
|Time series|Twelve-bar signed move crosses one prior ATR|Continuation|
|Currency|Signed six-hour standardized return enters top or bottom third of aligned USD-base/quote peers|Continuation, exclude metals and crosses from the peer basket|
|Donchian|Close outside previous 20-bar channel|Two ATR stop|
|Opening range|First M5 close outside first 15 minutes in the first two hours|One opening range beyond boundary, stop behind breakout bar|
|Pullback|Price enters 38.2–61.8% correction of a directional prior 20-bar range|Prior extreme, opposite range edge invalidates|
|Compression|Close escapes prior twelve-bar range after four squeezed bars|Opposite boundary invalidates|
|Bollinger|Return inside two standard deviations after an outside close|Equilibrium|
|RSI|Recover across 32 or 68 after an extreme|Equilibrium|

## Estimands and limits

This is a principle-level factorial screen, with a separate reconstruction of the original opening-range rule. Supporting probes in order are trend/range ADX, H1 EMA alignment (or weak H1 ADX for fades), directional structure, momentum, volatility and closed M5 follow-through. Compare each alone and as cumulative gates. Also measure waiting up to three further M5 closes for follow-through with frozen objective, invalidation and common endpoint. Do not resurrect breached objectives. Macro and original score approval stay unknown without complete contemporaneous inputs.

Use adjacent paired M5 bid and ask observations over four hours, adverse event first, commission USD 7 per lot, two points of adverse slippage, 1.5× friction stress. Compare 1, 1.5 and 2 planned R floors. Normalize by planned original risk. Competing exit probes use 2 ATR, delayed 2 ATR, four-bar swing and swing plus conditional momentum extension. Never loosen stops. No intrabar sequence or financed runner claims. External outcomes including rejected trades are counterfactual diagnostics only.

Estimate direction of filter effect on mean net R conditional on priceability and flag opportunity cost. Use UTC decision-week clusters, at least 30 weeks and Holm correction across primary strategy/filter contrasts. Exploratory secondary contrasts cannot promote a rule. Calibrate a technical evidence count on prior years only against target hits with shrinkage, and compare Brier error with prior unconditional frequency. Report unknown production confidence independently. No isolated improvement authorizes a production change.
