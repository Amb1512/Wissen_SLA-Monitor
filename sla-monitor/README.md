# API Latency SLA Monitor

## Requirements
- Python 3.8 or newer.
- Uses only the Python standard library; no third-party dependencies to install.

**Run:** `python alerts.py telemetry.csv rules.json`
**Test:** `python -m unittest -v`
Alerts go to stdout, data warnings to stderr. Exit code 2 means unusable input.

## Assumptions (the brief leaves these open)
- Days are calendar days. A missing day makes any window containing it undefined.
- Every rule fires when its condition turns on (true today, not true yesterday).
  Undefined counts as not true, so an alert can fire again after a data gap.
- A streak that begins firing during cooldown is dropped, not delayed.
- A bad metric value is treated as missing; the row's other metric is kept.
- Conflicting duplicate rows: the later one wins, with a warning.
- A zero baseline never counts as a spike.
- Numbers are compared as exact fractions, so float rounding cannot cross a threshold.

## Design overview
- `load_telemetry()` reads the CSV, validates rows and metric values, and groups data by metric, endpoint, and date.
- `load_rules()` reads the JSON rules and validates their structure and thresholds.
- `window()` extracts a complete calendar-day window, returning no window when any day is missing.
- `condition()` evaluates one rule for one date.
- `evaluate()` detects condition transitions, applies SLA cooldowns, and sorts alerts by date and rule ID.
- `describe()` formats an alert message.
- `main()` handles command-line arguments, errors, and output.

## Complexity
Let R be the number of rules, D the number of dates in a rule's endpoint series, W the window size, and E the number of endpoints.
- Sorting dates for one rule is O(D log D); dates are sorted separately for each rule.
- Evaluating rules is approximately O(R × D × W), since each date may require checking windows of up to W days.
- Telemetry storage is O(E × D), excluding rules and alert output. Window evaluation temporarily uses O(W) space.

## Limitations
This is a batch-processing command-line tool. It processes telemetry files when invoked; it does not continuously ingest data or send notifications.

## How I used the assistant
Prompt: I uploaded the build brief PDF with no further instructions. Claude wrote
the first version of the code, tests and this README.

## What the assistant got wrong, and what I changed
- A review recommendation expected a September 4 spike while keeping the test rule's 200ms minimum baseline. Its 100ms baseline would not qualify, so I set that test-specific minimum to 100ms; the shipped rules remain unchanged.
- Added tests for all four alert types and their ordering, invalid and missing data, rule validation, edge cases, and CLI behavior. The bundled sample is also exercised by the documented run command.
