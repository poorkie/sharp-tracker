# Weather unders backtest (Kalshi football totals)

Run Dec 09, 2026. 551 games with Kalshi prices and an ESPN result (88 NFL, 463 college). Each bet buys the Under (No) on the Kalshi rung nearest 50/50 at the time, fee included. Weather = average over kickoff hour + 3 hours, as forecast N days before (Open-Meteo archive). **Hold** = to the final score; **Sell** = sell it all 30 min before kickoff; **Half** = half each. Returns are per $ risked. **Line move** = change in Kalshi's implied total from entry to kickoff (negative = moved toward the Under). |z| under 2 is within normal luck.

## NFL

### Bet 5 days before kickoff

| Games | Bets | Under hit | Needed | Hold | Sell before KO | Half/half | Line move | z |
|---|---|---|---|---|---|---|---|---|
| Indoor (control) | 30 | 40% | 52% | -23.4% | -11.5% | -17.5% | +0.5 | -1.34 |
| Outdoor, all | 56 | 59% | 52% | +12.9% | -2.6% | +5.1% | -1.0 | +1.01 |
| Outdoor, calm (<10 mph) | 40 | 52% | 52% | +0.6% | -5.3% | -2.3% | -0.6 | +0.04 |
| Wind 12+ mph forecast | 12 | 75% | 53% | +42.6% | +7.1% | +24.9% | -2.6 | +1.56 |
| Wind 15+ mph forecast | 4 | 75% | 52% | +43.6% | +5.4% | +24.5% | -2.0 | +0.91 |
| Wind 20+ mph forecast | 0 | | | | | | | |
| Rain 0.05+ in/hr forecast | 2 | 100% | 52% | +93.2% | +20.6% | +56.9% | -4.9 | +1.37 |
| Snow forecast | 0 | | | | | | | |
| Any bad weather (wind 15+, rain, or snow) | 5 | 80% | 53% | +52.2% | +8.7% | +30.5% | -2.9 | +1.23 |

### Bet 3 days before kickoff

| Games | Bets | Under hit | Needed | Hold | Sell before KO | Half/half | Line move | z |
|---|---|---|---|---|---|---|---|---|
| Indoor (control) | 30 | 37% | 52% | -29.4% | -10.7% | -20.1% | +0.3 | -1.68 |
| Outdoor, all | 57 | 53% | 52% | +0.5% | -4.8% | -2.1% | -0.6 | +0.04 |
| Outdoor, calm (<10 mph) | 40 | 50% | 52% | -4.3% | -5.6% | -4.9% | -0.5 | -0.28 |
| Wind 12+ mph forecast | 12 | 50% | 53% | -5.7% | -2.6% | -4.1% | -1.0 | -0.21 |
| Wind 15+ mph forecast | 3 | 33% | 55% | -39.8% | +3.4% | -18.2% | -2.0 | -0.77 |
| Wind 20+ mph forecast | 2 | 50% | 55% | -8.7% | +1.9% | -3.4% | -1.7 | -0.13 |
| Rain 0.05+ in/hr forecast | 7 | 86% | 54% | +59.1% | +4.5% | +31.8% | -2.1 | +1.69 |
| Snow forecast | 1 | 100% | 53% | +89.6% | +6.7% | +48.1% | -2.2 | +0.95 |
| Any bad weather (wind 15+, rain, or snow) | 8 | 75% | 54% | +39.5% | +3.8% | +21.7% | -2.0 | +1.21 |

### Bet 1 day before kickoff

| Games | Bets | Under hit | Needed | Hold | Sell before KO | Half/half | Line move | z |
|---|---|---|---|---|---|---|---|---|
| Indoor (control) | 30 | 37% | 52% | -30.1% | -10.6% | -20.4% | +0.3 | -1.74 |
| Outdoor, all | 57 | 51% | 52% | -2.6% | -7.3% | -4.9% | -0.2 | -0.21 |
| Outdoor, calm (<10 mph) | 35 | 40% | 52% | -23.0% | -8.6% | -15.8% | -0.0 | -1.42 |
| Wind 12+ mph forecast | 13 | 62% | 53% | +16.7% | -7.1% | +4.8% | -0.2 | +0.64 |
| Wind 15+ mph forecast | 2 | 100% | 54% | +84.4% | -12.9% | +35.8% | +0.7 | +1.30 |
| Wind 20+ mph forecast | 1 | 100% | 57% | +76.3% | -7.9% | +34.2% | +0.0 | +0.87 |
| Rain 0.05+ in/hr forecast | 6 | 83% | 53% | +56.5% | -3.7% | +26.4% | -0.8 | +1.48 |
| Snow forecast | 0 | | | | | | | |
| Any bad weather (wind 15+, rain, or snow) | 7 | 86% | 53% | +61.6% | -5.8% | +27.9% | -0.5 | +1.74 |

## College

### Bet 5 days before kickoff

| Games | Bets | Under hit | Needed | Hold | Sell before KO | Half/half | Line move | z |
|---|---|---|---|---|---|---|---|---|
| Indoor (control) | 15 | 33% | 52% | -36.3% | -13.3% | -24.8% | +0.6 | -1.48 |
| Outdoor, all | 381 | 51% | 53% | -3.6% | -9.4% | -6.5% | -0.1 | -0.74 |
| Outdoor, calm (<10 mph) | 283 | 52% | 53% | -2.8% | -10.1% | -6.4% | -0.0 | -0.49 |
| Wind 12+ mph forecast | 46 | 43% | 53% | -18.0% | -6.5% | -12.3% | -0.7 | -1.30 |
| Wind 15+ mph forecast | 21 | 38% | 53% | -27.8% | -3.1% | -15.5% | -1.4 | -1.35 |
| Wind 20+ mph forecast | 3 | 33% | 53% | -37.2% | -9.1% | -23.1% | -0.5 | -0.69 |
| Rain 0.05+ in/hr forecast | 4 | 50% | 53% | -6.1% | -8.4% | -7.3% | -0.4 | -0.13 |
| Snow forecast | 0 | | | | | | | |
| Any bad weather (wind 15+, rain, or snow) | 24 | 38% | 53% | -29.0% | -4.4% | -16.7% | -1.1 | -1.51 |

### Bet 3 days before kickoff

| Games | Bets | Under hit | Needed | Hold | Sell before KO | Half/half | Line move | z |
|---|---|---|---|---|---|---|---|---|
| Indoor (control) | 19 | 37% | 52% | -29.4% | -11.3% | -20.4% | +0.5 | -1.34 |
| Outdoor, all | 431 | 50% | 52% | -4.0% | -8.6% | -6.3% | -0.1 | -0.87 |
| Outdoor, calm (<10 mph) | 318 | 50% | 52% | -5.2% | -9.0% | -7.1% | +0.0 | -0.98 |
| Wind 12+ mph forecast | 56 | 43% | 53% | -18.5% | -6.4% | -12.5% | -0.5 | -1.46 |
| Wind 15+ mph forecast | 25 | 36% | 53% | -31.6% | -5.0% | -18.3% | -0.7 | -1.67 |
| Wind 20+ mph forecast | 3 | 33% | 55% | -39.1% | -10.0% | -24.6% | +0.1 | -0.75 |
| Rain 0.05+ in/hr forecast | 9 | 22% | 53% | -58.0% | -5.9% | -32.0% | -0.4 | -1.85 |
| Snow forecast | 0 | | | | | | | |
| Any bad weather (wind 15+, rain, or snow) | 30 | 37% | 53% | -30.4% | -5.2% | -17.8% | -0.6 | -1.75 |

### Bet 1 day before kickoff

| Games | Bets | Under hit | Needed | Hold | Sell before KO | Half/half | Line move | z |
|---|---|---|---|---|---|---|---|---|
| Indoor (control) | 19 | 37% | 52% | -29.7% | -10.6% | -20.1% | +0.3 | -1.36 |
| Outdoor, all | 444 | 51% | 52% | -2.6% | -9.0% | -5.8% | +0.0 | -0.56 |
| Outdoor, calm (<10 mph) | 356 | 51% | 52% | -2.1% | -9.2% | -5.7% | +0.1 | -0.42 |
| Wind 12+ mph forecast | 41 | 44% | 52% | -15.4% | -6.7% | -11.1% | -0.3 | -1.03 |
| Wind 15+ mph forecast | 13 | 46% | 53% | -12.2% | -4.9% | -8.6% | -0.6 | -0.47 |
| Wind 20+ mph forecast | 1 | 0% | 54% | -100.0% | +2.9% | -48.6% | -2.2 | -1.08 |
| Rain 0.05+ in/hr forecast | 3 | 67% | 53% | +25.6% | -11.6% | +7.0% | +0.5 | +0.47 |
| Snow forecast | 1 | 100% | 49% | +105.2% | -1.0% | +52.1% | -1.5 | +1.03 |
| Any bad weather (wind 15+, rain, or snow) | 16 | 50% | 53% | -5.1% | -6.1% | -5.6% | -0.4 | -0.22 |

## NFL + college

### Bet 5 days before kickoff

| Games | Bets | Under hit | Needed | Hold | Sell before KO | Half/half | Line move | z |
|---|---|---|---|---|---|---|---|---|
| Indoor (control) | 45 | 38% | 52% | -27.7% | -12.1% | -19.9% | +0.5 | -1.95 |
| Outdoor, all | 437 | 52% | 53% | -1.5% | -8.6% | -5.0% | -0.2 | -0.33 |
| Outdoor, calm (<10 mph) | 323 | 52% | 53% | -2.3% | -9.5% | -5.9% | -0.1 | -0.45 |
| Wind 12+ mph forecast | 58 | 50% | 53% | -5.6% | -3.7% | -4.6% | -1.0 | -0.45 |
| Wind 15+ mph forecast | 25 | 44% | 53% | -16.5% | -1.8% | -9.2% | -1.4 | -0.87 |
| Wind 20+ mph forecast | 3 | 33% | 53% | -37.2% | -9.1% | -23.1% | -0.5 | -0.69 |
| Rain 0.05+ in/hr forecast | 6 | 67% | 53% | +26.4% | +1.1% | +13.7% | -1.9 | +0.68 |
| Snow forecast | 0 | | | | | | | |
| Any bad weather (wind 15+, rain, or snow) | 29 | 45% | 53% | -15.1% | -2.2% | -8.6% | -1.4 | -0.86 |

### Bet 3 days before kickoff

| Games | Bets | Under hit | Needed | Hold | Sell before KO | Half/half | Line move | z |
|---|---|---|---|---|---|---|---|---|
| Indoor (control) | 49 | 37% | 52% | -29.4% | -10.9% | -20.2% | +0.4 | -2.14 |
| Outdoor, all | 488 | 51% | 52% | -3.5% | -8.2% | -5.8% | -0.1 | -0.80 |
| Outdoor, calm (<10 mph) | 358 | 50% | 52% | -5.1% | -8.6% | -6.8% | -0.1 | -1.02 |
| Wind 12+ mph forecast | 68 | 44% | 53% | -16.2% | -5.7% | -11.0% | -0.6 | -1.41 |
| Wind 15+ mph forecast | 28 | 36% | 53% | -32.5% | -4.0% | -18.3% | -0.8 | -1.83 |
| Wind 20+ mph forecast | 5 | 40% | 55% | -26.9% | -5.2% | -16.1% | -0.6 | -0.66 |
| Rain 0.05+ in/hr forecast | 16 | 50% | 53% | -6.3% | -1.3% | -3.8% | -1.2 | -0.27 |
| Snow forecast | 1 | 100% | 53% | +89.6% | +6.7% | +48.1% | -2.2 | +0.95 |
| Any bad weather (wind 15+, rain, or snow) | 38 | 45% | 53% | -15.4% | -3.2% | -9.3% | -0.9 | -1.01 |

### Bet 1 day before kickoff

| Games | Bets | Under hit | Needed | Hold | Sell before KO | Half/half | Line move | z |
|---|---|---|---|---|---|---|---|---|
| Indoor (control) | 49 | 37% | 52% | -30.0% | -10.6% | -20.3% | +0.3 | -2.20 |
| Outdoor, all | 501 | 51% | 52% | -2.6% | -8.8% | -5.7% | +0.0 | -0.60 |
| Outdoor, calm (<10 mph) | 391 | 50% | 52% | -4.0% | -9.1% | -6.6% | +0.1 | -0.83 |
| Wind 12+ mph forecast | 54 | 48% | 52% | -7.6% | -6.8% | -7.2% | -0.3 | -0.58 |
| Wind 15+ mph forecast | 15 | 53% | 53% | +1.0% | -6.0% | -2.5% | -0.5 | +0.04 |
| Wind 20+ mph forecast | 2 | 50% | 55% | -9.5% | -2.7% | -6.1% | -1.1 | -0.15 |
| Rain 0.05+ in/hr forecast | 9 | 78% | 53% | +46.2% | -6.3% | +19.9% | -0.3 | +1.48 |
| Snow forecast | 1 | 100% | 49% | +105.2% | -1.0% | +52.1% | -1.5 | +1.03 |
| Any bad weather (wind 15+, rain, or snow) | 23 | 61% | 53% | +15.3% | -6.0% | +4.6% | -0.4 | +0.78 |

## How good are the wind forecasts?

| Days out | Games | Avg miss (mph) | Forecast 15+ that ended 15+ |
|---|---|---|---|
| 5 | 501 | 2.8 | 15% of 26 |
| 3 | 501 | 2.3 | 18% of 28 |
| 1 | 501 | 1.6 | 40% of 15 |

