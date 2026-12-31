"""Confluence helper: markdown conversion, page-against-report diff and comment anchors. No network."""

import importlib.util
import os
from unittest import mock
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load():
    spec = importlib.util.spec_from_file_location(
        "confluence_page", ROOT / "skills/report-writing/scripts/confluence_page.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REPORT = """# A finding stated as the title

*Placeholder population | Placeholder dates*

## Executive summary

**Lead sentence with 412 of 1,830 customers (23%).**

- **First bullet** with `code` and a link to [the pack](https://example.org/pack).
- Second bullet that wraps
  onto a second line.

![Chart alt](visuals/chart.png)

| Group | Count |
|---|---|
| New | 5 |

**Hypothesis:** placeholder explanation.
"""


class ConfluencePageTests(unittest.TestCase):
    def setUp(self):
        self.cp = load()

    def test_to_storage(self):
        title, body = self.cp.md_to_storage(REPORT, {"visuals/chart.png": "study-chart-1-v2.png"})
        self.assertEqual(title, "A finding stated as the title")
        self.assertNotIn("A finding stated as the title", body)
        self.assertIn("<h2>Executive summary</h2>", body)
        self.assertIn("<strong>Lead sentence with 412 of 1,830 customers (23%).</strong>", body)
        self.assertIn('<a href="https://example.org/pack">the pack</a>', body)
        self.assertIn("<li><p>Second bullet that wraps onto a second line.</p></li>", body)
        self.assertIn('ri:filename="study-chart-1-v2.png"', body)
        self.assertIn("<th><p>Group</p></th>", body)
        self.assertIn("<td><p>5</p></td>", body)
        self.assertNotIn("---", body)

    def test_diff_is_empty_for_the_same_text_and_shows_page_edits(self):
        _, body = self.cp.md_to_storage(REPORT)
        report = self.cp.markdown_text_lines(REPORT)
        # Confluence adds comment markers and attributes; the text is unchanged.
        page = body.replace("<p>", '<p local-id="x">').replace(
            "placeholder explanation", '<ac:inline-comment-marker ac:ref="r1">placeholder</ac:inline-comment-marker> explanation')
        self.assertEqual(self.cp.text_diff(self.cp.storage_text_lines(page), report), [])
        edited = page.replace("Second bullet that wraps onto a second line.", "Second bullet, edited on the page.")
        diff = self.cp.text_diff(self.cp.storage_text_lines(edited), report)
        self.assertIn("+Second bullet, edited on the page.", diff)
        self.assertIn("-Second bullet that wraps onto a second line.", diff)

    def test_comment_rows_carry_their_anchor(self):
        storage = '<p>Text <ac:inline-comment-marker ac:ref="abc">anchored words</ac:inline-comment-marker> here.</p>'
        comments = [{"id": "1", "resolutionStatus": "open", "properties": {"inlineMarkerRef": "abc"},
                     "body": {"storage": {"value": "<p>Lead with the rate &amp; quantify</p>"}}},
                    {"id": "2", "status": "current", "properties": {},
                     "body": {"storage": {"value": "<p>Footer note</p>"}}}]
        rows = self.cp.comment_rows(comments, storage)
        self.assertEqual(rows[0]["anchor"], "anchored words")
        self.assertEqual(rows[0]["comment"], "Lead with the rate & quantify")
        self.assertEqual(rows[1]["anchor"], "")

    def test_no_token_means_no_network_command(self):
        env = {k: v for k, v in os.environ.items() if k != "ATLASSIAN_API_TOKEN"}
        with mock.patch.dict(os.environ, env, clear=True), self.assertRaises(SystemExit):
            self.cp.main(["--email", "x@y", "--base", "https://x/wiki", "comments", "--page", "1"])


if __name__ == "__main__":
    unittest.main()
