import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

import alerts

SLA = {"id": "1", "endpoint": "/a", "type": "sla_breach",
       "max_ms": 300, "consecutive_days": 2, "cooldown_days": 3}
SPIKE = {"id": "2", "endpoint": "/a", "type": "pct_spike",
         "window_days": 3, "increase_pct": 25, "min_baseline_ms": 200}
BURN = {"id": "3", "endpoint": "/a", "type": "error_budget_burn",
        "window_days": 3, "max_avg_error_rate": 0.015}
VOL = {"id": "4", "endpoint": "/a", "type": "p95_volatility",
       "window_days": 3, "max_range_ms": 120}


def rows(p95, errors=None):
    """One row per day from 2026-09-01. None means the day is absent."""
    errors = errors or [0] * len(p95)
    return [f"2026-09-{i + 1:02d},/a,{p},{e}"
            for i, (p, e) in enumerate(zip(p95, errors)) if p is not None]


def run_output(lines, rules):
    """Run through real files; return the alert output lines."""
    with tempfile.TemporaryDirectory() as folder:
        data, config = os.path.join(folder, "t.csv"), os.path.join(folder, "r.json")
        with open(data, "w") as f:
            f.write("date,endpoint,p95_ms,error_rate\n" + "\n".join(lines))
        with open(config, "w") as f:
            json.dump(rules, f)
        with contextlib.redirect_stderr(io.StringIO()):
            return alerts.evaluate(alerts.load_telemetry(data), alerts.load_rules(config))


def run(lines, rules):
    """Run through real files; return the alert days of the month."""
    return [int(line[8:10]) for line in run_output(lines, rules)]


class SlaBreach(unittest.TestCase):
    def test_fires_once_per_streak(self):
        self.assertEqual(run(rows([310, 320, 330, 340, 350]), [SLA]), [2])

    def test_equal_to_max_is_not_a_breach(self):
        self.assertEqual(run(rows([300, 300, 300]), [SLA]), [])

    def test_missing_day_breaks_streak(self):
        self.assertEqual(run(rows([310, None, 310]), [SLA]), [])

    def test_recovery_then_new_breach_fires_at_cooldown_boundary(self):
        self.assertEqual(run(rows([310, 310, 100, 310, 310]), [SLA]), [2, 5])

    def test_zero_day_cooldown_allows_new_breach_after_recovery(self):
        rule = dict(SLA, cooldown_days=0)
        self.assertEqual(run(rows([310, 310, 100, 310, 310]), [rule]), [2, 5])

    def test_cooldown_suppresses_whole_new_streak(self):
        rule = dict(SLA, cooldown_days=10)
        self.assertEqual(run(rows([310, 310, 100, 310, 310, 310]), [rule]), [2])


class PctSpike(unittest.TestCase):
    def test_baseline_at_minimum_and_exact_spike_threshold_fire(self):
        self.assertEqual(run(rows([200, 200, 200, 250]), [SPIKE]), [4])

    def test_current_value_just_below_spike_threshold_does_not_fire(self):
        self.assertEqual(run(rows([200, 200, 200, 249]), [SPIKE]), [])

    def test_baseline_below_minimum(self):
        self.assertEqual(run(rows([199, 199, 199, 900]), [SPIKE]), [])

    def test_needs_full_window(self):
        self.assertEqual(run(rows([200, 200, 900]), [SPIKE]), [])

    def test_zero_baseline_does_not_fire(self):
        rule = dict(SPIKE, min_baseline_ms=0)
        self.assertEqual(run(rows([0, 0, 0, 100]), [rule]), [])


class ErrorBudget(unittest.TestCase):
    def test_mean_equal_to_limit_does_not_fire(self):
        self.assertEqual(run(rows([1] * 3, [0.015] * 3), [BURN]), [])

    def test_fires_on_crossing_only_and_again_after_recovery(self):
        errors = [0.03, 0.03, 0.03, 0.03, 0, 0, 0, 0.05]
        self.assertEqual(run(rows([1] * 8, errors), [BURN]), [3, 8])

    def test_missing_day_inside_window_does_not_fire(self):
        lines = [
            "2026-09-01,/a,1,0.5",
            "2026-09-03,/a,1,0.5",
        ]
        rule = dict(BURN, window_days=3)
        self.assertEqual(run(lines, [rule]), [])


class Volatility(unittest.TestCase):
    def test_strictly_greater(self):
        self.assertEqual(run(rows([100, 220, 100]), [VOL]), [])
        self.assertEqual(run(rows([100, 221, 100]), [VOL]), [3])

    def test_missing_calendar_day_makes_window_incomplete(self):
        lines = [
            "2026-09-01,/a,100,0",
            "2026-09-03,/a,500,0",
            "2026-09-04,/a,100,0",
        ]
        self.assertEqual(run(lines, [VOL]), [])


class MessyData(unittest.TestCase):
    def test_empty_csv_has_no_alerts(self):
        self.assertEqual(run_output([], [SLA]), [])

    def test_unsorted_input(self):
        self.assertEqual(run(rows([310, 320])[::-1], [SLA]), [2])

    def test_bad_values_count_as_missing(self):
        for bad in ("", "abc", "nan", "inf", "-5"):
            with self.subTest(bad=bad):
                self.assertEqual(run(rows([310, bad, 310]), [SLA]), [])

    def test_bad_p95_keeps_error_rate(self):
        self.assertEqual(run(rows(["x"] * 3, [0.5] * 3), [BURN]), [3])

    def test_bad_error_rates_are_missing_without_losing_p95(self):
        for bad in ("", "abc", "nan", "inf", "-5", "1.1"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as folder:
                data_path = os.path.join(folder, "telemetry.csv")
                with open(data_path, "w") as handle:
                    handle.write(
                        "date,endpoint,p95_ms,error_rate\n"
                        + "\n".join(rows([1, 1, 1], [0.5, 0.5, bad]))
                    )

                with contextlib.redirect_stderr(io.StringIO()):
                    data = alerts.load_telemetry(data_path)

                invalid_day = alerts.date(2026, 9, 3)
                self.assertNotIn(invalid_day, data["error_rate"]["/a"])
                self.assertIn(invalid_day, data["p95_ms"]["/a"])

    def test_later_duplicate_wins(self):
        lines = rows([310, 310]) + ["2026-09-02,/a,100,0"]
        self.assertEqual(run(lines, [SLA]), [])

    def test_short_row_and_bad_date_do_not_crash(self):
        lines = rows([310, 310]) + ["not-a-date,/a,1,0", "2026-09-03"]
        self.assertEqual(run(lines, [SLA]), [2])

    def test_unknown_endpoint(self):
        self.assertEqual(run(rows([310, 310]), [dict(SLA, endpoint="/zz")]), [])

    def test_multiple_endpoints_are_evaluated_independently(self):
        lines = [
            "2026-09-01,/a,310,0", "2026-09-01,/b,50,0",
            "2026-09-02,/a,320,0", "2026-09-02,/b,50,0",
        ]
        rules = [SLA, dict(SLA, id="5", endpoint="/b")]

        self.assertEqual(run(lines, rules), [2])

class RulesAndOrder(unittest.TestCase):
    def test_all_alert_types_are_returned_chronologically(self):
        spike = dict(SPIKE, min_baseline_ms=100)
        rules = [SLA, VOL, BURN, spike]
        telemetry = rows([100, 100, 100, 250, 310, 320],
                         [0, 0, 0, 0.05, 0.05, 0.05])

        self.assertEqual(run_output(telemetry, rules), [
            "2026-09-04 2 /a pct_spike >= 25% (3d)",
            "2026-09-04 3 /a error_budget_burn > 0.015 (3d)",
            "2026-09-04 4 /a p95_volatility > 120ms (3d)",
            "2026-09-06 1 /a sla_breach > 300ms (2d)",
        ])

    def test_ids_sort_numerically_within_a_date(self):
        data = {"p95_ms": {"/a": {alerts.date(2026, 9, 1): 500}}, "error_rate": {}}
        rules = [dict(SLA, id=i, consecutive_days=1) for i in ("10", "2")]
        self.assertEqual([x.split()[1] for x in alerts.evaluate(data, rules)], ["2", "10"])

    def test_invalid_rules_are_rejected(self):
        invalid_rules = (
            dict(SLA, type="nope"),
            dict(SLA, type=[]),
            dict(SLA, type=None),
            dict(SPIKE, window_days=0),
            {"id": "9"},
            ["not a rule object"],
            dict(SLA, id=""),
            dict(SLA, id="  "),
            dict(SLA, id=1),
            dict(SLA, endpoint=""),
            dict(SLA, endpoint="  "),
            dict(SLA, endpoint=None),
        )
        for rule in invalid_rules:
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                run(rows([1]), [rule])

    def test_duplicate_rule_ids_are_rejected(self):
        rules = [SLA, dict(SLA, endpoint="/b")]

        with self.assertRaises(ValueError):
            run(rows([310, 320]), rules)


class CliIntegration(unittest.TestCase):
    def run_cli(self, *args):
        script = os.path.join(os.path.dirname(os.path.abspath(alerts.__file__)), "alerts.py")
        return subprocess.run(
            [sys.executable, script, *args],
            capture_output=True,
            text=True,
            cwd=os.path.dirname(script),
        )

    def write_inputs(self, folder, telemetry_rows, rules):
        data_path = os.path.join(folder, "telemetry.csv")
        rules_path = os.path.join(folder, "rules.json")
        with open(data_path, "w") as handle:
            handle.write("date,endpoint,p95_ms,error_rate\n" + "\n".join(telemetry_rows))
        with open(rules_path, "w") as handle:
            json.dump(rules, handle)
        return data_path, rules_path

    def test_bundled_sample_runs_with_documented_command(self):
        result = self.run_cli("telemetry.csv", "rules.json")

        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            result.stdout,
            "2026-09-03 1 /v1/payments sla_breach > 300ms (2d)\n",
        )

    def test_command_prints_alerts(self):
        with tempfile.TemporaryDirectory() as folder:
            data_path, rules_path = self.write_inputs(
                folder,
                ["2026-09-01,/a,310,0"],
                [dict(SLA, consecutive_days=1)],
            )

            result = self.run_cli(data_path, rules_path)

        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            result.stdout,
            "2026-09-01 1 /a sla_breach > 300ms (1d)\n",
        )

    def test_missing_arguments_return_usage_error(self):
        result = self.run_cli()

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("Usage:", result.stderr)

    def test_invalid_json_returns_readable_error(self):
        with tempfile.TemporaryDirectory() as folder:
            data_path, rules_path = self.write_inputs(folder, [], [])
            with open(rules_path, "w") as handle:
                handle.write("{invalid json")

            result = self.run_cli(data_path, rules_path)

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("error:", result.stderr)

    def test_missing_csv_returns_readable_error(self):
        with tempfile.TemporaryDirectory() as folder:
            missing_path = os.path.join(folder, "missing.csv")
            rules_path = os.path.join(folder, "rules.json")
            with open(rules_path, "w") as handle:
                json.dump([SLA], handle)

            result = self.run_cli(missing_path, rules_path)

        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("error:", result.stderr)
        self.assertIn("missing.csv", result.stderr)

    def test_no_alerts_produces_no_stdout(self):
        with tempfile.TemporaryDirectory() as folder:
            data_path, rules_path = self.write_inputs(
                folder,
                ["2026-09-01,/a,100,0"],
                [SLA],
            )

            result = self.run_cli(data_path, rules_path)

        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
