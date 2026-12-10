"""Shared chart module for analysis reports.

charts_version: 1.0.0

Every chart in a report is built with this module, from saved results files, so all
reports share one palette, one size and one set of chart types. Copy this file into the
analysis folder root, beside render_visuals.py, so the pack re-runs with the version it
was built with.

    import sys
    from charts import Charts, Event

    c = Charts("visuals", check="--check" in sys.argv)
    rows = c.load("main_comparison_results.json")
    c.timeseries("weekly_rate", rows, x="week", y="rate", series="group",
                 title="Conversion fell for new customers after the price test",
                 subtitle="Customers who started checkout, Jan to Jun 2026, by week",
                 x_label="Week starting", y_label="Conversion rate (%)", percent=True,
                 events=[Event("2026-03-01", "2026-03-14", "Price test")],
                 min_count=("journeys", 100),
                 alt="Weekly conversion for new and returning customers ...")
    c.finish()

Each call writes visuals/<name>.png (for publishing), visuals/<name>.svg (with <title>
and <desc>) and visuals/<name>.data.json (the exact values plotted and the SHA-256 of
each results file they came from). With check=True nothing is written: the plotted
values are recomputed from the results files and compared with <name>.data.json, and
finish() exits non-zero on any difference. Styling changes never fail the check;
changed numbers, labels or sources always do.

Chart types and when to use them (see report-writing/references/visuals.md):
    timeseries   a measure over contiguous time (dates or days since an event)
    delta        the gap between two series over time, optionally above the series
    scatter      two measures that move together (correlation)
    bar          groups compared, or at most 3 periods (before, during, after)
    stacked_bar  a total broken into parts
    hbar         a ranked list or the steps of a funnel
There is deliberately no pie chart.

Requires matplotlib (see requirements.txt at the plugin root). No pandas.
"""

from collections import OrderedDict, namedtuple
from datetime import date, datetime, timedelta
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import textwrap
from xml.etree import ElementTree

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
from matplotlib import font_manager  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter, MaxNLocator  # noqa: E402

CHARTS_VERSION = "1.0.0"

STYLE = {
    # Okabe-Ito, the standard colour-blind-safe palette, in its usual order. Series take
    # colours in this order; use `muted` for context lines, never a palette colour.
    "palette": ["#0072B2", "#E69F00", "#009E73", "#56B4E9", "#CC79A7", "#D55E00"],
    "text": "#1F2937",
    "muted": "#6B7280",
    "background": "#FFFFFF",
    "event_fill": "#E5E7EB",
    "zero_line": "#9CA3AF",
    # 10 in at 160 dpi = 1600 px wide, the publishing width.
    "sizes": {"wide": (10, 5.6), "tall": (10, 8)},
    "dpi": 160,
    # First installed font that has a bold face. (Helvetica on macOS has none.)
    "fonts": ["Inter", "Arial", "Liberation Sans", "DejaVu Sans"],
    "font_size": {"title": 18, "subtitle": 13, "axis": 13, "tick": 12,
                  "legend": 12, "label": 12, "event": 11},
    "line_width": 2.6,
    "marker_size": 6,
    "max_series": 6,
    "direct_label_max": 4,
    "title_wrap": 72,
    "subtitle_wrap": 95,
}

Event = namedtuple("Event", "start end label", defaults=(None, ""))
Event.__doc__ = ("A known event to mark on a chart over time: a shaded band from start "
                 "to end, or a line at start when end is None, with a short label.")


class ChartError(ValueError):
    """A chart request that breaks the chart rules."""


class Rows(list):
    """Result rows that remember which saved results files they came from."""

    def __init__(self, rows, sources):
        super().__init__(rows)
        self.sources = tuple(sources)

    def where(self, **equals):
        """Rows whose columns equal the given values, keeping their sources."""
        return Rows([r for r in self if all(r.get(k) == v for k, v in equals.items())],
                    self.sources)


def _pick_font():
    bold = {f.name for f in font_manager.fontManager.ttflist
            if f.weight in ("bold", 700, 800, 900) or str(f.weight) == "700"}
    for name in STYLE["fonts"]:
        if name in bold:
            return name
    return "DejaVu Sans"


def _apply_rc():
    size = STYLE["font_size"]
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": [_pick_font()],
        "text.color": STYLE["text"],
        "axes.labelcolor": STYLE["text"],
        "axes.edgecolor": STYLE["text"],
        "axes.labelsize": size["axis"],
        "axes.grid": False,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.spines.left": False,
        "axes.facecolor": STYLE["background"],
        "figure.facecolor": STYLE["background"],
        "xtick.color": STYLE["text"],
        "ytick.color": STYLE["text"],
        "xtick.labelsize": size["tick"],
        "ytick.labelsize": size["tick"],
        "ytick.left": False,
        "legend.fontsize": size["legend"],
        "legend.frameon": False,
        "svg.hashsalt": "analysis-charts",
        "svg.fonttype": "path",
    })


# ---------------------------------------------------------------- value helpers

def _parse_time(value):
    """A date or datetime for ISO strings and date objects, else None."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if isinstance(value, str) and re.match(r"^\d{4}-\d{2}(-\d{2})?", value):
        text = value.replace("Z", "+00:00")
        if re.fullmatch(r"\d{4}-\d{2}", text):
            text += "-01"  # a month such as "2026-01"
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            try:
                return datetime.fromisoformat(text[:10])
            except ValueError:
                return None
    return None


def _is_time_axis(values):
    present = [v for v in values if v is not None]
    return bool(present) and all(_parse_time(v) is not None for v in present)


def _plot_x(value):
    parsed = _parse_time(value)
    return parsed if parsed is not None else value


def _contiguous(times):
    """True when sorted times are evenly spaced (days, weeks) or consecutive months."""
    times = sorted(times)
    if len(times) < 2:
        return True
    months = [(t.year * 12 + t.month) for t in times]
    if len({t.day for t in times}) == 1 and all(b - a == 1 for a, b in zip(months, months[1:])):
        return True
    steps = {(b - a).total_seconds() for a, b in zip(times, times[1:])}
    return len(steps) == 1


def _number(value):
    """A number, None for a missing value or NaN. Infinity is an error, not a gap."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ChartError(f"Expected a number, got {value!r}")
    if isinstance(value, (int, float)):
        number = value
    else:
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ChartError(f"Expected a number, got {value!r}") from None
    if isinstance(number, float) and math.isnan(number):
        return None
    if isinstance(number, float) and math.isinf(number):
        raise ChartError(f"Expected a finite number, got {value!r}")
    return number


def _format_number(value, _pos=None):
    if abs(value - round(value)) < 1e-9:
        return f"{int(round(value)):,}"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def _value_formatter(percent, signed=False):
    """percent=True for fractions (0.23 -> 23%), percent=100 for values already in
    percent. signed=True shows differences as +4 / 0 / -4, with the unit left to the
    axis title (for example 'percentage points')."""
    scale = 100 if percent is True else 1

    def fmt(value, _pos=None):
        text = _format_number(value * scale)
        if signed:
            return ("+" + text) if value > 0 else text.replace("-", "\u2212")
        return text + "%" if percent else text

    return FuncFormatter(fmt)


def _wrap(text, width, max_lines=None):
    lines = textwrap.wrap(str(text), width) or [""]
    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" .,") + "..."
    return "\n".join(lines)


def _category_label(value, width, month_only=False):
    parsed = _parse_time(value)
    if parsed is not None:
        return parsed.strftime("%b %Y" if month_only else "%d %b %Y").lstrip("0")
    return _wrap(value, width, max_lines=3)


def _jsonable(value):
    return json.loads(json.dumps(value, default=str, allow_nan=False))


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


MAX_GRID = 10000
_STEPS = {"day": timedelta(days=1), "week": timedelta(days=7)}


def _time_step(points, x_step):
    """The expected period for a time axis: "month", or a timedelta."""
    if x_step is not None:
        if x_step == "month":
            if not all(t.day == 1 for t in points):
                raise ChartError("x_step='month' needs every date on the 1st of its month "
                                 "(the month start), such as 2026-01-01 or 2026-01")
            return "month"
        if x_step in _STEPS:
            return _STEPS[x_step]
        raise ChartError(f"x_step for dates is 'day', 'week' or 'month', not {x_step!r}")
    if all(t.day == 1 for t in points) and len({t.time() for t in points}) == 1:
        return "month"
    if all(t.time() == points[0].time() for t in points):
        days = [(b - a).days for a, b in zip(points, points[1:])]
        if all(d % 7 == 0 for d in days):
            return _STEPS["week"]  # every gap is whole weeks: weekly data
        return _STEPS["day"]
    return None  # times of day vary: no expected period; pass x_step to fill


def _complete_periods(data, x_step=None):
    """Add every expected period missing between the first and last as None, so it is
    drawn as a gap rather than a line straight across it.

    The expected period comes from the data's unit, never from the gaps that happen to be
    there: month-start dates step by month, dates whose gaps are all whole weeks by week,
    other dates by day, and whole numbers (such as "days since") by 1. So rows for days 0,
    2 and 4 show days 1 and 3 as gaps. Pass x_step ("day", "week", "month", or a number) to
    set it yourself, for example x_step=7 for numbered weeks. Two rows for the same period
    (say "2026-01" and "2026-01-01") are an error, since one would be lost. Data with no
    expected period (fractional numbers, varying times of day), points off the grid, or a
    grid of more than MAX_GRID periods is returned unchanged.
    """
    xs = [v for xs_, _ in data.values() for v in xs_ if v is not None]
    if not xs:
        return data
    if _is_time_axis(xs):
        key = _parse_time
        points = sorted({key(v) for v in xs})
        step = _time_step(points, x_step)
        if step is None or len(points) < 2:
            return data
        if step == "month":
            first = points[0].year * 12 + points[0].month - 1
            last = points[-1].year * 12 + points[-1].month - 1
            if last - first + 1 > MAX_GRID:
                return data
            grid = [points[0].replace(year=m // 12, month=m % 12 + 1)
                    for m in range(first, last + 1)]
        else:
            span = points[-1] - points[0]
            if span % step or span // step + 1 > MAX_GRID:
                return data
            grid = [points[0] + step * i for i in range(span // step + 1)]
        sample = xs[0]

        def label(t):
            if isinstance(sample, str) and len(sample) == 7:
                return t.strftime("%Y-%m")
            if isinstance(sample, str) and len(sample) == 10:
                return t.strftime("%Y-%m-%d")
            return t.isoformat()
    elif all(isinstance(v, int) and not isinstance(v, bool) for v in xs):
        key = int
        points = sorted(set(xs))
        step = 1 if x_step is None else x_step
        if not isinstance(step, int) or isinstance(step, bool) or step < 1:
            raise ChartError(f"x_step for numbered periods is a whole number, not {step!r}")
        if len(points) < 2 or (points[-1] - points[0]) // step + 1 > MAX_GRID:
            return data
        grid = list(range(points[0], points[-1] + 1, step))

        def label(t):
            return t
    else:
        return data
    on_grid = set(grid)
    completed = OrderedDict()
    for name, (series_x, series_y) in data.items():
        present = {}
        for x, y in zip(series_x, series_y):
            k = key(x)
            if k in present:
                raise ChartError(f"Series {name!r} has two rows for the same period: "
                                 f"{present[k][0]!r} and {x!r}")
            present[k] = (x, y)
        if not set(present) <= on_grid:
            return data  # never drop a measured point to make a grid
        pairs = [present.get(g, (label(g), None)) for g in grid]
        completed[name] = ([p[0] for p in pairs], [p[1] for p in pairs])
    return completed


# ---------------------------------------------------------------- the class

class Charts:
    """Build report charts from saved results files, or check existing ones."""

    def __init__(self, out_dir="visuals", check=False, base_dir=None):
        self.out_dir = Path(out_dir)
        self.base_dir = Path(base_dir) if base_dir else self.out_dir.resolve().parent
        self.check = check
        self.failures = []
        self.done = []
        _apply_rc()

    # ------------------------------------------------------------ inputs

    def load(self, path, key="rows"):
        """Rows from a saved results file. key is a dotted path, e.g. 'statements.0.rows'."""
        file = Path(path)
        if not file.is_absolute():
            file = self.base_dir / file
        raw = file.read_bytes()
        data = json.loads(raw.decode("utf-8"))
        for part in key.split("."):
            data = data[int(part)] if isinstance(data, list) else data[part]
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise ChartError(f"{path}: '{key}' is not a list of rows")
        try:
            name = file.resolve().relative_to(self.base_dir.resolve()).as_posix()
        except ValueError:
            name = file.as_posix()
        return Rows(data, [(name, hashlib.sha256(raw).hexdigest())])

    @staticmethod
    def derive(rows, *parents):
        """Rows you computed yourself from loaded rows, keeping their sources."""
        sources = []
        for parent in parents:
            for source in getattr(parent, "sources", ()):
                if source not in sources:
                    sources.append(source)
        if not sources:
            raise ChartError("derive() needs at least one set of rows from Charts.load")
        return Rows(rows, sources)

    # ------------------------------------------------------------ chart types

    def timeseries(self, name, rows, x, y, *, title, subtitle, x_label, y_label, alt,
                   series=None, order=None, events=(), min_count=None, percent=False,
                   x_step=None, size="wide"):
        """A measure over contiguous time. Gaps stay gaps; small counts are left out.

        Every expected period between the first and last is drawn, with periods that have
        no row left as gaps. x_step sets the period when it is not the data's natural
        unit: "day", "week" or "month" for dates, a whole number for numbered periods.
        """
        self._require(title=title, subtitle=subtitle, x_label=x_label, y_label=y_label,
                      alt=alt)
        data = _complete_periods(self._extract(rows, x, y, series, min_count, order),
                                 x_step)
        payload = self._payload("timeseries", name, rows, title, subtitle, x_label,
                                y_label, alt, data, events=events, min_count=min_count,
                                percent=percent)
        if self._checked(name, payload):
            return
        fig, ax = self._figure(size, title, subtitle)
        self._lines(ax, data)
        self._events(ax, events)
        self._time_axis(ax, data)
        ax.yaxis.set_major_formatter(_value_formatter(percent))
        self._labels(ax, x_label, y_label)
        self._series_key(ax, data)
        self._save(fig, name, payload)

    def delta(self, name, rows, x, y, series, a, b, *, title, subtitle, x_label, y_label,
              alt, with_series=False, series_label=None, order=None, events=(),
              min_count=None, percent=False, x_step=None, size=None):
        """The difference a minus b over time, with a zero line.

        with_series=True adds a top panel with the two series themselves; series_label
        is then the top panel's axis title. x_step works as in timeseries().
        """
        self._require(title=title, subtitle=subtitle, x_label=x_label, y_label=y_label,
                      alt=alt)
        if with_series:
            self._require(series_label=series_label)
        data = _complete_periods(self._extract(rows, x, y, series, min_count, order),
                                 x_step)
        for key in (a, b):
            if key not in data:
                raise ChartError(f"delta: series {key!r} not found in column {series!r}")
        # Keep the series in the same order, and so the same colours, as timeseries().
        data = OrderedDict((k, v) for k, v in data.items() if k in (a, b))
        lookup = {k: dict(zip(*data[k])) for k in (a, b)}
        xs = [v for v in data[a][0] if v in lookup[b]]
        diff = [None if lookup[a][v] is None or lookup[b][v] is None
                else lookup[a][v] - lookup[b][v] for v in xs]
        delta_label = f"{a} minus {b}"
        plotted = OrderedDict([(delta_label, (xs, diff))])
        if with_series:
            plotted.update(data)
        payload = self._payload("delta", name, rows, title, subtitle, x_label, y_label,
                                alt, plotted, events=events, min_count=min_count,
                                percent=percent,
                                extra={"with_series": with_series,
                                       "series_label": series_label})
        if self._checked(name, payload):
            return
        size = size or ("tall" if with_series else "wide")
        if with_series:
            fig, (top, ax) = self._figure(size, title, subtitle, panels=2)
            self._lines(top, data)
            self._events(top, events, labels=True)
            top.yaxis.set_major_formatter(_value_formatter(percent))
            top.set_ylabel(series_label)
            self._series_key(top, data)
            plt.setp(top.get_xticklabels(), visible=False)
        else:
            fig, ax = self._figure(size, title, subtitle)
        # The difference is drawn in the text colour so it is not read as either series.
        self._lines(ax, OrderedDict([(None, (xs, diff))]), colors=[STYLE["text"]])
        ax.axhline(0, color=STYLE["zero_line"], linewidth=1.2, zorder=1)
        self._events(ax, events, labels=not with_series)
        self._time_axis(ax, plotted)
        ax.yaxis.set_major_formatter(_value_formatter(percent, signed=True))
        self._labels(ax, x_label, y_label)
        self._save(fig, name, payload)

    def scatter(self, name, rows, x, y, *, title, subtitle, x_label, y_label, alt,
                color_by=None, order=None, fit_line=False, percent=False,
                x_percent=False, size="wide"):
        """Two measures against each other, to show that they move together.

        fit_line=True draws a straight least-squares line. Put any correlation figure
        in the caption, not on the chart.
        """
        self._require(title=title, subtitle=subtitle, x_label=x_label, y_label=y_label,
                      alt=alt)
        self._require_sources(rows)
        groups = self._group(rows, color_by, order)
        points = OrderedDict()
        for key, members in groups.items():
            for row in members:
                if x not in row or y not in row:
                    raise ChartError(f"Row is missing column {x!r} or {y!r}: {sorted(row)}")
            pairs = [(_number(r[x]), _number(r[y])) for r in members]
            pairs = [p for p in pairs if p[0] is not None and p[1] is not None]
            points[key] = ([p[0] for p in pairs], [p[1] for p in pairs])
        payload = self._payload("scatter", name, rows, title, subtitle, x_label, y_label,
                                alt, points, percent=percent,
                                extra={"fit_line": fit_line, "x_percent": x_percent})
        if self._checked(name, payload):
            return
        fig, ax = self._figure(size, title, subtitle)
        for i, (key, (xs, ys)) in enumerate(points.items()):
            ax.scatter(xs, ys, s=70, color=STYLE["palette"][i], alpha=0.85,
                       edgecolor="white", linewidth=0.8, label=key, zorder=3)
        if fit_line:
            xs = [v for xs_, _ in points.values() for v in xs_]
            ys = [v for _, ys_ in points.values() for v in ys_]
            line = _least_squares(xs, ys)
            if line:
                lo, hi = min(xs), max(xs)
                ax.plot([lo, hi], [line[0] + line[1] * lo, line[0] + line[1] * hi],
                        color=STYLE["muted"], linewidth=1.6, linestyle="--", zorder=2)
        ax.spines["left"].set_visible(True)
        ax.yaxis.set_major_locator(MaxNLocator(5))
        ax.xaxis.set_major_locator(MaxNLocator(6))
        ax.yaxis.set_major_formatter(_value_formatter(percent))
        ax.xaxis.set_major_formatter(_value_formatter(x_percent))
        self._labels(ax, x_label, y_label)
        if color_by:
            self._legend(ax, len(points))
        self._save(fig, name, payload)

    def bar(self, name, rows, x, y, *, title, subtitle, y_label, alt, x_label=None,
            series=None, order=None, min_count=None, percent=False, x_is_time=None,
            size="wide"):
        """Groups compared side by side. Over time only for at most 3 periods, or for
        periods that are not contiguous; otherwise use timeseries().

        Dates (YYYY-MM-DD) and months (YYYY-MM) are recognised as time. Numbered periods
        such as "days since the email" are not: pass x_is_time=True for those, so the
        contiguous-time rule applies to them too.
        """
        self._require(title=title, subtitle=subtitle, y_label=y_label, alt=alt)
        data = self._extract(rows, x, y, series, min_count, order)
        categories = self._categories(data, x_is_time)
        payload = self._payload("bar", name, rows, title, subtitle, x_label, y_label, alt,
                                data, min_count=min_count, percent=percent)
        if self._checked(name, payload):
            return
        fig, ax = self._figure(size, title, subtitle)
        n = len(data)
        width = 0.8 / n
        for i, (key, (xs, ys)) in enumerate(data.items()):
            values = dict(zip(xs, ys))
            heights = [values.get(c) for c in categories]
            positions = [j - 0.4 + width * (i + 0.5) for j in range(len(categories))]
            ax.bar(positions, [math.nan if h is None else h for h in heights],
                   width=width * 0.92, color=STYLE["palette"][i], label=key, zorder=2)
        self._category_axis(ax, categories)
        self._value_axis(ax, percent)
        self._labels(ax, x_label, y_label)
        if series:
            self._legend(ax, n)
        self._save(fig, name, payload)

    def stacked_bar(self, name, rows, x, y, series, *, title, subtitle, y_label, alt,
                    x_label=None, order=None, percent=False, x_is_time=None,
                    size="wide"):
        """A total broken into parts. Name the denominator in the subtitle.

        Every part needs a value in every bar: a missing part would make the total look
        smaller with no sign of it, so a gap is an error. Give a real 0 where it is zero.
        There is no min_count here for the same reason; leave a small group out of the
        chart, or use bar(), which can show a gap.
        """
        self._require(title=title, subtitle=subtitle, y_label=y_label, alt=alt)
        data = self._extract(rows, x, y, series, None, order)
        categories = self._categories(data, x_is_time)
        for key, (xs, ys) in data.items():
            values = dict(zip(xs, ys))
            gaps = [c for c in categories if values.get(c) is None]
            if gaps:
                raise ChartError(f"stacked_bar: part {key!r} has no value for {gaps}. A "
                                 "stack cannot have a gap; give a real 0 where it is "
                                 "zero, or use bar().")
        payload = self._payload("stacked_bar", name, rows, title, subtitle, x_label,
                                y_label, alt, data, percent=percent)
        if self._checked(name, payload):
            return
        fig, ax = self._figure(size, title, subtitle)
        bottoms = [0.0] * len(categories)
        for i, (key, (xs, ys)) in enumerate(data.items()):
            values = dict(zip(xs, ys))
            heights = [values[c] for c in categories]
            ax.bar(range(len(categories)), heights, bottom=bottoms, width=0.7,
                   color=STYLE["palette"][i], edgecolor="white", linewidth=1,
                   label=key, zorder=2)
            bottoms = [b + h for b, h in zip(bottoms, heights)]
        self._category_axis(ax, categories)
        self._value_axis(ax, percent)
        self._labels(ax, x_label, y_label)
        self._legend(ax, len(data))
        self._save(fig, name, payload)

    def hbar(self, name, rows, label, value, *, title, subtitle, x_label, alt,
             sort=True, highlight=(), min_count=None, percent=False, size=None):
        """A ranked list or funnel steps, with categories down the side. x_label is the
        value axis title. highlight names categories drawn in the second colour."""
        self._require(title=title, subtitle=subtitle, x_label=x_label, alt=alt)
        data = self._extract(rows, label, value, None, min_count, None)
        labels, values = data[None]
        pairs = list(zip(labels, values))
        if sort:
            pairs.sort(key=lambda p: -math.inf if p[1] is None else p[1], reverse=True)
        plotted = OrderedDict([(None, ([p[0] for p in pairs], [p[1] for p in pairs]))])
        payload = self._payload("hbar", name, rows, title, subtitle, x_label, None, alt,
                                plotted, min_count=min_count, percent=percent,
                                extra={"highlight": list(highlight)})
        if self._checked(name, payload):
            return
        size = size or ("tall" if len(pairs) > 8 else "wide")
        fig, ax = self._figure(size, title, subtitle)
        colors = [STYLE["palette"][1] if p[0] in highlight else STYLE["palette"][0]
                  for p in pairs]
        ax.barh(range(len(pairs)), [math.nan if p[1] is None else p[1] for p in pairs],
                color=colors, height=0.7, zorder=2)
        ax.set_yticks(range(len(pairs)))
        ax.set_yticklabels([_category_label(p[0], 28) for p in pairs])
        ax.invert_yaxis()
        ax.tick_params(axis="y", length=0)
        ax.spines["left"].set_visible(True)
        ax.spines["bottom"].set_visible(False)
        ax.xaxis.set_major_locator(MaxNLocator(5))
        ax.xaxis.set_major_formatter(_value_formatter(percent))
        ax.set_xlim(left=0)
        ax.set_xlabel(x_label)
        self._save(fig, name, payload)

    # ------------------------------------------------------------ finishing

    def finish(self, exit=True):
        """Report what was written or checked. Exits 1 on any check failure."""
        verb = "checked" if self.check else "wrote"
        for name in self.done:
            print(f"{verb}: {name}")
        for failure in self.failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        if self.failures and exit:
            sys.exit(1)
        return not self.failures

    # ------------------------------------------------------------ internals

    @staticmethod
    def _require(**fields):
        missing = [k for k, v in fields.items() if not (isinstance(v, str) and v.strip())]
        if missing:
            raise ChartError("Every chart needs: " + ", ".join(missing))

    @staticmethod
    def _group(rows, column, order):
        groups = OrderedDict()
        for row in rows:
            groups.setdefault(row.get(column) if column else None, []).append(row)
        if order:
            unknown = [k for k in order if k not in groups]
            if unknown:
                raise ChartError(f"order names series not in the data: {unknown}")
            groups = OrderedDict((k, groups[k]) for k in
                                 list(order) + [k for k in groups if k not in order])
        if len(groups) > STYLE["max_series"]:
            raise ChartError(f"{len(groups)} series; at most {STYLE['max_series']} per "
                             "chart. Combine the smallest into 'Other' or split the chart.")
        return groups

    @staticmethod
    def _require_sources(rows):
        if not getattr(rows, "sources", None):
            raise ChartError("Load rows with Charts.load (or Charts.derive) so the chart "
                             "traces to a saved results file")

    def _extract(self, rows, x, y, series, min_count, order):
        self._require_sources(rows)
        data = OrderedDict()
        for key, members in self._group(rows, series, order).items():
            xs, ys, seen = [], [], set()
            for row in members:
                if x not in row or y not in row:
                    raise ChartError(f"Row is missing column {x!r} or {y!r}: {sorted(row)}")
                if row[x] in seen:
                    raise ChartError(f"Two rows for {x}={row[x]!r} in series {key!r}")
                seen.add(row[x])
                value = _number(row[y])
                if min_count:
                    if min_count[0] not in row:
                        raise ChartError(f"min_count column {min_count[0]!r} is not in the "
                                         f"rows: {sorted(row)}")
                    count = _number(row[min_count[0]])
                    if count is None or count < min_count[1]:
                        value = None
                xs.append(row[x])
                ys.append(value)
            data[key] = (xs, ys)
        return data

    @staticmethod
    def _categories(data, x_is_time):
        categories = []
        for xs, _ in data.values():
            for v in xs:
                if v not in categories:
                    categories.append(v)
        time_axis = _is_time_axis(categories) if x_is_time is None else x_is_time
        if time_axis and len(categories) > 3:
            times = [_parse_time(v) for v in categories]
            if None not in times:
                contiguous = _contiguous(times)
            elif all(isinstance(v, int) and not isinstance(v, bool) for v in categories):
                steps = {b - a for a, b in zip(sorted(categories), sorted(categories)[1:])}
                contiguous = len(steps) == 1
            else:
                contiguous = True  # time we cannot read: assume the worst
            if contiguous:
                raise ChartError(f"{len(categories)} contiguous time periods as bars. Plot "
                                 "time as time: use timeseries(). Bars over time are for at "
                                 "most 3 periods or periods that are not contiguous.")
        if time_axis:
            categories.sort(key=lambda v: _parse_time(v) or v)
        return categories

    def _payload(self, kind, name, rows, title, subtitle, x_label, y_label, alt, data,
                 events=(), min_count=None, percent=False, extra=None):
        payload = {
            "charts_version": CHARTS_VERSION,
            "chart": kind,
            "name": name,
            "title": title,
            "subtitle": subtitle,
            "x_label": x_label,
            "y_label": y_label,
            "alt": alt,
            "sources": [{"file": f, "sha256": h} for f, h in rows.sources],
            "series": [{"name": k, "x": xs, "y": ys} for k, (xs, ys) in data.items()],
            "events": [list(e) for e in events],
            "min_count": list(min_count) if min_count else None,
            # The value units (0.23 shown as 23%, or as 0.23): a change here is a change
            # to what the reader sees, so it is checked like a number.
            "percent": percent,
        }
        payload.update(extra or {})
        return _jsonable(payload)

    def _paths(self, name):
        if name in self.done:
            raise ChartError(f"Chart name {name!r} used twice")
        if not re.match(r"^[a-z0-9][a-z0-9_-]*$", name):
            raise ChartError(f"Chart name {name!r}: use lowercase letters, digits, - and _")
        return {ext: self.out_dir / f"{name}.{ext}" for ext in ("png", "svg", "data.json")}

    def _checked(self, name, payload):
        """In check mode, compare and return True. In build mode, return False."""
        if not self.check:
            return False
        paths = self._paths(name)
        self.done.append(name)
        missing = [p.name for p in paths.values() if not p.exists()]
        if missing:
            self.failures.append(f"{name}: missing {', '.join(missing)}")
            return True
        saved = json.loads(paths["data.json"].read_text(encoding="utf-8"))
        # Styling never fails the check: the version and the image hashes are compared
        # separately below, not as data.
        ignore = {"charts_version", "files"}
        for key in sorted(set(saved) | set(payload)):
            if key not in ignore and saved.get(key) != payload.get(key):
                self.failures.append(f"{name}: '{key}' differs from the saved results "
                                     "(re-render, or check the results version mapped "
                                     "in evidence_index.md)")
        recorded = saved.get("files") or {}
        for ext in ("png", "svg"):
            if recorded.get(ext) != _sha256(paths[ext]):
                self.failures.append(f"{name}: {name}.{ext} is not the image this render "
                                     "wrote (replaced or edited afterwards); re-render")
        problem = svg_problem(paths["svg"].read_text(encoding="utf-8"))
        if problem:
            self.failures.append(f"{name}: {problem}")
        return True

    def _figure(self, size, title, subtitle, panels=1):
        title_text = _wrap(title, STYLE["title_wrap"])
        subtitle_text = _wrap(subtitle, STYLE["subtitle_wrap"])
        width, height = STYLE["sizes"][size]
        header = (0.32 * title_text.count("\n") + 0.42
                  + 0.24 * (subtitle_text.count("\n") + 1) + 0.2)
        if panels == 2:
            fig, axes = plt.subplots(2, 1, figsize=(width, height), sharex=True,
                                     gridspec_kw={"height_ratios": [2, 1]})
        else:
            fig, axes = plt.subplots(figsize=(width, height))
        fig.set_layout_engine("constrained", rect=(0, 0, 1, 1 - header / height),
                              h_pad=0.1, w_pad=0.1)
        left = 0.25 / width
        fig.text(left, 1 - 0.18 / height, title_text, ha="left", va="top",
                 fontsize=STYLE["font_size"]["title"], fontweight="bold")
        fig.text(left, 1 - (0.18 + 0.42 + 0.32 * title_text.count("\n")) / height,
                 subtitle_text, ha="left", va="top",
                 fontsize=STYLE["font_size"]["subtitle"], color=STYLE["muted"])
        return fig, axes

    @staticmethod
    def _lines(ax, data, colors=None):
        for i, (key, (xs, ys)) in enumerate(data.items()):
            color = (colors or STYLE["palette"])[i]
            px = [_plot_x(v) for v in xs]
            py = [math.nan if v is None else v for v in ys]
            ax.plot(px, py, color=color, linewidth=STYLE["line_width"], label=key,
                    solid_capstyle="round", zorder=3)
            lone = [j for j, v in enumerate(py) if not math.isnan(v)
                    and (j == 0 or math.isnan(py[j - 1]))
                    and (j == len(py) - 1 or math.isnan(py[j + 1]))]
            if lone:
                ax.scatter([px[j] for j in lone], [py[j] for j in lone], color=color,
                           s=STYLE["marker_size"] ** 2, zorder=3)

    @staticmethod
    def _events(ax, events, labels=True):
        for event in events:
            start = _plot_x(event.start)
            if event.end is None:
                ax.axvline(start, color=STYLE["muted"], linewidth=1.2, linestyle="--",
                           zorder=1)
            else:
                ax.axvspan(start, _plot_x(event.end), color=STYLE["event_fill"],
                           linewidth=0, zorder=0)
            if labels and event.label:
                ax.annotate(event.label, xy=(start, 1), xycoords=("data", "axes fraction"),
                            xytext=(4, -4), textcoords="offset points", ha="left",
                            va="top", fontsize=STYLE["font_size"]["event"],
                            color=STYLE["muted"])

    @staticmethod
    def _time_axis(ax, data):
        xs = [v for xs_, _ in data.values() for v in xs_]
        if _is_time_axis(xs):
            locator = mdates.AutoDateLocator(minticks=3, maxticks=8)
            ax.xaxis.set_major_locator(locator)
            ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
        else:
            ax.xaxis.set_major_locator(MaxNLocator(8, integer=True))
            ax.xaxis.set_major_formatter(FuncFormatter(_format_number))
        ax.yaxis.set_major_locator(MaxNLocator(5))

    @staticmethod
    def _labels(ax, x_label, y_label):
        if x_label:
            ax.set_xlabel(x_label)
        if y_label:
            ax.set_ylabel(y_label)

    def _series_key(self, ax, data):
        """Direct labels at the end of each line for a few series, else a legend."""
        named = [k for k in data if k is not None]
        if not named:
            return
        if len(data) > STYLE["direct_label_max"]:
            self._legend(ax, len(data))
            return
        ends = []
        for i, (key, (xs, ys)) in enumerate(data.items()):
            last = [(x, y) for x, y in zip(xs, ys) if y is not None]
            if last:
                ends.append((i, key, _plot_x(last[-1][0]), last[-1][1]))
        # Push labels apart vertically so ends that meet do not overlap.
        ax.figure.canvas.draw()
        gap = STYLE["font_size"]["label"] * 1.5 * ax.figure.dpi / 72
        placed = []
        for end in ends:
            x = mdates.date2num(end[2]) if isinstance(end[2], datetime) else end[2]
            placed.append((ax.transData.transform((x, end[3]))[1], end))
        placed.sort(key=lambda p: p[0])
        positions = []
        for py, _ in placed:
            positions.append(max(py, positions[-1] + gap) if positions else py)
        for (py, (i, key, x, y)), target in zip(placed, positions):
            ax.annotate(str(key), xy=(x, y), xytext=(8, target - py),
                        textcoords="offset pixels", va="center", ha="left",
                        fontsize=STYLE["font_size"]["label"], color=STYLE["palette"][i],
                        fontweight="bold", annotation_clip=False)

    @staticmethod
    def _legend(ax, n):
        ax.legend(loc="lower left", bbox_to_anchor=(0, 1.05), ncol=min(n, 4),
                  handlelength=1.2, borderaxespad=0)

    @staticmethod
    def _category_axis(ax, categories):
        times = [_parse_time(c) for c in categories]
        month_only = None not in times and all(t.day == 1 for t in times)
        ax.set_xticks(range(len(categories)))
        ax.set_xticklabels([_category_label(c, 18, month_only) for c in categories])
        ax.tick_params(axis="x", length=0)

    @staticmethod
    def _value_axis(ax, percent):
        # Size the axis from the bars themselves, not matplotlib's padded limits, so a
        # stack that adds up to 100% ends at 100%, not at the next tick above it.
        low, high = ax.dataLim.y0, ax.dataLim.y1
        locator = MaxNLocator(5)
        ticks = locator.tick_values(min(0, low), max(0, high))
        # End the axis on a tick so the tallest bar sits under a labelled value.
        ax.set_ylim(min(0, ticks[0]) if low < 0 else 0,
                    ticks[-1] if high > 0 else 0)
        ax.axhline(0, color=STYLE["text"], linewidth=1, zorder=3)
        ax.spines["bottom"].set_visible(False)
        ax.yaxis.set_major_locator(locator)
        ax.yaxis.set_major_formatter(_value_formatter(percent))

    def _save(self, fig, name, payload):
        paths = self._paths(name)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        fig.savefig(paths["png"], dpi=STYLE["dpi"], metadata={"Software": None})
        fig.savefig(paths["svg"], metadata={"Date": None, "Creator": None})
        plt.close(fig)
        svg = _add_svg_text(paths["svg"].read_text(encoding="utf-8"),
                            payload["title"], payload["alt"])
        problem = svg_problem(svg)
        if problem:
            raise ChartError(f"{name}: {problem}")
        paths["svg"].write_text(svg, encoding="utf-8")
        saved = dict(payload, files={ext: _sha256(paths[ext]) for ext in ("png", "svg")})
        paths["data.json"].write_text(json.dumps(saved, indent=2, ensure_ascii=False,
                                                 allow_nan=False) + "\n", encoding="utf-8")
        self.done.append(name)


def _least_squares(xs, ys):
    n = len(xs)
    if n < 2:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return my - slope * mx, slope


def _escape(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _add_svg_text(svg, title, desc):
    """Put the accessible <title> and <desc> first inside the root <svg> element."""
    match = re.search(r"<svg\b[^>]*>", svg)
    if not match:
        raise ChartError("Rendered SVG has no <svg> element")
    block = f"\n <title>{_escape(title)}</title>\n <desc>{_escape(desc)}</desc>"
    return svg[:match.end()] + block + svg[match.end():]


def _local(name):
    """An XML tag or attribute name without its namespace, in lower case."""
    return name.rsplit("}", 1)[-1].lower() if isinstance(name, str) else ""


_EXTERNAL_URL = re.compile(r"""url\(\s*["']?(?!#)""", re.IGNORECASE)


def svg_problem(svg):
    """A description of active or external content in an SVG, or None if it is clean.

    Elements and attributes are inspected after parsing, so chart text such as a title
    reading "onboarding=" is not mistaken for an event handler.
    """
    if re.search(r"<!ENTITY", svg, re.IGNORECASE):
        return "SVG declares XML entities"
    try:
        root = ElementTree.fromstring(svg)
    except ElementTree.ParseError as exc:
        return f"SVG is not well-formed XML: {exc}"
    for element in root.iter():
        tag = _local(element.tag)
        if tag == "script":
            return "SVG contains a <script> element"
        if tag == "foreignobject":
            return "SVG contains a <foreignObject> element"
        if tag == "style" and _EXTERNAL_URL.search(element.text or ""):
            return "SVG style references external content"
        for attribute, value in element.attrib.items():
            name = _local(attribute)
            if name.startswith("on"):
                return "SVG contains an event handler attribute"
            if name == "href" and not value.startswith("#"):
                return f"SVG references external content: {value[:60]}"
            if _EXTERNAL_URL.search(value):
                return f"SVG references external content in {name}"
    children = {_local(child.tag) for child in root}
    if "title" not in children or "desc" not in children:
        return "SVG is missing its <title> or <desc>"
    return None
