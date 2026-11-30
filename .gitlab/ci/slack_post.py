#!/usr/bin/env python3

# SPDX-FileCopyrightText: Copyright (C) 2021-2026 Software Radio Systems Limited
# SPDX-FileCopyrightText: Copyright (C) 2026 OCUDU contributors
# SPDX-License-Identifier: BSD-3-Clause-Open-MPI

"""
Post a markdown file to Slack.

Usage:
    slack_post.py FILE.md

Posts the markdown to $SLACK_WEBHOOK_URL, a Slack app's incoming webhook (hooks.slack.com/services/...), as Slack
mrkdwn: labelled links, bold (headings too), • and ◦ bullets. Link previews are off.
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

LINK_RE = r"\[([^\]]*)\]\(([^)\s]+)\)"


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def to_slack(markdown: str) -> str:
    """Markdown to Slack mrkdwn: <url|text> links, *bold* (headings too), • and ◦ bullets, &<> escaped."""
    out = []
    for part in re.split(r"(\[[^\]]*\]\([^)\s]+\))", markdown):
        link = re.fullmatch(LINK_RE, part)
        if link:
            out.append(f"<{link[2]}|{esc(link[1]).replace('|', '¦')}>")
        else:
            part = re.sub(r"(?m)^#+ (.+)$", r"*\1*", esc(part))
            out.append(re.sub(r"\*\*(.+?)\*\*", r"*\1*", part))
    text = "".join(out)
    text = re.sub(r"(?m)^- ", "• ", text)
    return re.sub(r"(?m)^ {2,}- ", "    ◦ ", text)


def main() -> None:
    parser = argparse.ArgumentParser(description="Post a markdown file to Slack ($SLACK_WEBHOOK_URL)")
    parser.add_argument("file", help="Markdown file")
    args = parser.parse_args()

    markdown = open(args.file, encoding="utf-8").read()
    payload = {"text": to_slack(markdown).rstrip() + "\n", "unfurl_links": False, "unfurl_media": False}
    req = urllib.request.Request(os.environ["SLACK_WEBHOOK_URL"], json.dumps(payload).encode(),
                                 {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        sys.exit(f"ERROR: Slack answered HTTP {exc.code}: {exc.read().decode(errors='replace')[:300]}")
    print("Posted to Slack")


if __name__ == "__main__":
    main()
