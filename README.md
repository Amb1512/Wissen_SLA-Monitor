# Wissen_SLA-Monitor
# API Latency SLA Monitor

A Python-based command-line monitoring tool that analyzes daily API telemetry, evaluates configurable Service Level Agreement (SLA) rules, and identifies performance degradation through automated alerts.

## Overview

The API Latency SLA Monitor processes telemetry data from multiple API endpoints using CSV input and JSON-based rule configurations. It detects SLA violations and performance anomalies, generating alerts only when specified conditions are triggered.

The application is designed to handle out-of-order dates, missing values, incomplete monitoring windows, and duplicate records.

## Key Features

- **SLA Breach Detection:** Identifies consecutive days of API latency exceeding a configured threshold, with cooldown support.
- **Percentage Spike Detection:** Detects significant increases in p95 latency compared with the trailing historical average.
- **Error Budget Burn:** Monitors average API error rates over a configured time window.
- **P95 Volatility Detection:** Identifies unusual latency fluctuations within a rolling window.
- **Configurable Rules:** Supports multiple endpoints and customizable thresholds through JSON.
- **Data Validation:** Handles invalid values, missing dates, and duplicate telemetry records.
- **Automated Testing:** Includes tests for alert logic, edge cases, input validation, and command-line execution.

## Alert Detection Rules

| Rule | Description |
|---|---|
| `sla_breach` | Detects consecutive latency violations. |
| `pct_spike` | Detects p95 latency increases against a historical baseline. |
| `error_budget_burn` | Detects average error rates exceeding the configured limit. |
| `p95_volatility` | Detects excessive variation in p95 latency. |

## Technology Stack

- **Language:** Python 3.8+
- **Data Processing:** CSV
- **Configuration:** JSON
- **Numerical Precision:** Decimal and Fraction
- **Testing:** Python unittest
- **Dependencies:** Python Standard Library

## Project Structure

```text
Wissen_SLA-Monitor/
│
├── alerts.py          # Core monitoring and alert logic
├── test_alerts.py     # Automated test suite
├── rules.json         # Configurable SLA rules
├── telemetry.csv      # Sample API telemetry
├── README.md          # Project documentation
└── .gitignore         # Ignored files
```

## Getting Started

### Prerequisites

- Python 3.8 or above
- No external packages required.

### Run the Application

```bash
python alerts.py telemetry.csv rules.json
```

### Run Automated Tests

```bash
python -m unittest -v
```

## Input Format

**Telemetry CSV**

```csv
date,endpoint,p95_ms,error_rate
2026-09-01,/v1/payments,180,0.004
2026-09-02,/v1/payments,310,0.006
2026-09-03,/v1/payments,325,0.008
```

**Rules JSON**

```json
{
  "id": "1",
  "endpoint": "/v1/payments",
  "type": "sla_breach",
  "max_ms": 300,
  "consecutive_days": 2,
  "cooldown_days": 3
}
```

## Design Considerations

- Telemetry dates are processed chronologically, regardless of input order.
- Missing calendar days make affected monitoring windows incomplete.
- Invalid metric values are treated as missing without discarding the other valid metric.
- Conflicting duplicate records follow a later-record-wins policy.
- Alerts are generated when a rule condition transitions from false to true.
- Numerical comparisons use exact fractions to avoid floating-point threshold errors.
- Alerts are sorted by date and rule ID.

## Testing and Verification

The project includes automated tests covering:

- All four alert detection algorithms.
- Threshold boundaries and consecutive-day conditions.
- Cooldown and recovery scenarios.
- Missing, invalid, and duplicate telemetry records.
- Multiple endpoints and rule configurations.
- Chronological alert ordering.
- Command-line execution and error handling.

## AI-Assisted Development

AI assistance was used during the initial implementation and review process. The generated code and suggested test cases were subsequently examined and modified to address edge cases, strengthen validation, and verify the expected alert behaviour.

The final implementation was tested using automated tests and sample telemetry data.

## Scope and Limitations

This is a batch-processing command-line application. It analyzes telemetry files when executed and generates alerts in the terminal. It does not provide continuous real-time monitoring or external notification services.

---

**Project:** Wissen API Latency SLA Monitor  
**Language:** Python  
**Focus:** System Monitoring | SLA Management | Data Validation | Automated Testing
