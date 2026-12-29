"""defs_status.py: when a from-scratch re-derivation of the long-range numbers is due, what it starts from, and
our own forecast record. The definitions rules themselves are covered by test_checks.Helpers."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import defs_status  # noqa: E402

PARTS = ["breadth", "quality", "reliability", "reasoning", "horizon", "autonomy", "learning", "generalization"]


def run(date, y2030=36, y2035=59, **extra):
    return {"date": date, "report": f"reports/{date}.html", "defs": "2.0", "format": 2,
            "agi": {"now": 1, "y2030": y2030, "y2035": y2035},
            "probs": {"B": {"now": 2.5, "y2030": 25, "y2035": 34}},
            "components": {k: {"status": "far"} for k in PARTS}, **extra}


class Rederive(unittest.TestCase):
    def status(self, runs, day, parts=None, forecasts=None):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "data").mkdir()
            w = lambda name, x: (root / "data" / name).write_text(json.dumps(x), encoding="utf-8")
            w("method.json", {"changelog": [{"version": "2.0", "date": "2026-10-06", "definitions": "2.0"}]})
            w("runs.json", runs)
            w("agi_components.json", {"components": [{"id": k, "status": (parts or {}).get(k, "far")} for k in PARTS]})
            if forecasts is not None:
                w("forecasts.json", {"forecasts": forecasts})
            return defs_status.status(root, day)

    def test_due_when_never_done_and_starts_from_the_published_numbers(self):
        r = self.status([run("2026-10-07"), run("2026-12-28")], "2026-12-29")["rederive"]
        self.assertTrue(r["due"])
        self.assertIsNone(r["last"])
        self.assertEqual(r["since"], "2026-10-07")
        self.assertEqual(r["standing"], {"agi": {"y2030": 36, "y2035": 59}, "B": {"now": 2.5, "y2030": 25, "y2035": 34}})

    def test_due_again_only_after_28_days_or_a_part_status_change(self):
        done = run("2026-12-29", rederivation={"since": "2026-10-07"})
        for day, parts, due in (("2026-12-30", None, False), ("2027-01-25", None, False), ("2027-01-26", None, True),
                                ("2026-12-30", {"breadth": "partial"}, True)):
            with self.subTest(day=day, parts=parts):
                r = self.status([done], day, parts)["rederive"]
                self.assertEqual((r["due"], r["last"], r["since"]), (due, "2026-12-29", "2026-12-29"))
                if parts:
                    self.assertIn("breadth", r["why"])

    def test_standing_uses_the_unrounded_ledger(self):
        led = {"agi": {"y2030": 36.4, "y2035": 59.2}, "B": {"now": 2.6, "y2030": 25.3, "y2035": 34.4}}
        r = self.status([run("2026-12-28", ledger=led)], "2026-12-29")["rederive"]
        self.assertEqual(r["standing"], led)

    def test_a_same_day_rerun_is_still_due(self):
        r = self.status([run("2026-12-28"), run("2026-12-29", rederivation={})], "2026-12-29")["rederive"]
        self.assertTrue(r["due"])

    def test_record_scores_resolved_forecasts_and_separates_passed_deadlines(self):
        fs = [{"id": "a", "p": 40, "outcome": True, "deadline": "2026-11-30"},
              {"id": "b", "p": 60, "outcome": False, "deadline": "2026-12-28"},
              {"id": "early", "p": 20, "outcome": True, "deadline": "2027-02-28"},
              {"id": "void", "p": 10, "outcome": "void", "deadline": "2026-11-01"},
              {"id": "open", "p": 30, "outcome": None, "deadline": "2027-03-01"}]
        rec = self.status([run("2026-12-28")], "2026-12-29", forecasts=fs)["record"]
        self.assertEqual(rec["resolved"], {"n": 3, "yes": 2, "meanForecast": 40, "brier": 0.453})
        self.assertEqual(rec["deadlinePassed"], {"n": 2, "yes": 1, "meanForecast": 50, "brier": 0.36})

    def test_record_is_null_without_forecasts(self):
        self.assertIsNone(self.status([run("2026-12-28")], "2026-12-29")["record"])


if __name__ == "__main__":
    unittest.main()
