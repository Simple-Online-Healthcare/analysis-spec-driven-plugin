---
name: analysis-workflow
description: "The data analysis workflow for this team. Use when: asked to analyse something, answer a business question with data, investigate a metric or behaviour, compare periods or groups, build an evidence pack, replicate or verify an earlier analysis, or write up findings. Triggers: analysis, analyse, analyze, investigate, study, why did, what happened to, compare periods, evidence pack, replay, re-run analysis, verify analysis, discovery."
tools: ["Read", "Write", "Edit", "Glob", "Grep", "Bash", "AskUserQuestion", "Task"]
---

# Analysis Workflow

An analysis here goes: pin the question, settle the method with the user one decision at
a time, run saved SQL, prove it re-runs, ask why with the operator, write for
non-technical readers, get an independent review, hand over by PR.

> **Authority:** `AGENTS.md` at the repo root holds the mandatory, blocking rules and the
> **Analysis Profile**. This skill points to them rather than restating them.

The evidence is committed. The agreed design lives in `methodology.md` inside the
analysis folder, so a re-run knows exactly what was agreed. Decisions that explain a
specific line of SQL live in a comment next to that line.

| Intent | Route |
|--------|-------|
| New analysis | All phases |
| Narrow factual question ("how many X last week") | Answer briefly with the number, its definition and its date. If the number may support a decision, also save the query and its result as a minimal pack (`AGENTS.md` §1). A throwaway curiosity needs no pack. |
| Re-run or verify an earlier analysis | Start at **Verify** on the existing pack |
| Report only, from existing verified results | Start at **Write** |
| Review an existing pack or report | Start at **Review** |
| Learn from a finished analysis | **Retrospective** only |

---

## Start

0. **First time on this machine or in this repo?** If `AGENTS.md` is missing, the
   Profile's role or tools have not been checked, or the user says they have just
   installed the plugin, run the `analysis-setup` skill first. Come back here when it
   reports that setup is complete.
1. **Confirm where the work goes, from the Profile, before anything is created:** the
   evidence repository and its base branch, the folder and branch names, and the Confluence
   space, folder and page title (Profile, **Naming conventions**). Say them back to the user
   in one line and wait for a yes before creating a branch, folder or page. This is the one
   confirmation at Start; ask it together with the first Frame question so it adds no extra
   round. A pack raised in the wrong repository or a page in the wrong space has to be
   moved by hand later.
2. Get the ticket ID from the Profile's **ticketing** system, if there is one. Check for
   an existing analysis folder or open PR for it.
3. Read the **domain context** file named in the Profile. These hold the definitions of
   record. Do not redefine them.
4. Look for earlier analyses of the same subject in the evidence repo. Name any that
   supply a finding; reuse their saved results where the period and definition still
   apply. Do not rebuild data that already exists.
5. Branch from the Profile's **base branch**:
   `git checkout <base> && git pull && git checkout -b <ticket-or-slug>`.
   If the working tree is dirty, stash first and say so.
6. Create the analysis folder from the Profile's **folder pattern**
   (`analyses/<dd-mm-yy>-<slug>/`).

---

## Frame

Do this yourself, in the main thread. Pin down, with the user where needed:

- **The decision** the analysis informs, who will make it, and the alternatives being
  considered.
- **What the analysis must settle:** the question it has to answer for the decision,
  what evidence would change the recommendation, and what is out of scope. A finished
  report answers this as far as the evidence permits.
- **The reader.** Assume non-technical unless told otherwise.
- **The stage requested:** explain, draft, publish. Honour it. Do not publish when asked
  to draft.
- **What "no change" would mean.** If every plausible result leads to the same action,
  say so and ask whether the analysis is worth running.
- **Ground the question.** Inspect connected records and models before asserting what
  they contain. Use dbt to read model definitions, fields and lineage; use the repo for
  specifications and earlier evidence; run read-only **exploratory** warehouse queries
  only for what the design needs. A file being in a repo does not mean it is in the dbt catalogue.
- **Prefer semantic views, then models, then raw SQL.** A semantic view carries the agreed
  joins and measures; query it first. Fall back to the underlying models only when the view
  does not hold what is needed, or the Profile's role cannot read it, and say which and why
  in `methodology.md`. Confirm in Frame, under the Profile's role, that every source the
  design needs can be read.
- **Fix context at the source, not in the pack.** When a table turns out to mislead (a
  measure counted twice, a join key with the wrong type, lowercase codes), do not keep a local
  list of traps. Note it for the Retrospective, where it becomes a ticket to improve the
  model's documentation so the next person gets it right first time.
- **Experiments.** If the question uses an experiment's result, route to the `cro-squad`
  plugin's `$cro-experiment-analysis` (method rules §11). Health comes first; the standard
  route is the default; any custom analysis is agreed in Design and carries its warnings.
- **Roadmap.** If the Profile names a **Roadmap location**, record in `methodology.md`
  the name and exact wording of any item that covers or relates to this question.
- **The operator's explanations.** Ask what the operator thinks is driving what they have
  seen. Their view of why is often the best lead the analysis has (method rules, "Aim for
  why, not only what"). Record each as a hypothesis in `methodology.md`, with who holds it.

Write the question, decision, alternatives, what must be settled, scope, reader, stage
and the operator's hypotheses at the top of `methodology.md`.

---

## Design

Turn what Frame left open into decisions, **one question at a time**, each with a
recommendation. This is where the approach is chosen. The **analysis queries** that
produce reported numbers do not run until the design is agreed. Read-only exploratory
queries that inform a decision (for example, row counts under each option, or checking
what a field contains) are fine at this stage. Cite them as evidence in the question, and
rerun anything you later report as a saved, commented statement in Run. Exploratory
queries are not saved; list them under "Queries run but not kept" in `methodology.md`.

**Hypotheses.** For each hypothesis from Frame, say whether the data can test it, and how.
Where it can, offer the test as a Design question with its cost (for example a check of
a field that would show whether the operator's explanation holds). Where it cannot, say what would be
needed (a field the warehouse does not hold, a survey, an experiment) so it becomes a
possible next step rather than a silent gap.

**Which questions.** Only ones whose answer changes what gets measured or shown. Skip
anything a definition of record or an earlier analysis already settles, and say which one
settled it. Ask the questions other answers depend on first: population before outcome,
unit before denominator.

The topics to cover, as they apply (see `references/method-rules.md`):
- population, inclusion dates and exclusions
- unit of analysis and denominator
- time anchor, observation cutoff and follow-up length per horizon
- outcome definitions and whether they overlap
- comparison groups and whether they are like for like
- for any claim that a measure moved over time: the mix and seasonality checks
  (method rules §10)
- for any experiment: the route (standard or custom) and, if custom, each departure
- how missing data and unknown values are treated
- the **visual brief**: what picture answers the question (see below)
- small-count handling

**What a question must contain.** The user has not seen your Frame work. Each question
stands on its own:

- **Decision:** what is being chosen, in one line.
- **Why it matters:** what changes in the result depending on the answer.
- **Evidence:** the definition, file, table or query you found, with numbers.
- **Options:** two to four, each with its concrete consequence.
- **Recommendation:** one option, and why.

Ask with `ask_user_question`, recommended option first. Carry each answer forward **in
the user's words**. Do not widen it. If an answer reopens an earlier one, say so and
re-ask that one.

If a fact needed for a decision is owned by someone else and there is no evidence to base
a recommendation on, do not invent one. Ask who owns it.

**The visual brief.** Before the analysis queries, decide what the report needs to show
and which visual shows it (see `report-writing/references/visuals.md`). At least
`max(1, Profile minimum)`. For each visual, write the claim it carries in one sentence,
then pick the chart that shows that claim: a measure over time is a line
(`timeseries`); two measures that move together are a scatter of one against the other;
a gap between groups is the difference over time (`delta`); a journey or process is a
flowchart. Never a pie chart, and no bars for more than three contiguous periods. List
what data each visual needs so the queries produce it.

**The agreed design.** When nothing left would change what is measured, write it in your
reply and save it in `methodology.md`:

- **Decisions:** each with its answer.
- **Population and definitions:** who, when, unit, denominator, follow-up, cutoff.
- **Done when:** the checks that prove the work, each marked **Objective** (checkable
  against ground truth or a recomputation) or **Needs-human** (a judgement).
- **Visual brief:** each visual's claim, its chart function, and the data it needs.
- **Risks and known limits** from Frame.

This design is what `method-reviewer` and `replay-verifier` check against.

---

## Run

Follow `references/evidence-pack.md` for the file shapes.

Before each run, check every query against method rules §12 ("Before running").

- Run the queries with the shared runner: copy `scripts/run_queries.py` into the analysis
  folder (unedited, like `charts.py`) and write `run_config.py` from the template at the top
  of the runner (cutoff, values read at run time, purposes, freshness queries, the Profile's
  connection, role and warehouse). Each statement sits in `<topic>.sql` under a
  `-- statement: <id>` header, **exactly as executed**, with intent comments per
  `AGENTS.md` §9; a base shared by related queries goes in `study_base.sql`. Commit, then
  run. The runner refuses uncommitted files and queries that read the current date, and
  warns when a result has no final `ORDER BY`.
- To add or change some statements, run only those topics
  (`python <folder>/run_queries.py <topic> ...`); results that did not change keep their
  version. Record each run in the version history. If `study_base.sql` changed, run every
  topic instead: the runner refuses a partial run until the pack has one base.
- Save each result to `<topic>_results.json`: aggregates only, with schema, row counts,
  query ID, SHA-256 of the SQL body, and the cutoff. No personal or record-level data. A
  re-run replaces the file in a new commit (the earlier version stays in Git history and
  gets a row in the version history in `final_verification.md`); never keep dated copies
  beside it.
- Keep only what the report or a verification check will cite. When a step turns out to
  be inconclusive or not needed, remove its SQL and results and add one line under
  "Queries run but not kept" in `methodology.md`.
- Record source **freshness** at run time and the code or definition revision used.
- Record every scratch object created and keep it in the user's scratch schema.
- Build the visuals **from the saved results**, never from numbers typed by hand. Copy
  `report-writing/scripts/charts.py` into the analysis folder, write `render_visuals.py`
  with it, and run `python3 render_visuals.py --check` after building. Commit each chart's
  `.data.json`, not its PNG or SVG.
- Maintain `evidence_index.md` as you go: artifact, what it establishes, execution
  boundary (what was and was not run, and what was run but not kept).

If a query fails or the result surprises you, say so and re-check the design before
continuing. Do not quietly adjust a definition to get a cleaner number.

---

## Verify

Delegate to `replay-verifier` with the analysis folder and the agreed design. It returns
the per-result and overall verdicts defined in `agents/replay-verifier.md`, **Verdict
rules**. Use that shared contract, including its precedence and verification gate.

- **MATCH:** continue.
- **MISMATCH / CHECK FAILED:** diagnose, repair using the verifier's **Repair** rule, and
  re-verify. Neither can be accepted as it stands. Source movement alone does not justify
  NOT REPLAYABLE, and changing a recorded hash alone does not repair provenance.
- **MATCH (partial) / NOT RUN:** finish the omitted replay or recover the missing
  metadata. Do not advance these as verified results.
- **NOT REPLAYABLE:** perform the verifier's fallback checks. Missing results prevent
  recomputation; missing SQL/base prevents fingerprinting. Record unavailable checks and
  affected claims, but restore missing files before handover. Only the complete-pack,
  unrecoverable-source case can pass `AGENTS.md` §8.

`final_verification.md` records what was checked, what was not, and what remains limited.
Never mark a result verified from reading the SQL alone.

---

## Explain

After Verify and before Write, look at the verified findings and ask why. In chat:

1. For each main finding, propose the hypotheses the evidence points to, with what fits
   each and what the data cannot show. Include the operator's from Frame and the result of
   any test run for them.
2. Ask the operator to confirm, reject or add their own. Their knowledge of the business
   often explains what the data cannot.
3. Where a quick saved query would test a hypothesis that matters to the decision, offer
   it. Run it only if the operator agrees, then verify it like any other result.

Do not pad. If no hypothesis is relevant to a finding, say so and move on; not every
finding has one. Record the agreed hypotheses in `methodology.md`; they go beside their
findings in the report.

---

## Write

Follow `report-writing` and `AGENTS.md` §12. Write the report from verified results only.
Use plain words, give a count beside every percentage (in the Profile's Number order),
never use an em dash, and write each
Implication so it makes sense to someone who missed the point of the finding.

- Lead with the finding that most changes the decision (`report-writing`, "Tell one
  coherent story").
- Prioritise three or four consequential findings, each with an **Implication** line, and
  with the agreed **Hypothesis** lines beside the findings they explain (Explain).
- Every measured value comes from its cited saved results version; design dates come
  from methodology or executed SQL. Every visual is rendered and inspected.
- State the population, definitions and limits beside the claims they affect.
- End with "What this report supports" and a short statement of what the study does
  **not** establish.
- Save to `executive_study.md` (or the report path the Profile names). Detail goes in the
  pack with links, not in the body. If the report is rewritten after verification, edit it
  in place; the verified version stays in Git history. Record the current report's path
  in `evidence_index.md`.

---

## Review

Delegate in parallel to:

- `method-reviewer`: the design, the SQL and the chart derivations in `render_visuals.py`
  against the method rules.
- `report-checker`: executive read, word count, visuals, traceability, claim meaning,
  decision use and reader-facing content.
- `writing-checker`: grammar, flow, tone, ease of understanding and the writing rules in
  `AGENTS.md` §12. Give it the current report and `methodology.md`.

All are independent: they have not seen your reasoning, which is the point. Each owns its
area, cites the rule behind each issue, and returns High, Medium and Low issues.
`report-checker` and `writing-checker` also return the SHA-256 of the files they checked.
Record the verdicts and hashes in `evidence_index.md`.

- Interactive: walk the High and Medium issues with the user, offering a specific fix for
  each.
  - `report-checker` and `writing-checker` **High** issues must be fixed. They cannot be
    declined or recorded as limits, because `AGENTS.md` §6 and §12 are blocking.
  - `method-reviewer` **High** issues are fixed, or the user explicitly accepts them. An
    accepted High issue is recorded in `final_verification.md` under "Accepted by user",
    with the reason, and is stated beside the claim it affects (`AGENTS.md` §5).
  - Medium issues may be declined by the user.
- Treat Low findings and suggestions as optional. Chasing every finding adds defensive
  caveats for cases that cannot happen.
- Record each issue not fixed in `evidence_index.md` under "Known limits".

**Rounds.** On a re-review, always give each checker its previous issue list, pasted into
the request. A checker that answers "first review" on a re-review did not get the list:
send it again with the list before acting on the result. After two automatic rounds, stop
rewriting and show the user what remains, grouped as blocking (High), required (Medium)
and optional (Low), with any place two checkers contradict each other. Remaining High
issues still block (`AGENTS.md` §8).

**Near the length limit.** When the report is within 5% of the Profile's maximum, tell
`report-checker` and `writing-checker` so; each suggested rewrite then gives its word change
(for example "+4 words"), and the fixes are applied together with one count afterwards
rather than one trim loop per fix.

**Recheck in proportion to the edit.** A wording change needs `report-checker` (meaning,
executive read) and `writing-checker`. A chart change needs `report-checker` (visuals). A
method or result change needs `method-reviewer`, `replay-verifier` and `report-checker`,
and `writing-checker` when `methodology.md` changes. Punctuation alone does not need the
warehouse re-run.

---

## Hand over

1. Check `git status`. Stage only this analysis: the pack, the chart `.data.json` files
   and the report. No scratch files, no record-level extracts, no chart PNG or SVG, no
   uncited results, no copies of earlier result versions. Before committing, compare the
   SHA-256 of the **staged** report, chart `.data.json` and `methodology.md` files
   (`git show :<path> | shasum -a 256`)
   with the review hashes in `evidence_index.md`. A mismatch needs the matching recheck
   first (`AGENTS.md` §8); restage any file the recheck changes, then compare again.
   If a repository filter (for example `nbstripout`) fails because of notebooks outside this
   pack, and this pack contains no notebooks (`git diff --cached --name-only` lists no
   `.ipynb`), stage with `git -c filter.nbstripout.clean=cat add <folder>` and say so in the
   PR. If the pack does contain notebooks, never bypass the filter: strip their outputs
   (`nbstripout <file>`), check no output remains, then stage.
2. Commit with the ticket ID if there is one. Push the branch and open a PR to the base
   branch. The body carries: the question, the agreed design, the verification result,
   the known limits, and the main visuals as images attached to the PR (rendered from
   the committed data; the images themselves are not committed).
3. Publish to Confluence **only with explicit permission**, following
   `report-writing/references/confluence-publish.md`. Before publishing, confirm the
   report, chart `.data.json` and `methodology.md` hashes still match the recorded
   review, render the charts fresh, and check that no
   placeholder or local file link remains in the page. Draft first, reuse the existing
   page, never create numbered duplicates. Complete its **After publishing** step so
   the committed pack and PR both link to the page.
4. Update the ticket. **Never merge.**

---

## Retrospective

After the PR is open (and the page published, if asked), review the whole session once.
The aim is that the next analysis gets it right first time.

1. List every correction the user made and every fact found the hard way: a wrong source, a
   misleading table, a wrong repository or space, a chart fixed after review, a rule the
   skills did not state.
2. For each, name where the fix belongs and propose it as a ticket, not a local note:
   - **Data model documentation** (dbt model or column descriptions, semantic view
     descriptions): a table that misleads, a join that needs a cast, a measure that double
     counts. Ticket in the Profile's ticketing project.
   - **This plugin** (a skill, a reference or an agent): a rule that was missing or unclear.
   - **The `cro-squad` plugin**: anything about experiment method or health.
   - **The domain context file**: a definition of record that was missing.
3. Show the proposals to the user as a short table (what happened, where the fix belongs,
   the proposed ticket title). Raise tickets only with permission.

---

## Keeping the operator informed

The operator cannot see tool calls, so silence looks like a hang.

- Never go quiet for more than about two minutes. Before a long step (a query run, a
  replay, a review round) say in one line what is running and what comes next. While it
  runs, give a one-line status at each check ("replay running, 2 of 3 reviewers done").
- Run reviewers and the replay in the background and check on them with a short wait, so
  there is something to report between checks. Do not block on one long wait.
- If a command may hang (it waits for input, a browser login, a lock), stop it, say what
  happened and what you will try next. A Snowflake browser login that times out needs the
  operator to approve it: ask, then retry.
- When you resume after a gap, read the pack's state from Git (`git status`, `git log`)
  before writing any file, so you build on what was committed rather than over it.

## Working safely in the shell

- No `rm` with a glob (`rm -f visuals/*`): zsh asks for confirmation and the command waits
  for ever. Delete named files, or use `git rm`.
- Write scripts and longer edits with the file tool, then run them in a short command.
  Long heredocs in the terminal can echo back, leave the file empty or skip the next
  command; check the file before relying on it.
- Make edit scripts safe to run twice: check whether a change is already applied before
  applying it, so a re-run after a partial failure does not stop on the first step.
- Commit the derived-figures and render scripts with the SQL before each run (the shared
  runner refuses otherwise). An uncommitted script edit lost in a stalled session has to be
  rebuilt from its outputs.

---

## Interactive only (v1)

The human touchpoints are the destination confirmation at Start, the operator's
explanations in Frame, the Design questions, the hypotheses in Explain, Needs-human
checks, High and Medium review issues, and the PR. Do not add approval gates
between phases. Scheduled or unattended mode
is not supported in v1: an unattended run cannot answer Design questions.

---

## What good looks like

**A Design question that works:**

> **Decision:** which customers count as "repeat buyers" for the study population.
> **Why it matters:** sets the denominator for every outcome rate in the report.
> **Evidence:** the definition of record counts a repeat buyer from the second order; the
> order history includes customers whose first order was before the study window (query
> in `study_base.sql`, row counts shown for each option below).
> **Options:** (a) first order inside the window: `<N_a>` customers, matches the earlier
> period's rule; (b) first order at any time: `<N_b>` customers, mixes older groups.
> **Recommendation:** (a), so both periods use the same entry rule.

**A question that does not work:** "Which customers should we include?" There is no
evidence, no consequence and no recommendation, so the user has to redo the Frame work to
answer it.

**A PR body:** the question; the agreed design; each Done-when check with its result;
verification verdicts using the replay-verifier contract, with limits; known limits;
links to the report and the visuals.

*(`<N_a>` and `<N_b>` are placeholders: a real question quotes real numbers from a saved
query.)*

---

## References

- `references/method-rules.md`: the method rules in detail.
- `references/evidence-pack.md`: file shapes and what each must contain.
- `../analysis-setup/SKILL.md`: first-time setup for a new teammate.
- `../report-writing/SKILL.md`: how the report is written.
