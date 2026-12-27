# MSE Stock Monitor

Automated Maldives Stock Exchange (`stockexchange.mv/insights`) tracker for all 9 listed equities (`STO`, `BML`, `MTCC`, `MTDC`, `DHR`, `ATM`, `CPLC`, `OMPL`, `MIB`) with Discord REST API v10 channel routing, SQLite state deduplication, and daily Google Gemini market analysis.

## Architecture & Channels

- **9 Company Channels (`#sto`–`#mib`)**: Posts only when a ticker's `lastPrice` or `volume` changes (plus once after `12:00 PM MVT` on trading days). Displays Last Price, Daily `%` Change, Volume, Best Bid/Ask with live order book share quantities, Active MSE `±10%` Order Band, and—for owned positions—current value and remaining `1.50x / 1.75x / 2.00x` sell ladder MVR gaps.
- **Main Channel (`MAIN` / `#summary-and-actions`)**:
  - **Immediate Action Alerts** (deduplicated once per day in `sent_alerts`):
    - Owned stock `+10%` upper order band unlocking Tier 1 (`1.50x`), Tier 2 (`1.75x`), or Tier 3 (`2.00x`).
    - `+109%` momentum exhaustion on active owned trades (`volume > 0`): `partial_trim_alert` on a 1-day stall (`0.0 < pctChange <= 9.5`) and `ladder_exit_alert` on 2 consecutive stalled/down closes.
    - All-market radar for `abs(pctChange) >= 8.0` with `volume > 0`.
    - Once-a-day scraper failure alert if `stockexchange.mv/insights` breaks layout.
  - **Daily Closing Summary & Gemini AI Summary**: Posted once per trading day (Sunday–Thursday) after `12:00 PM MVT`, including total portfolio value, 5-day close trends, and fee-adjusted (`2%`) share buying power for the `MVR 5,000.00` monthly budget.
  - **AI Action Suggestions (with 10-Level 🌶️ Risk Meter)**:
    - **Monthly Suggestions**: Posted on the 1st of each month (or first trading day of the month if the 1st falls on a weekend), using up to 30 days of close history.
    - **End-of-Day Suggestion (with `SKIP`)**: Evaluated once after close; if Gemini returns `SKIP`, **no message is sent**.
    - **Immediate Action Suggestion**: Evaluates live triggers (`volume > 0`) for urgent `BUY` or `SELL` (enforced: `SELL` only allowed if owned). Returns `SKIP` silently when no urgent action is warranted.
    - **10-Level Risk Rubric**: Every suggestion carries a calibrated `1–10` risk rating (`🌶️` to `🌶️🌶️🌶️🌶️🌶️🌶️🌶️🌶️🌶️🌶️`) measuring how risky it is to heed the suggestion.

## Setup

1. Create a virtual environment and install dependencies:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and add your keys:
   ```dotenv
   DISCORD_BOT_TOKEN=your_discord_bot_token
   GEMINI_API_KEY=your_google_ai_studio_key
   ```
3. Configure holdings, baselines, and Discord channel IDs in `config.py`.

## CLI Usage

```bash
# Standard cycle (used by GitHub Actions every 30 min, Sun–Thu 08:00–12:30 MVT)
.venv/bin/python main.py

# Preview without posting to Discord or mutating mse_tracker.db
.venv/bin/python main.py --dry-run

# Force immediate Daily Closing Summary or Gemini AI Summary at any hour
.venv/bin/python main.py --summary-now
.venv/bin/python main.py --ai-now
.venv/bin/python main.py --dry-run --ai-now

# Force Monthly, End-of-Day, or Immediate AI suggestions (dry-run safe)
.venv/bin/python main.py --dry-run --monthly-now
.venv/bin/python main.py --dry-run --eod-suggestion-now
.venv/bin/python main.py --dry-run --immediate-now

# Run unit tests
.venv/bin/python test_rules.py
```

## GitHub Actions

`.github/workflows/mse_bot.yml` is triggered via `workflow_dispatch` (scheduled externally via `console.cron-job.org` Sunday–Thursday, or run manually from GitHub) rather than GitHub's native `schedule` trigger. Add `DISCORD_BOT_TOKEN` and `GEMINI_API_KEY` under **Settings → Secrets and variables → Actions**. `mse_tracker.db` is only modified (and committed as `chore(db): update mse_tracker.db ... [skip ci]`) when prices, volumes, or sent-alert records actually change, with intraday `price_logs` automatically pruned after 90 days.

## License & Attribution

Copyright (c) 2026 **NightRaven**. All rights reserved except as granted in [LICENSE](LICENSE).

You are free to use, modify, fork, and redistribute this project **provided that**:
- You **credit NightRaven at all times** with a link to `https://github.com/s2400116/mse-stock-monitor` (in repositories, public deployments, docs, and derivatives).
- You **keep the unmodified `LICENSE` file in the main (root) directory**.
- You preserve all copyright notices and clearly indicate any modifications.
- You do not claim original authorship or imply endorsement by the author.

Suggested attribution:
> Based on **MSE Stock Monitor** by NightRaven — https://github.com/s2400116/mse-stock-monitor
