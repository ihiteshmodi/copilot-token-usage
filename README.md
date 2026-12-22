# Copilot Token Usage Dashboard

A single-file HTML dashboard for your GitHub Copilot CLI usage. It shows tokens, requests, AI credits, and estimated cost by day, model, workspace, and session, with date filters and drill-downs.

Everything is read from your local Copilot CLI session store. Nothing is uploaded anywhere, and the dashboard runs entirely in your browser.

## Screenshots

The screenshots were taken from the synthetic sample data in `examples/`, not from a real account.

| Overview | Last 7 days |
| --- | --- |
| ![Overview](screenshots/01-overview.png) | ![Last 7 days](screenshots/02-last-7-days.png) |

| Daily usage | Models and workspaces |
| --- | --- |
| ![Daily usage](screenshots/03-daily-usage.png) | ![Models and workspaces](screenshots/04-models-workspaces.png) |

| Sessions (expanded) | Guide |
| --- | --- |
| ![Sessions expanded](screenshots/05-sessions-expanded.png) | ![Guide](screenshots/06-guide.png) |

## Quick look (no setup)

Open [examples/sample_dashboard.html](examples/sample_dashboard.html) in any browser to see the full layout with sample data.

## Use it with your own usage

Requirements: Python 3 (standard library only, nothing to install) and a Copilot CLI session store at `~/.copilot/session-store.db`.

```bash
python3 build_dashboard.py
```

Each run does two things:

1. **Syncs an archive.** New usage rows are copied from Copilot's session store into a local archive at `~/.copilot-usage-archive/usage-archive.db`. Rows already in the archive are updated if they changed.
2. **Builds the dashboard from the archive.** It writes `copilot_token_usage_dashboard.html` next to the script. Open that file in your browser.

Copilot's store may delete old rows. The archive keeps them, so the dashboard shows history even after the store has pruned it. The archive is never shrunk by the script. If the store is missing, the script builds from the existing archive and prints a warning.

Run the script again whenever you want fresher numbers. The HTML file is a snapshot of the archive at the time it was built.

Options:

```bash
python3 build_dashboard.py --db /path/to/session-store.db --archive /path/to/archive.db --out my-dashboard.html
```

Your generated HTML and archive are git-ignored, so they won't be committed by accident.

## What's in the dashboard

- **Date range:** presets (Today, Last 7/30/90 days, This month, All time) or From/To dates.
- **Filters:** model, workspace, and initiator dropdowns. Click a row in the Models or Workspaces tables to filter by it.
- **Daily usage:** tokens or credits per day. Click a bar to focus on that day. Export to CSV.
- **Hour of day:** when you use Copilot, in your local time.
- **Sessions:** sortable and searchable. Click a session to see its per-model breakdown.
- **Highlights:** busiest day, top model, top workspace, costliest session, peak hour.

## Terms

- **Credits (AI credits):** calculated as the session store's `total_nano_aiu` divided by 1e9.
- **Est. cost:** credits × $0.01. This is an estimate and may not match your GitHub bill.
- **Initiator:** the `user` or `agent` value recorded by Copilot CLI for each request.
- **Cache hit rate:** share of input tokens served from the prompt cache.

## Privacy

- The script reads the Copilot store in read-only mode.
- The archive holds the same fields as the store (usage counts, models, timestamps, session IDs, workspace paths). It does not hold prompt text or session summaries.
- Prompt text and session summaries are not included in the output.
- The output does include workspace folder paths, session IDs, models, and timestamps. Don't publish your generated HTML.

## Sample data

To try the dashboard with made-up data:

```bash
python3 make_sample_db.py --out sample-session-store.db
python3 build_dashboard.py --db sample-session-store.db --archive sample-archive.db --out sample.html
```

Pass `--archive` so the sample data doesn't mix into your real archive.

## Limitations

- Covers Copilot CLI sessions recorded on the machine where the script runs. Copilot usage in other places (for example VS Code chat or the GitHub cloud agent) may not appear.
- Credits and cost are derived from local records, not from GitHub billing.
- Tested on macOS. The script should work anywhere `~/.copilot/session-store.db` exists, but this hasn't been verified on other systems.

## Files

| File | Purpose |
| --- | --- |
| `build_dashboard.py` | Reads the session store and writes the dashboard HTML |
| `make_sample_db.py` | Creates a synthetic session store for trying the dashboard |
| `examples/sample_dashboard.html` | Sample dashboard built from synthetic data |
| `screenshots/` | Screenshots of the sample dashboard |
