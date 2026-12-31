# Visuals

Every report has at least `max(1, Profile minimum)` visuals. Most
readers are non-technical, so a good picture is often what carries the finding. A table
alone does not count toward the minimum.

## Choose the visual in Design, not after

The **visual brief** is part of the agreed design. Decide what picture answers the
question before the analysis queries run, so they return the data it needs. Read-only
exploration may inform this choice during Design. For each visual the brief states the
**claim it carries** (one sentence, usually its title), the **chart function** that shows
it, and the results it needs.

### Chart-type rules

1. **Never a pie chart.** Use a stacked bar for parts of a total, or a ranked bar.
2. **Plot time as time.** A measure over contiguous periods (days, weeks or months in
   sequence, or days since an event) is a line on a real time axis. Bars over time are
   only for periods that are not contiguous, or at most three points, such as before,
   during and after an event. `bar()` refuses anything else.
3. **Plot the point the story makes.** Pick the chart that shows the relationship the
   headline claims, not just the inputs to it. If the claim is that two measures move
   together, that is a correlation: plot one against the other. If the claim is about the
   gap between two lines, plot the gap, alone or under the two lines. A reader should see
   the claim without comparing two charts in their head.

| The claim is | Use |
|--------------|-----|
| A measure changed over time, or after an event | `timeseries()`, with the event marked |
| Two measures move together | `scatter()` of one against the other |
| One group pulled ahead of, fell behind or diverged from another | `delta()`: the difference over time with a zero line; `with_series=True` adds the two lines above it |
| Groups differ, or at most three periods differ | `bar()`, grouped |
| A total breaks into parts | `stacked_bar()`, with the denominator in the subtitle |
| A ranked list, or which step of a process loses the most | `hbar()`, with the step that matters in `highlight` |
| A journey, process or decision path the reader must follow | Flowchart (below) |

One or two clear visuals beat a page of competing charts. Three is a typical maximum; more
needs a reason stated in the visual brief.
Use verified counts and derived values only. Never use illustrative numbers.

## Every visual must

A chart carries five things: a **title** that states the finding, a short **subtitle**
naming the population, period and what each bar or point counts (the total), labelled
**axes** where relevant (an axis title with units on every value axis), and a plain
**legend** or direct labels. Exact values go in a table or caption beside the chart, not on it.

- Put definitions, overlap statements and caveats in the sentence or caption beside the
  chart. The chart and its caption are read together.
- Keep a qualification that, if left out, would make the title or a label misleading. Fix
  it with a more accurate label first; if that cannot work, add a few words to the
  subtitle.
- Use ordinary words everywhere, including subtitles, axis titles and labels. Do not put
  statistical or interval notation on the chart ("N", "[d, d+1)", "clustered inference").

- Have an **axis title on every axis that carries a value**, including the units ("Conversion
  rate (%)", "Emails sent (thousands)"). A chart with no Y-axis title cannot be read.
- Have **no gridlines**. Keep one plain baseline axis and a few tick labels.
- Show the shape, not the figures. **Do not print values on bars or points.** Put exact
  numbers in a table beside the chart, and in the caption where only two or three matter. A
  hover tooltip (`<title>` on each SVG mark) is a bonus for the HTML version only: it is lost
  when the chart is converted to PNG, so a published chart always has its values in a table
  or caption as well.
- On a chart over time, **mark known events** (a release, an experiment's phases, a
  promotion, a cut in ad spend) with a shaded band or a line and a short plain label.
  Without them a reader reads every dip as a product problem.
- **Leave out points built on small counts** instead of plotting a noisy rate, and state the
  threshold in the caption ("days with fewer than 100 journeys are left blank"). Use `null`
  for a gap, never zero or a joined-up line. `timeseries()` and `delta()` also draw a gap for
  any period with no row: month-start dates step by month, dates whose gaps are all whole
  weeks by week, other dates by day, and whole numbers by 1. Pass `x_step` when the period is something
  else: `"day"`, `"week"`, or `"month"` (dates on the 1st) for dates, and a whole number,
  such as 7, for numbered periods.
- Keep percentages at a useful precision, with counts where sample size matters.
- A chart meant to circulate on its own, such as on a slide, carries enough context for
  that use.
- Use the shared palette in `charts.py`: Okabe-Ito, the standard colour-blind-safe set
  (`#0072B2` blue, `#E69F00` orange, `#009E73` green, `#56B4E9` sky, `#CC79A7` pink,
  `#D55E00` vermillion), on white with dark text. Do not pick colours per chart.
- Have a text description (`<title>` and `<desc>` in SVG) so it is accessible. `charts.py`
  writes them from `title` and `alt`. The description does not correct a misleading
  visible image.
- Be generated from saved results with `charts.py`, never from numbers typed by hand.

## Charts: the shared chart module

Every chart is built with `scripts/charts.py` in this skill (matplotlib; install with
`python3 -m pip install --user -r requirements.txt` from the plugin root). It fixes the
palette, fonts, sizes and layout, and enforces the rules above: required title, subtitle,
axis titles and description; no gridlines; no values on marks; gaps for small counts; no
pie chart; no bars for contiguous time.

1. At Run, **copy `charts.py` into the analysis folder root**, beside `render_visuals.py`.
   The pack then re-runs with the version it was built with, whatever plugin version is
   installed later. Do not edit the copy; fix the plugin and copy again.
2. `render_visuals.py` loads the exact results versions mapped to each visual in
   `evidence_index.md` with `Charts.load`. In new packs each statement has one current
   results file; in older packs with dated reruns, name the mapped file explicitly and do
   not automatically choose the original or latest one.

   ```python
   import sys
   from charts import Charts, Event

   c = Charts("visuals", check="--check" in sys.argv)
   rows = c.load("main_comparison_results.json")
   c.timeseries("weekly_rate", rows, x="week", y="rate", series="group",
                title="<the finding>", subtitle="<population, period, total>",
                x_label="Week starting", y_label="Conversion rate (%)", percent=True,
                events=[Event("<start>", "<end>", "Price test")],
                min_count=("journeys", 100), alt="<what the chart shows>")
   c.finish()
   ```

   Rows you compute from loaded rows (a join, a filter, a ratio) go through
   `Charts.derive(new_rows, *parent_rows)` so the chart still traces to its files. Rows
   that did not come from `load` or `derive` are refused. **`derive` records which files
   the rows claim to come from; it cannot prove it.** Their hashes show the files are
   unchanged, not that your join or ratio is right, and `derive([{"rate": 99}], rows)`
   would be accepted. So keep the derivation in `render_visuals.py`, short and in plain
   view, and name it in `methodology.md`: the `method-reviewer` checks that code, not the
   chart, before the chart's figures are claimed as traced.
3. Each chart writes `visuals/<name>.png` (published), `visuals/<name>.svg` and
   `visuals/<name>.data.json`: the exact values plotted, the labels, the value units and
   the SHA-256 of every results file used. Only `.data.json` is committed; the PNG and SVG
   are build outputs, regenerated by running `render_visuals.py`, and are gitignored.
4. `python3 render_visuals.py --check` writes nothing and needs no images on disk. It
   recomputes each chart's values from the results files, compares them with
   `<name>.data.json`, checks any SVG present has no active or external content, and
   exits non-zero on any difference. A restyle never fails the check; a changed number,
   label, unit or source always does. Run it before every handover.

PNG goes into Confluence; it is safer there than SVG. The PNG is 1600 px wide, so no
conversion step is needed. Render it fresh from the committed data just before review or
upload. The `--check` mode may live in a script that renders the report as well (for
example `render_report.py --check`).

**What the check proves, and what it does not.** It proves the committed `.data.json`
holds the values drawn from the saved results. It does not read the picture itself: a
fault in how `charts.py` draws a value would pass. That is why you still look at every
PNG before handover (see "Inspect before delivery"), and why only a PNG rendered by
`render_visuals.py`, never a copy edited elsewhere, is uploaded to Confluence.

If a chart needs something the module does not do, add it to the module in this plugin
by pull request rather than drawing that chart by hand.

## Flowcharts

Write the flow as mermaid text in `visuals/<name>.mmd`: readable, diffable and easy for a
teammate to edit.

```
flowchart LR
    stepOne[Plain-English step] --> stepTwo[Next step]
```

Render to PNG with the mermaid CLI, which draws through headless Chrome. Use an installed Chrome and skip Puppeteer's
browser download. Create a `puppeteer.json` first. Keep it in `visuals/`, or anywhere else
and pass its **absolute path** to `-p`. Adjust `executablePath` if Chrome is installed
elsewhere.

```json
{"executablePath": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "args": ["--no-sandbox"]}
```

```bash
PUPPETEER_SKIP_DOWNLOAD=1 npx -y -p @mermaid-js/mermaid-cli mmdc -i visuals/flow.mmd -o visuals/flow.png --scale 2 -p visuals/puppeteer.json
```

Verified on macOS with mermaid-cli 12.2.0. Notes from that test:

- The CLI has no `-w` option in this version. Use `--scale`.
- Without the puppeteer config it fails looking for `chrome-headless-shell`. Either set
  `executablePath` to an installed Chrome as above, or install that browser with
  `npx puppeteer browsers install chrome-headless-shell` and then **omit** the config
  and `PUPPETEER_SKIP_DOWNLOAD`, so Puppeteer finds it itself. Do not point
  `executablePath` at a different browser than the one you installed.
- A left-to-right flow of six boxes renders as a thin banner. Prefer `flowchart TD` or
  fewer boxes so the text stays large enough to read in a report.
- If the CLI will not run on your machine, stop and fix the setup before writing the
  report: flowcharts need Node (`npx`) and Google Chrome, and `analysis-setup` checks both.
  If they cannot be installed, ask whether a chart can carry the point instead. Do not draw
  a flowchart by hand: it cannot be checked against results.

Keep flowcharts to one idea. Use plain words in the boxes, not field names. Mermaid
rules: no spaces in node IDs, quote labels containing brackets or punctuation. Put a
label with a line break in double quotes and use `<br/>`; the mermaid CLI renders it
(tested), although some other mermaid viewers show it as literal text. A top-down flow with
four branches and plain-English labels rendered clearly in the pilot.

## Size for the page, not the file

Readers see the visual inside a page column, so text that looks fine in the PNG can be tiny
on the page. In the Confluence test, a chart at 80% width and a six-box left-to-right
flowchart were both hard to read. So:

- `charts.py` sizes chart text to stay legible at about 700 px wide. Publish charts at
  full column width.
- Keep a flowchart to about four boxes across, or use `flowchart TD` so it grows downwards.
- Look at the rendered page, not only the PNG, before delivery.
- For mermaid text size, put a config file beside the diagram and pass it with `-c`:
  `{"theme":"default","themeVariables":{"fontSize":"22px"},"flowchart":{"nodeSpacing":40,
  "rankSpacing":50,"padding":16,"wrappingWidth":520,"htmlLabels":true}}`. A bigger font alone
  wraps the text into narrow, very tall boxes, so raise `wrappingWidth` with it and keep each
  label to about two short lines. Check the result is wider than tall.
- Keep terms identical across the text, chart, flowchart and tables (for example "renewal
  cycles", not "renewals" in one place). `charts.py` wraps long category labels over up to
  three lines; still look at the render for collisions.

## Inspect before delivery

Always view the rendered PNG (read the file) before it goes into a report or a PR. Check:
text is not cut off, labels do not overlap, the numbers match the results, and the title
and denominator are visible. Do not assume a sandbox image path exists. Verify it first.

## Saving

Commit each chart's `.data.json` and each flowchart's `.mmd` source in `visuals/`. Do not
commit the PNG or SVG files: they are regenerated from the committed data by
`render_visuals.py` (and the mermaid command for flowcharts), and the repository's
`.gitignore` should exclude them. `render_visuals.py` and the copied `charts.py` sit at the
analysis folder root (see `evidence-pack.md`). Confluence is a publishing target, not the
source of truth.
