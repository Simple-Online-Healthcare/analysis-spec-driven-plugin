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
        self.assertEqual(palette[:2], ["#0072B2", "#B45309"])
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


if __name__ == "__main__":
    unittest.main()
