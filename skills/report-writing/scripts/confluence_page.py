"""Confluence helper for analysis reports: convert, list review comments, diff, reply.

Commands (token from ATLASSIAN_API_TOKEN, injected with `cortex secret run --map`; email
from --email or ATLASSIAN_EMAIL; base URL from --base or CONFLUENCE_BASE_URL, ending /wiki):

    python3 confluence_page.py to-storage report.md page.xhtml \
        [--image visuals/chart.png=study-chart-1-v2.png ...] [--sources "<html>"]
    python3 confluence_page.py comments --page <id>           # inline and footer comments
    python3 confluence_page.py diff --page <id> --markdown report.md   # exit 1 on differences
    python3 confluence_page.py reply --comment <id> --text "..."       # inline-comment reply

`to-storage` writes the Confluence storage format for the report body (the "# " title
line is printed, not included). Images become attachment references; upload the files
first (confluence-publish.md, route A). `diff` compares the text of the page (draft if
one exists) with the text of the markdown, line by line, so edits made on the page can be
copied back to the report and confirmed with zero differences.
"""

import argparse
import base64
import difflib
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path


# Markdown to storage format

def inline(text):
    text = html.escape(text, quote=False)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
                  lambda m: f'<a href="{html.escape(m.group(2))}">{m.group(1)}</a>', text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
    return re.sub(r"`(.+?)`", r"<code>\1</code>", text)


BLOCK_START = re.compile(r"(#{1,6} |\||[-*] |\d+\. |!\[|```)")


def md_to_storage(markdown, images=None, sources=None):
    """Return (title, storage_body). `images` maps markdown image paths to attachment names."""
    images = images or {}
    lines = markdown.split("\n")
    out, title, i = [], None, 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("# ") and title is None:
            title = line[2:].strip()
            i += 1
            continue
        heading = re.match(r"(#{2,6}) (.*)", line)
        if heading:
            level = len(heading.group(1))
            out.append(f"<h{level}>{inline(heading.group(2).strip())}</h{level}>")
            i += 1
            continue
        image = re.match(r"!\[(.*?)\]\((.*?)\)", line)
        if image:
            name = images.get(image.group(2), Path(image.group(2)).name)
            out.append(f'<ac:image ac:align="center" ac:width="1000" ac:alt="{html.escape(image.group(1))}">'
                       f'<ri:attachment ri:filename="{html.escape(name)}" /></ac:image>')
            i += 1
            continue
        if line.startswith("```"):
            block = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1
            out.append('<ac:structured-macro ac:name="code"><ac:plain-text-body><![CDATA['
                       + "\n".join(block) + "]]></ac:plain-text-body></ac:structured-macro>")
            continue
        if line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            head = rows[0]
            body = [r for r in rows[1:] if not set("".join(r)) <= set("-: ")]
            table = "<table><tbody><tr>" + "".join(f"<th><p>{inline(c)}</p></th>" for c in head) + "</tr>"
            for row in body:
                table += "<tr>" + "".join(f"<td><p>{inline(c)}</p></td>" for c in row) + "</tr>"
            out.append(table + "</tbody></table>")
            continue
        listing = re.match(r"([-*]|\d+\.) ", line)
        if listing:
            tag = "ol" if listing.group(1)[0].isdigit() else "ul"
            items = []
            while i < len(lines) and re.match(r"([-*]|\d+\.) ", lines[i]):
                item = [re.sub(r"^([-*]|\d+\.) ", "", lines[i])]
                i += 1
                while i < len(lines) and lines[i].startswith("  ") and lines[i].strip():
                    item.append(lines[i].strip())
                    i += 1
                items.append(" ".join(item))
            out.append(f"<{tag}>" + "".join(f"<li><p>{inline(x)}</p></li>" for x in items) + f"</{tag}>")
            continue
        if line.strip():
            para = [line]
            i += 1
            while i < len(lines) and lines[i].strip() and not BLOCK_START.match(lines[i]):
                para.append(lines[i])
                i += 1
            out.append(f"<p>{inline(' '.join(para))}</p>")
            continue
        i += 1
    if sources:
        out.append(sources)
    return title, "\n".join(out)


# Text of a page or a report, for comparison

def storage_text_lines(storage):
    """Visible text of a storage body, one line per paragraph, list item, heading or cell."""
    s = re.sub(r"<ac:inline-comment-marker[^>]*>|</ac:inline-comment-marker>", "", storage)
    s = re.sub(r"<ac:image.*?</ac:image>", "\n", s, flags=re.S)
    s = re.sub(r"</(p|li|h\d|tr|th|td)>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    return [re.sub(r"\s+", " ", html.unescape(line)).strip() for line in s.split("\n") if line.strip()]


def markdown_text_lines(markdown, images=None):
    _, storage = md_to_storage(markdown, images)
    return storage_text_lines(storage)


def text_diff(page_lines, report_lines):
    return list(difflib.unified_diff(report_lines, page_lines, "report", "page", lineterm="", n=0))


def comment_rows(comments, storage):
    """Each comment with its anchor text, from API v2 comment results and the page body."""
    anchors = {m.group(1): re.sub(r"<[^>]+>", "", m.group(2))
               for m in re.finditer(r'<ac:inline-comment-marker ac:ref="([^"]+)">(.*?)</ac:inline-comment-marker>',
                                    storage, flags=re.S)}
    rows = []
    for c in comments:
        props = c.get("properties") or {}
        ref = props.get("inlineMarkerRef") or props.get("inline-marker-ref")
        selection = props.get("inlineOriginalSelection") or props.get("inline-original-selection")
        body = re.sub(r"<[^>]+>", " ", (c.get("body", {}).get("storage", {}) or {}).get("value", ""))
        rows.append({
            "id": c.get("id"),
            "status": c.get("resolutionStatus") or c.get("status"),
            "anchor": html.unescape(anchors.get(ref) or selection or ""),
            "comment": re.sub(r"\s+", " ", html.unescape(body)).strip(),
        })
    return rows


# Network

class Confluence:
    def __init__(self, base, email, token):
        self.base = base.rstrip("/")
        self.auth = "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": self.auth, "Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        with urllib.request.urlopen(req) as response:
            return json.loads(response.read() or b"{}")

    def page_storage(self, page):
        # A draft is returned when one exists; a published page otherwise.
        try:
            data = self.call("GET", f"/api/v2/pages/{page}?get-draft=true&body-format=storage")
        except urllib.error.HTTPError:
            data = self.call("GET", f"/api/v2/pages/{page}?body-format=storage")
        return data["body"]["storage"]["value"]

    def comments(self, page):
        found = []
        for kind in ("inline-comments", "footer-comments"):
            data = self.call("GET", f"/api/v2/pages/{page}/{kind}?body-format=storage&limit=100")
            found += [dict(c, kind=kind) for c in data.get("results", [])]
        return found

    def reply(self, comment, text):
        body = "".join(f"<p>{html.escape(p)}</p>" for p in text.split("\n\n"))
        return self.call("POST", "/api/v2/inline-comments",
                         {"parentCommentId": comment, "body": {"representation": "storage", "value": body}})


def client(args):
    token = os.environ.get("ATLASSIAN_API_TOKEN")
    email = args.email or os.environ.get("ATLASSIAN_EMAIL")
    base = args.base or os.environ.get("CONFLUENCE_BASE_URL")
    if not (token and email and base):
        sys.exit("Needs ATLASSIAN_API_TOKEN (via cortex secret run), an email and the base URL")
    return Confluence(base, email, token)


def parse_images(pairs):
    return dict(p.split("=", 1) for p in pairs or [])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--email")
    parser.add_argument("--base")
    sub = parser.add_subparsers(dest="command", required=True)
    convert = sub.add_parser("to-storage")
    convert.add_argument("markdown")
    convert.add_argument("output")
    convert.add_argument("--image", action="append", help="markdown path=attachment name")
    convert.add_argument("--sources", help="storage HTML appended at the end")
    listing = sub.add_parser("comments")
    listing.add_argument("--page", required=True)
    compare = sub.add_parser("diff")
    compare.add_argument("--page", required=True)
    compare.add_argument("--markdown", required=True)
    compare.add_argument("--image", action="append")
    answer = sub.add_parser("reply")
    answer.add_argument("--comment", required=True)
    answer.add_argument("--text", required=True)
    args = parser.parse_args(argv)

    if args.command == "to-storage":
        title, body = md_to_storage(Path(args.markdown).read_text(encoding="utf-8"),
                                    parse_images(args.image), args.sources)
        Path(args.output).write_text(body, encoding="utf-8")
        print(title)
        return 0
    api = client(args)
    if args.command == "comments":
        storage = api.page_storage(args.page)
        for row in comment_rows(api.comments(args.page), storage):
            print(f"[{row['id']}] {row['status']} | on: {row['anchor']!r}\n    {row['comment']}")
        return 0
    if args.command == "diff":
        page = storage_text_lines(api.page_storage(args.page))
        report = markdown_text_lines(Path(args.markdown).read_text(encoding="utf-8"), parse_images(args.image))
        lines = text_diff(page, report)
        print("\n".join(lines) if lines else "No differences: the report matches the page.")
        return 1 if lines else 0
    if args.command == "reply":
        print(api.reply(args.comment, args.text).get("id"))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
