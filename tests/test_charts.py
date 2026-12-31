"""Behaviour of the shared chart module. Skipped when matplotlib is not installed.
"""
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]

try:
    import matplotlib  # noqa: F401
    HAVE_MPL = True
except ImportError:
    HAVE_MPL = False


def load_charts():
    spec = importlib.util.spec_from_file_location(
        "charts", ROOT / "skills/report-writing/scripts/charts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LABELS = dict(title="A title that states the finding",
              subtitle="Placeholder population, placeholder period",
              y_label="Rate (%)", alt="Placeholder description")


@unittest.skipUnless(HAVE_MPL, "matplotlib not installed")
class ChartsTests(unittest.TestCase):
    def setUp(self):
        self.charts = load_charts()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.weekly = [{"week": f"2026-01-{d:02d}", "group": g, "rate": r, "n": n}
                       for d, n in ((5, 500), (12, 20), (19, 500), (26, 500))
                       for g, r in (("A", 0.3), ("B", 0.4))]
        self.write("weekly_results.json", self.weekly)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, rows):
        (self.dir / name).write_text(json.dumps({"rows": rows}), encoding="utf-8")

    def make(self, check=False):
        return self.charts.Charts(self.dir / "visuals", check=check)

    def build_timeseries(self, c):
        c.timeseries("weekly", c.load("weekly_results.json"), x="week", y="rate",
                     series="group", x_label="Week starting", percent=True,
                     min_count=("n", 100), **LABELS)

    def test_there_is_no_pie_chart(self):
        names = {n.lower() for n in dir(self.charts.Charts)}
        self.assertFalse({n for n in names if "pie" in n or "donut" in n})

    def test_bars_refuse_contiguous_time_but_allow_three_periods(self):
        c = self.make()
        rows = c.load("weekly_results.json")
        with self.assertRaisesRegex(self.charts.ChartError, "timeseries"):
            c.bar("weekly_bars", rows, x="week", y="rate", series="group", **LABELS)
        three = self.charts.Charts.derive(
            [r for r in rows if r["week"] != "2026-01-26"], rows)
        c.bar("three_weeks", three, x="week", y="rate", series="group", **LABELS)
        months = self.charts.Charts.derive(
            [{"month": f"2026-{m:02d}-01", "rate": 0.1} for m in (1, 2, 3, 4)], rows)
        with self.assertRaises(self.charts.ChartError):
            c.bar("months", months, x="month", y="rate", **LABELS)
        gaps = self.charts.Charts.derive(
            [{"month": f"2026-{m:02d}-01", "rate": 0.1} for m in (1, 2, 6, 11)], rows)
        c.bar("gaps", gaps, x="month", y="rate", **LABELS)

    def test_required_labels(self):
        c = self.make()
        rows = c.load("weekly_results.json")
        for missing in ("y_label", "subtitle", "alt", "title"):
            labels = dict(LABELS, **{missing: ""})
            with self.subTest(missing=missing), self.assertRaises(self.charts.ChartError):
                c.timeseries(f"no_{missing}", rows, x="week", y="rate", series="group",
                             x_label="Week starting", **labels)

    def test_rows_must_trace_to_a_results_file(self):
        with self.assertRaisesRegex(self.charts.ChartError, "Charts.load"):
            self.make().timeseries("x", [{"week": "2026-01-05", "rate": 1}], x="week",
                                   y="rate", x_label="Week", **LABELS)

    def test_small_counts_become_gaps_not_zero(self):
        c = self.make()
        self.build_timeseries(c)
        data = json.loads((self.dir / "visuals/weekly.data.json").read_text())
        self.assertEqual(data["series"][0]["y"], [0.3, None, 0.3, 0.3])
        self.assertEqual(data["sources"][0]["file"], "weekly_results.json")

    def test_check_passes_then_fails_on_a_changed_number(self):
        self.build_timeseries(self.make())
        c = self.make(check=True)
        self.build_timeseries(c)
        self.assertTrue(c.finish(exit=False))
        self.weekly[0]["rate"] = 0.31
        self.write("weekly_results.json", self.weekly)
        c = self.make(check=True)
        self.build_timeseries(c)
        self.assertFalse(c.finish(exit=False))
        self.assertTrue(any("'series'" in f for f in c.failures))
        self.assertTrue(any("'sources'" in f for f in c.failures))

    def test_check_writes_nothing(self):
        c = self.make(check=True)
        self.build_timeseries(c)
        self.assertFalse(c.finish(exit=False))
        self.assertFalse((self.dir / "visuals").exists())

    def test_svg_is_accessible_and_inert(self):
        self.build_timeseries(self.make())
        svg = (self.dir / "visuals/weekly.svg").read_text()
        self.assertIn(f"<title>{LABELS['title']}</title>", svg)
        self.assertIn(f"<desc>{LABELS['alt']}</desc>", svg)
        self.assertIsNone(self.charts.svg_problem(svg))
        for bad in ('<script>x</script>', '<image href="https://x.y/a.png"/>',
                    '<foreignObject/>', '<rect onload="x"/>'):
            with self.subTest(bad=bad):
                self.assertIsNotNone(self.charts.svg_problem(svg.replace("</svg>", bad + "</svg>")))

    def test_palette_and_publishing_width(self):
        palette = self.charts.STYLE["palette"]
        self.assertEqual(palette, ["#0072B2", "#E69F00", "#009E73", "#56B4E9", "#CC79A7",
                                   "#D55E00"])
        self.build_timeseries(self.make())
        header = (self.dir / "visuals/weekly.png").read_bytes()[16:24]
        self.assertEqual(struct.unpack(">II", header)[0], 1600)

    def test_too_many_series(self):
        rows = [{"week": "2026-01-05", "group": str(i), "rate": 1} for i in range(7)]
        self.write("many_results.json", rows)
        c = self.make()
        with self.assertRaisesRegex(self.charts.ChartError, "at most 6"):
            c.timeseries("many", c.load("many_results.json"), x="week", y="rate",
                         series="group", x_label="Week", **LABELS)

    def test_delta_values(self):
        c = self.make()
        c.delta("gap", c.load("weekly_results.json"), x="week", y="rate", series="group",
                a="B", b="A", x_label="Week starting", percent=True,
                min_count=("n", 100), **LABELS)
        data = json.loads((self.dir / "visuals/gap.data.json").read_text())
        diff = data["series"][0]
        self.assertEqual(diff["name"], "B minus A")
        self.assertEqual([None if v is None else round(v, 6) for v in diff["y"]],
                         [0.1, None, 0.1, 0.1])

    # Review fixes on PR #5 ------------------------------------------------------

    def test_months_written_yyyy_mm_count_as_time(self):
        rows = [{"month": f"2026-{m:02d}", "rate": 0.1} for m in range(1, 13)]
        self.write("monthly_results.json", rows)
        c = self.make()
        with self.assertRaisesRegex(self.charts.ChartError, "timeseries"):
            c.bar("months", c.load("monthly_results.json"), x="month", y="rate", **LABELS)

    def test_numbered_periods_follow_the_time_rule_when_declared(self):
        rows = [{"day": d, "rate": 0.1} for d in (0, 1, 2, 3, 4)]
        self.write("days_results.json", rows)
        c = self.make()
        loaded = c.load("days_results.json")
        with self.assertRaisesRegex(self.charts.ChartError, "timeseries"):
            c.bar("days", loaded, x="day", y="rate", x_is_time=True, **LABELS)
        spread = self.charts.Charts.derive(
            [{"day": d, "rate": 0.1} for d in (1, 7, 30, 90)], loaded)
        c.bar("spread", spread, x="day", y="rate", x_is_time=True, **LABELS)

    def test_non_finite_numbers(self):
        number = self.charts._number
        self.assertIsNone(number(float("nan")))
        self.assertIsNone(number("nan"))
        for bad in (float("inf"), "inf", "-Infinity"):
            with self.subTest(bad=bad), self.assertRaises(self.charts.ChartError):
                number(bad)

    def test_scatter_checks_sources_and_columns(self):
        c = self.make()
        with self.assertRaisesRegex(self.charts.ChartError, "Charts.load"):
            c.scatter("plain", [{"a": 1, "b": 2}], x="a", y="b", x_label="A", **LABELS)
        rows = c.load("weekly_results.json")
        with self.assertRaisesRegex(self.charts.ChartError, "missing column"):
            c.scatter("typo", rows, x="rat", y="n", x_label="Rate", **LABELS)

    def test_stacked_bar_refuses_gaps_but_keeps_real_zeros(self):
        rows = [{"plan": p, "part": s, "share": v} for p, s, v in (
            ("Monthly", "Kept", 0.6), ("Monthly", "Paused", 0.0), ("Monthly", "Left", 0.4),
            ("Yearly", "Kept", 0.8), ("Yearly", "Left", 0.2))]
        self.write("stack_results.json", rows)
        c = self.make()
        loaded = c.load("stack_results.json")
        with self.assertRaisesRegex(self.charts.ChartError, "gap"):
            c.stacked_bar("gappy", loaded, x="plan", y="share", series="part", **LABELS)
        whole = self.charts.Charts.derive(
            rows + [{"plan": "Yearly", "part": "Paused", "share": 0}], loaded)
        c.stacked_bar("whole", whole, x="plan", y="share", series="part", **LABELS)

    def test_min_count_column_must_exist(self):
        c = self.make()
        with self.assertRaisesRegex(self.charts.ChartError, "min_count column"):
            c.timeseries("typo", c.load("weekly_results.json"), x="week", y="rate",
                         series="group", x_label="Week", min_count=("journeys", 100),
                         **LABELS)

    def test_check_fails_when_the_units_change(self):
        self.build_timeseries(self.make())
        c = self.make(check=True)
        c.timeseries("weekly", c.load("weekly_results.json"), x="week", y="rate",
                     series="group", x_label="Week starting", percent=False,
                     min_count=("n", 100), **LABELS)
        self.assertFalse(c.finish(exit=False))
        self.assertTrue(any("'percent'" in f for f in c.failures))

    def test_missing_periods_become_gaps(self):
        rows = [{"week": w, "rate": 0.2} for w in ("2026-01-05", "2026-01-12", "2026-01-26")]
        self.write("holey_results.json", rows)
        c = self.make()
        c.timeseries("holey", c.load("holey_results.json"), x="week", y="rate",
                     x_label="Week starting", **LABELS)
        data = json.loads((self.dir / "visuals/holey.data.json").read_text())
        self.assertEqual(data["series"][0]["x"],
                         ["2026-01-05", "2026-01-12", "2026-01-19", "2026-01-26"])
        self.assertEqual(data["series"][0]["y"], [0.2, 0.2, None, 0.2])
        months = [{"m": m, "rate": 0.1} for m in ("2026-01", "2026-02", "2026-04")]
        self.write("months_results.json", months)
        c.timeseries("months", c.load("months_results.json"), x="m", y="rate",
                     x_label="Month", **LABELS)
        data = json.loads((self.dir / "visuals/months.data.json").read_text())
        self.assertEqual(data["series"][0]["x"], ["2026-01", "2026-02", "2026-03", "2026-04"])
        self.assertEqual(data["series"][0]["y"], [0.1, 0.1, None, 0.1])

    def complete(self, rows, x_step=None):
        """The x and y of the one series after period completion."""
        data = self.charts.OrderedDict([(None, ([r[0] for r in rows], [r[1] for r in rows]))])
        return self.charts._complete_periods(data, x_step)[None]

    def test_dates_not_whole_weeks_apart_are_filled_by_day(self):
        xs, ys = self.complete([("2026-01-05", 1), ("2026-01-08", 2), ("2026-01-09", 3)])
        self.assertEqual(xs, ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08",
                              "2026-01-09"])
        self.assertEqual(ys, [1, None, None, 2, 3])

    def test_numbered_periods_use_the_expected_step_not_the_smallest_gap(self):
        xs, ys = self.complete([(0, 1), (2, 2), (4, 3)])
        self.assertEqual(xs, [0, 1, 2, 3, 4])
        self.assertEqual(ys, [1, None, 2, None, 3])
        xs, _ = self.complete([(0, 1), (14, 2), (21, 3)], x_step=7)
        self.assertEqual(xs, [0, 7, 14, 21])
        with self.assertRaises(self.charts.ChartError):
            self.complete([(0, 1), (2, 2)], x_step=0)

    def test_x_step_overrides_dates(self):
        xs, ys = self.complete([("2026-01-05", 1), ("2026-01-19", 2)], x_step="day")
        self.assertEqual(len(xs), 15)
        with self.assertRaises(self.charts.ChartError):
            self.complete([("2026-01-05", 1), ("2026-01-19", 2)], x_step="fortnight")
        with self.assertRaisesRegex(self.charts.ChartError, "1st of its month"):
            self.complete([("2026-01-31", 1), ("2026-03-31", 2)], x_step="month")
        xs, ys = self.complete([("2026-01-01", 1), ("2026-03-01", 2)], x_step="month")
        self.assertEqual((xs, ys), (["2026-01-01", "2026-02-01", "2026-03-01"], [1, None, 2]))

    def test_huge_grids_are_refused_before_they_are_built(self):
        rows = [(0, 1), (1, 2), (100_000_000, 3)]
        self.assertEqual(self.complete(rows), ([0, 1, 100_000_000], [1, 2, 3]))
        dates = [("1900-01-01", 1), ("2026-01-01", 2), ("2026-01-02", 3)]
        self.assertEqual(self.complete(dates)[0], [d for d, _ in dates])

    def test_two_rows_for_the_same_period_are_an_error(self):
        with self.assertRaisesRegex(self.charts.ChartError, "same period"):
            self.complete([("2026-01", 1), ("2026-01-01", 9), ("2026-02", 2)])

    def test_points_with_no_expected_period_are_not_filled(self):
        rows = [("2026-01-05T09:00:00", 1), ("2026-01-05T17:30:00", 2),
                ("2026-01-07T09:00:00", 3)]
        self.assertEqual(self.complete(rows)[0], [r[0] for r in rows])
        fractions = [(0.5, 1), (1.5, 2), (3.5, 3)]
        self.assertEqual(self.complete(fractions)[0], [0.5, 1.5, 3.5])

    def test_check_needs_only_the_data_file(self):
        # Images are build outputs and are not committed: a clean checkout has only
        # .data.json, and the check must still pass, and still fail on a changed number.
        self.build_timeseries(self.make())
        for ext in ("png", "svg"):
            (self.dir / f"visuals/weekly.{ext}").unlink()
        c = self.make(check=True)
        self.build_timeseries(c)
        self.assertTrue(c.finish(exit=False), c.failures)
        self.weekly[0]["rate"] = 0.31
        self.write("weekly_results.json", self.weekly)
        c = self.make(check=True)
        self.build_timeseries(c)
        self.assertFalse(c.finish(exit=False))
        self.assertTrue(any("'series'" in f for f in c.failures))

    def test_data_file_holds_no_image_hashes(self):
        self.build_timeseries(self.make())
        data = json.loads((self.dir / "visuals/weekly.data.json").read_text())
        self.assertNotIn("files", data)
        self.assertEqual(data["charts_version"], self.charts.CHARTS_VERSION)

    def test_check_accepts_a_data_file_with_old_image_hashes(self):
        # charts.py 1.0.0 recorded image hashes in .data.json; those packs still check.
        self.build_timeseries(self.make())
        path = self.dir / "visuals/weekly.data.json"
        data = json.loads(path.read_text())
        data["files"] = {"png": "0" * 64, "svg": "0" * 64}
        path.write_text(json.dumps(data))
        c = self.make(check=True)
        self.build_timeseries(c)
        self.assertTrue(c.finish(exit=False), c.failures)

    def test_check_still_rejects_an_unsafe_svg_on_disk(self):
        self.build_timeseries(self.make())
        svg = self.dir / "visuals/weekly.svg"
        svg.write_text(svg.read_text().replace("</svg>", "<script>x</script></svg>"))
        c = self.make(check=True)
        self.build_timeseries(c)
        self.assertFalse(c.finish(exit=False))

    def test_restyle_does_not_fail_the_check(self):
        self.build_timeseries(self.make())
        self.charts.STYLE["palette"] = list(reversed(self.charts.STYLE["palette"]))
        self.build_timeseries(self.make())  # a restyle re-renders the images
        c = self.make(check=True)
        self.build_timeseries(c)
        self.assertTrue(c.finish(exit=False), c.failures)

    def test_event_handler_check_reads_attributes_not_text(self):
        c = self.make()
        c.timeseries("words", c.load("weekly_results.json"), x="week", y="rate",
                     series="group", x_label="Week", min_count=("n", 100),
                     title="Onboarding= and onload= in a title are just words",
                     subtitle=LABELS["subtitle"], y_label=LABELS["y_label"],
                     alt="A description mentioning onclick=")
        svg = (self.dir / "visuals/words.svg").read_text()
        self.assertIsNone(self.charts.svg_problem(svg))
        for bad in ('<rect onclick="x"/>', '<use xlink:href="https://x.y/a#b"/>',
                    '<rect style="fill:url(https://x.y/p)"/>'):
            with self.subTest(bad=bad):
                self.assertIsNotNone(
                    self.charts.svg_problem(svg.replace("</svg>", bad + "</svg>")))
        self.assertIsNotNone(self.charts.svg_problem(
            '<!DOCTYPE s [<!ENTITY a "x">]><svg xmlns="http://www.w3.org/2000/svg"/>'))


if __name__ == "__main__":
    unittest.main()
