#!/usr/bin/env python3
"""API latency SLA monitor. Usage: python alerts.py telemetry.csv rules.json"""
import csv
import json
import sys
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from fractions import Fraction

REQUIRED = {
    "sla_breach": ("max_ms", "consecutive_days", "cooldown_days"),
    "pct_spike": ("window_days", "increase_pct", "min_baseline_ms"),
    "error_budget_burn": ("window_days", "max_avg_error_rate"),
    "p95_volatility": ("window_days", "max_range_ms"),
}


def warn(message):
    print(f"warning: {message}", file=sys.stderr)


def number(text, upper=None):
    """Exact non-negative number, or None if blank, junk or out of range."""
    try:
        value = Decimal((text or "").strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or value < 0 or (upper is not None and value > upper):
        return None
    return Fraction(value)


def load_telemetry(path):
    """Return {metric: {endpoint: {date: value}}}. A bad value only loses that metric."""
    data = {"p95_ms": {}, "error_rate": {}}
    seen = {}
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        reader.fieldnames = [n.strip().lower() for n in reader.fieldnames or []]
        missing = {"date", "endpoint", "p95_ms", "error_rate"} - set(reader.fieldnames)
        if missing:
            raise ValueError(f"telemetry is missing columns: {sorted(missing)}")
        for row in reader:
            line = reader.line_num
            endpoint = (row["endpoint"] or "").strip()
            try:
                day = date.fromisoformat((row["date"] or "").strip())
            except ValueError:
                warn(f"line {line}: bad date, row skipped")
                continue
            if not endpoint:
                warn(f"line {line}: no endpoint, row skipped")
                continue
            values = {"p95_ms": number(row["p95_ms"]),
                      "error_rate": number(row["error_rate"], upper=1)}
            if (endpoint, day) in seen and seen[endpoint, day] != values:
                warn(f"line {line}: conflicting duplicate for {endpoint} {day}, later row wins")
            seen[endpoint, day] = values
            for metric, value in values.items():
                series = data[metric].setdefault(endpoint, {})
                if value is None:
                    warn(f"line {line}: invalid {metric}, treated as missing")
                    series.pop(day, None)
                else:
                    series[day] = value
    return data


def load_rules(path):
    with open(path, encoding="utf-8-sig") as handle:
        rules = json.load(handle, parse_float=Decimal)
    if not isinstance(rules, list):
        raise ValueError("rules file must be a JSON list")
    ids = set()
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError("each rule must be a JSON object")
        rule_type = rule.get("type")
        if not isinstance(rule_type, str):
            raise ValueError("rule type must be a string")
        if rule_type not in REQUIRED:
            raise ValueError(f"unknown rule type: {rule_type}")
        for key in ("id", "endpoint") + REQUIRED[rule_type]:
            if key not in rule:
                raise ValueError(f"rule {rule.get('id')}: missing '{key}'")
        if not isinstance(rule["id"], str) or not rule["id"].strip():
            raise ValueError("rule id must be a non-empty string")
        if not isinstance(rule["endpoint"], str) or not rule["endpoint"].strip():
            raise ValueError("rule endpoint must be a non-empty string")
        for key in REQUIRED[rule_type]:
            value = rule[key]
            if isinstance(value, bool) or not isinstance(value, (int, Decimal)) or value < 0:
                raise ValueError(f"rule {rule['id']}: '{key}' must be a number >= 0")
            if key in ("window_days", "consecutive_days") and (not isinstance(value, int) or value < 1):
                raise ValueError(f"rule {rule['id']}: '{key}' must be a whole number >= 1")
        if str(rule["id"]) in ids:
            raise ValueError(f"duplicate rule id {rule['id']}")
        ids.add(str(rule["id"]))
    return rules


def window(series, end, days):
    """Values for `days` calendar days ending on `end`, or None if any is missing."""
    wanted = [end - timedelta(n) for n in range(days)]
    if not all(d in series for d in wanted):
        return None
    return [series[d] for d in wanted]


def condition(rule, series, day):
    """Is the rule's condition true on this day? Undefined counts as False."""
    kind = rule["type"]
    if kind == "sla_breach":
        values = window(series, day, rule["consecutive_days"])
        return values is not None and min(values) > Fraction(rule["max_ms"])
    if kind == "pct_spike":
        past = window(series, day - timedelta(1), rule["window_days"])
        if past is None or day not in series:
            return False
        mean = sum(past) / len(past)
        limit = mean * (1 + Fraction(rule["increase_pct"]) / 100)
        # mean > 0: a rise from zero has no defined percentage
        return mean > 0 and mean >= Fraction(rule["min_baseline_ms"]) and series[day] >= limit
    values = window(series, day, rule["window_days"])
    if values is None:
        return False
    if kind == "error_budget_burn":
        return sum(values) / len(values) > Fraction(rule["max_avg_error_rate"])
    return max(values) - min(values) > Fraction(rule["max_range_ms"])


def describe(rule):
    kind = rule["type"]
    if kind == "sla_breach":
        return f"{kind} > {rule['max_ms']}ms ({rule['consecutive_days']}d)"
    if kind == "pct_spike":
        return f"{kind} >= {rule['increase_pct']}% ({rule['window_days']}d)"
    if kind == "error_budget_burn":
        return f"{kind} > {rule['max_avg_error_rate']} ({rule['window_days']}d)"
    return f"{kind} > {rule['max_range_ms']}ms ({rule['window_days']}d)"


def id_key(rule):
    text = str(rule["id"])
    return (0, int(text), text) if text.isdecimal() else (1, 0, text)


def evaluate(data, rules):
    """Return output lines ordered by date, then rule id."""
    alerts = []
    for rule in rules:
        metric = "error_rate" if rule["type"] == "error_budget_burn" else "p95_ms"
        series = data[metric].get(rule["endpoint"], {})
        if not series:
            warn(f"rule {rule['id']}: no {metric} data for {rule['endpoint']}")
        last_fired = None
        for day in sorted(series):
            # fire only when the condition turns on: true today, not true yesterday
            if not condition(rule, series, day) or condition(rule, series, day - timedelta(1)):
                continue
            if (rule["type"] == "sla_breach" and last_fired
                    and (day - last_fired).days < rule["cooldown_days"]):
                continue
            last_fired = day
            alerts.append((day, id_key(rule),
                           f"{day} {rule['id']} {rule['endpoint']} {describe(rule)}"))
    return [line for _, _, line in sorted(alerts)]


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        lines = evaluate(load_telemetry(argv[1]), load_rules(argv[2]))
    except (OSError, ValueError, csv.Error) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
