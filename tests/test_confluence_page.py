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

    def test_link_with_query_string_is_escaped_once(self):
        _, body = self.cp.md_to_storage("See [the board](https://x.y/z?a=1&b=2) now.")
        self.assertIn('href="https://x.y/z?a=1&amp;b=2"', body)
        self.assertNotIn("&amp;amp;", body)

    def test_diff_accounts_for_sources(self):
        sources = "<h2>Sources</h2><p>Pack folder.</p>"
        _, page = self.cp.md_to_storage(REPORT, sources=sources)
        report = self.cp.markdown_text_lines(REPORT, sources=sources)
        self.assertEqual(self.cp.text_diff(self.cp.storage_text_lines(page), report), [])
        self.assertNotEqual(self.cp.text_diff(self.cp.storage_text_lines(page), self.cp.markdown_text_lines(REPORT)), [])

    def api(self, responses):
        """A client whose call() answers from a list: a dict, or an int status to raise."""
        api = self.cp.Confluence("https://x.y/wiki", "a@b", "t")
        calls = []

        def call(method, path, body=None):
            calls.append((method, path, body))
            answer = responses.pop(0)
            if isinstance(answer, int):
                raise self.cp.ConfluenceError(answer, "message")
            return answer

        api.call = call
        return api, calls

    def test_draft_missing_falls_back_but_other_errors_raise(self):
        page = {"body": {"storage": {"value": "<p>published</p>"}}}
        api, calls = self.api([404, page])
        self.assertEqual(api.page_storage("1"), "<p>published</p>")
        self.assertIn("get-draft=true", calls[0][1])
        self.assertNotIn("get-draft", calls[1][1])
        for status in (429, 500, 403):
            with self.subTest(status=status):
                api, calls = self.api([status, page])
                with self.assertRaises(self.cp.ConfluenceError):
                    api.page_storage("1")
                self.assertEqual(len(calls), 1)
        api, calls = self.api([{"body": {"storage": {"value": "<p>draft</p>"}}}])
        self.assertEqual(api.page_storage("1"), "<p>draft</p>")

    def test_comments_follow_the_next_link(self):
        first = {"results": [{"id": "1"}], "_links": {"next": "/wiki/api/v2/pages/9/inline-comments?cursor=abc%3D&limit=100"}}
        second = {"results": [{"id": "2"}], "_links": {}}
        footer = {"results": [{"id": "3"}]}
        api, calls = self.api([first, second, footer])
        self.assertEqual([c["id"] for c in api.comments("9")], ["1", "2", "3"])
        self.assertIn("cursor=abc%3D", calls[1][1])
        self.assertTrue(calls[1][1].startswith("/api/v2/pages/9/inline-comments"))

    def test_update_keeps_the_page_and_draft_version(self):
        old = {"storage": {"value": "<p>old</p>"}}
        draft = {"status": "draft", "title": "T", "spaceId": "s", "parentId": "p", "version": {"number": 1},
                 "body": old}
        seen = self.cp.fingerprint("<p>old</p>")
        api, calls = self.api([draft, {"version": {"number": 1}}])
        api.update("9", "<p>x</p>", seen)
        body = calls[-1][2]
        self.assertEqual((calls[-1][0], body["version"]["number"], body["status"]), ("PUT", 1, "draft"))
        self.assertEqual(body["body"], {"representation": "storage", "value": "<p>x</p>"})
        published = dict(draft, status="current", version={"number": 4})
        api, calls = self.api([published, {}])
        api.update("9", "<p>x</p>", seen)
        self.assertEqual(calls[-1][2]["version"]["number"], 5)

    def test_update_refuses_when_the_page_changed_after_diff(self):
        edited = {"status": "draft", "title": "T", "spaceId": "s", "version": {"number": 1},
                  "body": {"storage": {"value": "<p>edited by the operator</p>"}}}
        api, calls = self.api([edited])
        with self.assertRaises(self.cp.ConfluenceError):
            api.update("9", "<p>x</p>", self.cp.fingerprint("<p>old</p>"))
        self.assertEqual([c[0] for c in calls], ["GET"])

    def test_base_url_must_be_https(self):
        with self.assertRaises(SystemExit):
            self.cp.Confluence("http://x.y/wiki", "a@b", "t")

    def test_no_token_means_no_network_command(self):
        env = {k: v for k, v in os.environ.items() if k != "ATLASSIAN_API_TOKEN"}
        with mock.patch.dict(os.environ, env, clear=True), self.assertRaises(SystemExit):
            self.cp.main(["--email", "x@y", "--base", "https://x/wiki", "comments", "--page", "1"])


if __name__ == "__main__":
    unittest.main()
