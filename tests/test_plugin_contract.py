"""Small structural regressions for the review fixes; no live services required."""

import importlib.util
import json
from pathlib import Path
import re
import time
import unittest
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]


def text(path):
    return (ROOT / path).read_text(encoding="utf-8")


class PluginContractTests(unittest.TestCase):
    def test_plugin_and_agent_metadata(self):
        manifest = json.loads(text(".cortex-plugin/plugin.json"))
        self.assertTrue((ROOT / manifest["skills"]).is_dir())
        for name in ("replay-verifier", "method-reviewer", "report-checker", "writing-checker"):
            with self.subTest(agent=name):
                source = text(f"agents/{name}.md")
                self.assertTrue(source.startswith("---\n"))
                metadata, body = source[4:].split("\n---\n", 1)
                self.assertIn(f"name: {name}\n", metadata + "\n")
                self.assertRegex(metadata, r'description: "[^"\n]+"')
                self.assertTrue(body.lstrip().startswith("# "))

    def test_verdicts_reach_output_and_gate(self):
        verifier = text("agents/replay-verifier.md")
        rules = dict(re.findall(r"^\| \*\*([^*]+)\*\* \|.*?\| ([^|]+) \|$",
                                verifier, re.MULTILINE))
        self.assertEqual(set(rules), {
            "MATCH", "CHECK FAILED", "MISMATCH", "MATCH (partial)",
            "NOT RUN", "NOT REPLAYABLE",
        })
        output = verifier.split("### Per step", 1)[1].splitlines()[1]
        options = {option.strip() for option in output.split(":", 1)[1].split("|")}
        self.assertEqual(set(rules), options)
        for verdict in ("CHECK FAILED", "MISMATCH", "MATCH (partial)", "NOT RUN"):
            self.assertTrue(rules[verdict].startswith("Block"), verdict)
        self.assertIn("missing files block", rules["NOT REPLAYABLE"])
        self.assertIn("| INCOMPLETE", verifier)
        for path in ("AGENTS.example.md", "skills/analysis-workflow/SKILL.md",
                     "skills/analysis-workflow/references/evidence-pack.md"):
            self.assertIn("Verdict rules", " ".join(text(path).split()))

    def test_verified_replacements_preserve_history(self):
        verifier = text("agents/replay-verifier.md")
        self.assertIn("**Gate scope:**", verifier)
        self.assertIn("### Superseded history", verifier)

    def test_failed_checks_keep_fallback_evidence(self):
        verifier = text("agents/replay-verifier.md")
        self.assertIn("Fallback evidence (whenever attempted, regardless of verdict)", verifier)
        replay = verifier.split("4. **Re-run read-only.**", 1)[1].split("5. **Compare.**", 1)[0]
        for condition in ("sql_sha256", "base_sha256", "cutoff", "CHECK FAILED", "NOT RUN"):
            self.assertIn(condition, replay)

    def test_privacy_scan_and_severity(self):
        checker = text("agents/report-checker.md")
        scan = checker.split("4. **Reader-facing content.**", 1)[1].split("5.", 1)[0]
        severity = checker.split("- **High:**", 1)[1].split("- **Medium:**", 1)[0]
        for section in (scan, severity):
            for violation in ("record-level entries", "sensitive free text"):
                self.assertIn(violation, section)
        output = checker.split("## Output", 1)[1]
        self.assertIn("redacted excerpt for privacy findings", output)

    def test_date_and_version_traceability(self):
        checker = text("agents/report-checker.md")
        severity = checker.split("## Severity", 1)[1].split("## Output", 1)[0]
        self.assertIn("a measured", severity)
        self.assertIn("design date", severity)
        self.assertIn("max(1, Profile minimum)", severity)
        self.assertIn("Results versions checked:", checker)
        self.assertNotIn("numbers against `<topic>_results.json`", checker)
        self.assertIn("exact results versions", text("skills/report-writing/references/visuals.md"))
        pack = text("skills/analysis-workflow/references/evidence-pack.md")
        report = pack.split("### executive_study.md", 1)[1].split("###", 1)[0]
        self.assertIn("Measured values", report)
        self.assertIn("design dates", report)

    def test_current_version_only_and_history_in_git(self):
        pack = text("skills/analysis-workflow/references/evidence-pack.md")
        rules = pack.split("## Rules for the pack", 1)[1]
        self.assertIn("**Current version only.**", rules)
        self.assertIn("replaces\n  it in a new commit", rules)
        self.assertIn("**Cited only.**", rules)
        self.assertIn("generated chart images", rules)
        self.assertNotIn("Create the file exclusively", pack)
        # Older packs' suffixed names are still recognised, for reading.
        for suffix in ("_<yyyy-mm-dd>", "_<yyyymmdd>", "_<yyyymmddThhmmssZ>",
                       "_<yyyymmddThhmmssZ>_<run_id>"):
            self.assertIn(f"<topic>_results{suffix}.json", pack)
        self.assertIn("Never edit a stored hash", pack)
        self.assertIn("sql_revision", pack)
        history = pack.split("### final_verification.md", 1)[1].split("###", 1)[0]
        for field in ("version history", "run_id", "commit"):
            self.assertIn(field, history)
        self.assertIn("Queries run but not kept", pack.split("### methodology.md", 1)[1])
        verifier = text("agents/replay-verifier.md")
        self.assertIn("version history in `final_verification.md`", verifier)
        self.assertIn("git show <sql_revision>:<path>", verifier)
        self.assertIn("with its commit", text("AGENTS.example.md"))

    def test_chart_images_are_not_evidence(self):
        visuals = text("skills/report-writing/references/visuals.md")
        self.assertIn("needs no images on disk", visuals)
        self.assertIn("Do not\ncommit the PNG or SVG", visuals)
        for path in ("agents/report-checker.md", "skills/analysis-workflow/SKILL.md",
                     "AGENTS.example.md"):
            with self.subTest(file=path):
                self.assertIn("`.data.json`", text(path))
        publishing = text("skills/report-writing/references/confluence-publish.md")
        for route in (publishing.split("## Route B", 1)[0], publishing.split("## Route B", 1)[1]):
            # The committed data is checked before rendering rewrites it.
            self.assertLess(route.index("render_visuals.py --check"),
                            route.index("(`python3 render_visuals.py`)"))
        checker = text("agents/report-checker.md")
        self.assertLess(checker.index("render_visuals.py --check"),
                        checker.index("render into a scratch copy"))
        self.assertIn("unrecorded version", text("agents/replay-verifier.md"))

    def test_no_em_dash_anywhere(self):
        dash = "\u2014"
        for path in ROOT.rglob("*"):
            if path.suffix in {".md", ".json", ".py"} and ".git" not in path.parts:
                with self.subTest(file=str(path.relative_to(ROOT))):
                    self.assertNotIn(dash, path.read_text(encoding="utf-8"))

    def test_writing_rules_and_checker(self):
        rules = text("AGENTS.example.md")
        section = rules.split("## 12. Writing style (blocking)", 1)[1]
        for rule in ("No jargon", "Explain the implication", "A count beside every percentage",
                     "No em dash", "writing-checker"):
            self.assertIn(rule, section)
        checker = text("agents/writing-checker.md")
        severity = checker.split("## Severity", 1)[1].split("## Output", 1)[0]
        high = severity.split("- **Medium:**", 1)[0]
        for item in ("em dash", "jargon", "percentage", "Implication"):
            self.assertIn(item, high)
        for needle in ("Read-only", "`AGENTS.md` \u00a712", "plain-writing.md",
                       "Do not write it to a file"):
            self.assertIn(needle, checker)
        self.assertTrue((ROOT / "skills/report-writing/references/plain-writing.md").is_file())
        workflow = text("skills/analysis-workflow/SKILL.md")
        review = workflow.split("## Review", 1)[1].split("## Hand over", 1)[0]
        self.assertIn("`writing-checker`", review)
        self.assertIn("writing-checker", rules.split("## 8. Pull request gate", 1)[1])

    def test_secondary_roles_off_before_queries(self):
        rules = text("AGENTS.example.md")
        safe = rules.split("## 3. Read-only and safe", 1)[1].split("## 4.", 1)[0]
        self.assertIn("USE SECONDARY ROLES NONE", safe)
        self.assertIn("USE SECONDARY ROLES NONE", text("skills/analysis-setup/SKILL.md"))

    def test_setup_selects_role_before_any_query(self):
        setup = text("skills/analysis-setup/SKILL.md")
        check = setup.split("### 5. Snowflake", 1)[1].split("### 6.", 1)[0]
        use_role = check.index("`USE ROLE <role>`")
        roles_off = check.index("`USE SECONDARY ROLES NONE`")
        first_query = check.index("select current_role()")
        self.assertLess(use_role, roles_off)
        self.assertLess(roles_off, first_query)
        self.assertIn("current_secondary_roles()", check[first_query:first_query + 120])

    def test_checker_quotes_may_keep_source_wording(self):
        checker = text("agents/writing-checker.md")
        self.assertIn("exact quotation", checker)
        self.assertIn("Your suggested rewrite must not", checker)

    def test_review_case_rows_have_two_columns(self):
        for number, line in enumerate(text("tests/review-cases.md").splitlines(), 1):
            if line.startswith("|") and not line.startswith("|---"):
                with self.subTest(line=number):
                    cells = [c for c in re.split(r"(?<!\\)\|", line.strip()[1:-1])]
                    self.assertEqual(len(cells), 2, line[:80])

    def test_word_counter_counts_only_visible_text(self):
        spec = importlib.util.spec_from_file_location(
            "count_words", ROOT / "skills/report-writing/scripts/count_words.py")
        counter = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(counter)
        sample = ("# Title here\n\n**412 of 1,830** customers (23%) left.\n\n"
                  "| Group | Count |\n|---|---|\n| New | 5 |\n\n"
                  "![chart alt words](visuals/a.png)\n*Caption text.*\n\n"
                  "See [the pack](https://x.y/z) now.\n<!-- hidden note -->\n\n"
                  "```\nselect 1\n```\n")
        self.assertEqual(counter.count_words(sample), 18)
        for edge, words in (
            ("Groups under <5 people were merged; groups of >20 people were kept.", 12),
            ("--- end of section, three words", 5),
            ("[^1]: This footnote is shown to readers.", 7),
            ("[ref]: https://x.y/z\n\n----\n", 0),
            ("````\n```\ninner\n```\n````\nafter", 1),
            ("![alt words here][fig1]\n\nBody text.", 2),
            ("```\n```python\nhidden\n```\nVisible here", 2),
            ("<!--\n```\n-->\nVisible paragraph here", 3),
            ("See [the pack][ref] now.", 4),
            ("![chart alt words]\n\n[chart alt words]: visuals/a.png\n\nBody text.", 2),
            ("![literal words] stays", 3),
            ("```\n<!--\n```\nVisible after\n\n<!-- real -->\nMore words here", 5),
            ("Keep this <!-- start\nhidden\n--> and this", 4),
            ('See [the chart] here.\n\n[the chart]:\n  visuals/a.png\n  "Chart title"\n', 4),
            ("[ref]: visuals/a.png\nNext paragraph line", 3),
        ):
            with self.subTest(edge=edge):
                self.assertEqual(counter.count_words(edge), words)
        for line in ("-" * 3000 + "x", "--- " * 40 + "x", "|---|:---:|", "---"):
            started = time.perf_counter()
            counter.visible_text(line)
            self.assertLess(time.perf_counter() - started, 0.5, line[:20])

    def test_length_limit_lives_only_in_profile(self):
        rules = text("AGENTS.example.md")
        profile, body = rules.split("## 1. Evidence pack", 1)
        self.assertIn("count_words.py", profile)
        paths = [p for p in ROOT.rglob("*.md") if {"docs", "tests", ".git"}.isdisjoint(p.parts)]
        for path in paths:
            source = body if path.name == "AGENTS.example.md" else path.read_text(encoding="utf-8")
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertNotRegex(source, r"\b(1,500|2,000) words")
        self.assertIn("count_words.py", text("agents/report-checker.md"))

    def test_report_closes_with_decisions_without_owners(self):
        template = text("skills/report-writing/references/report-template.md")
        self.assertIn("## What this report supports", template)
        self.assertNotIn("What should happen next", template)
        claims = text("AGENTS.example.md").split("## 7.", 1)[1].split("## 8.", 1)[0]
        for rule in ("no owners", "related, not covered", "missing record"):
            self.assertIn(rule, claims)
        checker = text("agents/report-checker.md")
        self.assertLess(checker.index("**Executive read."), checker.index("**Length.**"))
        self.assertIn("## Re-review", checker)
        self.assertIn("## Re-review", text("agents/writing-checker.md"))

    def test_setup_skill_is_safe_and_complete(self):
        setup = text("skills/analysis-setup/SKILL.md")
        self.assertTrue(setup.startswith("---\nname: analysis-setup\n"))
        for needle in ("Never ask for a password, a token", "never commit, push or merge",
                       "ATLASSIAN_API_TOKEN", "gh auth status", "matplotlib",
                       "writing-checker", "Do not write a setup report to a file"):
            self.assertIn(needle, setup)
        self.assertIn("analysis-setup", text("skills/analysis-workflow/SKILL.md"))

    def test_hypotheses_sit_beside_findings(self):
        template = text("skills/report-writing/references/report-template.md")
        finding = template.split("## [Finding 1 as a sentence]", 1)[1].split("## [Finding 2", 1)[0]
        self.assertLess(finding.index("**Hypothesis:**"), finding.index("**Implication:**"))
        self.assertNotRegex(template, r"(?m)^## .*[Hh]ypothes")
        self.assertIn("Aim for why, not only what", text("skills/analysis-workflow/references/method-rules.md"))
        workflow = text("skills/analysis-workflow/SKILL.md")
        explain = workflow.split("## Explain", 1)[1].split("## Write", 1)[0]
        for needle in ("propose the hypotheses", "confirm, reject or add", "Do not pad"):
            self.assertIn(needle, explain)
        self.assertIn("The operator's explanations", workflow.split("## Frame", 1)[1].split("## Design", 1)[0])
        for agent in ("method-reviewer", "report-checker", "writing-checker"):
            with self.subTest(agent=agent):
                self.assertIn("**Hypothesis**", text(f"agents/{agent}.md"))
        self.assertIn("labelled **Hypothesis**", text("AGENTS.example.md").split("## 7.", 1)[1])

    def test_confluence_review_loop(self):
        publishing = text("skills/report-writing/references/confluence-publish.md")
        loop = publishing.split("## Review on Confluence", 1)[1].split("## After publishing", 1)[0]
        for step in ("Read the comments", "Answer in chat first", "Reply under each comment",
                     "When the operator edits the page", "no differences", "version 1",
                     "First run `confluence_page.py diff", "confluence_page.py update"):
            self.assertIn(step, loop)
        self.assertTrue((ROOT / "skills/report-writing/scripts/confluence_page.py").is_file())

    def test_progress_and_review_discipline(self):
        workflow = text("skills/analysis-workflow/SKILL.md")
        informed = workflow.split("## Keeping the operator informed", 1)[1].split("## ", 1)[0]
        self.assertIn("two minutes", informed)
        self.assertIn("in the background", informed)
        shell = workflow.split("## Working safely in the shell", 1)[1].split("---", 1)[0]
        for habit in ("No `rm` with a glob", "file tool", "safe to run twice"):
            self.assertIn(habit, shell)
        self.assertIn("did not get the list", workflow)
        self.assertIn("within 5% of the Profile's maximum", workflow)
        for agent in ("report-checker", "writing-checker"):
            with self.subTest(agent=agent):
                self.assertIn("Re-review without the earlier list", text(f"agents/{agent}.md"))

    def test_shared_runner_is_the_route(self):
        self.assertTrue((ROOT / "skills/analysis-workflow/scripts/run_queries.py").is_file())
        pack = text("skills/analysis-workflow/references/evidence-pack.md")
        self.assertIn("run_queries.py             copy of the plugin's shared query runner", pack)
        self.assertIn("refuses to run while any pack SQL, results", pack)
        self.assertIn("scripts/run_queries.py", text("skills/analysis-workflow/SKILL.md"))

    def test_before_running_checks(self):
        method = text("skills/analysis-workflow/references/method-rules.md")
        section = method.split("## 12. Before running", 1)[1]
        for item in ("ends at the cutoff", "run time are declared", "`ORDER BY`",
                     "activity by day", "authoritative record", "same dates", "series over time",
                     "only what changed", "every topic that uses it"):
            self.assertIn(item, section)
        self.assertIn("**Before running.**", text("agents/method-reviewer.md"))
        self.assertIn("method rules §12", text("skills/analysis-workflow/SKILL.md"))

    def test_number_order_and_known_terms_come_from_the_profile(self):
        rules = text("AGENTS.example.md")
        profile = rules.split("## 1. Evidence pack", 1)[0]
        for row in ("| Number order |", "| Known terms |"):
            self.assertIn(row, profile)
        section = rules.split("## 12. Writing style (blocking)", 1)[1]
        self.assertIn("Never give a percentage alone", section)
        self.assertIn("**Known\n  terms**", section)
        checker = text("agents/writing-checker.md")
        self.assertIn("the wrong order is Low, never High", checker)
        self.assertIn("Do not flag a term in the Profile's **Known terms**", checker)

    def test_publishing_example_and_handover(self):
        publishing = text("skills/report-writing/references/confluence-publish.md")
        example = publishing.split("```html\n", 1)[1].split("```", 1)[0]
        figure = ElementTree.fromstring(example.strip())
        self.assertEqual(figure.attrib["data-width"], "100")
        handover = publishing.split("## After publishing", 1)[1]
        for instruction in ("evidence_index.md", "Commit", "push the analysis branch",
                            "PR description", "authorization"):
            self.assertIn(instruction, handover)


    def test_method_reviewer_reviews_chart_derivations(self):
        reviewer = text("agents/method-reviewer.md")
        inputs = reviewer.split("## Inputs", 1)[1].split("## Process", 1)[0]
        self.assertIn("render_visuals.py", inputs)
        self.assertIn("**Chart derivations.**", reviewer)
        self.assertIn("Charts.derive", reviewer)
        steps = re.findall(r"^(\d+)\. \*\*", reviewer.split("## Process", 1)[1], re.MULTILINE)
        self.assertEqual(steps, [str(i) for i in range(1, len(steps) + 1)])
        self.assertIn("chart derivations in `render_visuals.py`",
                      " ".join(text("skills/analysis-workflow/SKILL.md").split()))

    def test_session_learnings_are_rules(self):
        visuals = text("skills/report-writing/references/visuals.md")
        for rule in ("axis title on every axis", "no gridlines", "Do not print values",
                     "mark known events", "headless Chrome"):
            self.assertIn(rule.lower(), visuals.lower())
        for rule in ("Never a pie chart", "Plot time as time",
                     "Plot the point the story makes", "charts.py", "--check"):
            self.assertIn(rule, visuals)
        self.assertTrue((ROOT / "skills/report-writing/scripts/charts.py").is_file())
        self.assertIn("matplotlib", text("requirements.txt"))
        self.assertIn("a pie chart", text("agents/report-checker.md"))
        self.assertIn("charts.py", text("skills/analysis-workflow/references/evidence-pack.md"))
        method = text("skills/analysis-workflow/references/method-rules.md")
        self.assertIn("## 10. Before saying a measure moved: mix and seasonality", method)
        self.assertIn("## 11. Experiments", method)
        self.assertIn("$cro-experiment-analysis", method)
        profile = text("AGENTS.example.md")
        for row in ("| Naming conventions |", "| Data sources |", "| Experiment method |"):
            self.assertIn(row, profile)
        workflow = text("skills/analysis-workflow/SKILL.md")
        self.assertIn("## Retrospective", workflow)
        self.assertIn("Prefer semantic views", workflow)
        self.assertIn("$cro-experiment-analysis", text("agents/method-reviewer.md"))
        self.assertIn("labelled standard or custom", text("agents/report-checker.md"))

if __name__ == "__main__":
    unittest.main()