#!/usr/bin/env python3
"""Print an Attempt's conversation as a short chronological digest.

One line per assistant text and per tool call, with the size and the first
line of each tool result. For reading how the agent worked without loading the
whole transcript, which repeats itself and carries encrypted reasoning.
"""

import argparse
import json
import pathlib
import re


def shorten(text, width):
    text = " ".join(str(text).split())
    return text if len(text) <= width else text[: width - 1] + "…"


def result_of(root, call_id):
    path = root / "tool_results" / (call_id + ".txt")
    if not re.fullmatch(r"[\w.-]+", call_id) or not path.is_file():
        return None
    return path.read_text(encoding="utf-8", errors="replace")


def text_of(message):
    content = message.get("content")
    if isinstance(content, str):
        return content
    return " ".join(
        part.get("text", "") for part in content or []
        if isinstance(part, dict) and part.get("type") == "text"
    )


def lines_of(root, conversation, width):
    with open(root / "transcript.jsonl", encoding="utf-8") as handle:
        for raw in handle:
            record = json.loads(raw)
            name = record.get("conversation", "")
            if record.get("kind") != "response" or not name.startswith(conversation):
                continue
            message = record.get("message") or {}
            prefix = "{} {}".format(record.get("at", "")[11:19], name)
            text = text_of(message)
            if text.strip():
                yield "{}  “{}”".format(prefix, shorten(text, width * 2))
            for call in message.get("tool_calls") or []:
                result = result_of(root, call.get("id") or "")
                shown = "no result" if result is None else "{} B: {}".format(
                    len(result), shorten(result, width))
                yield "{}  {} {} [{}] → {}".format(
                    prefix, call.get("name"),
                    shorten(json.dumps(call.get("args"), ensure_ascii=False), width),
                    call.get("id"), shown)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=pathlib.Path)
    parser.add_argument("--conversation", default="step/",
                        help="prefix: step/ (default), step/implement, subagent, advisor")
    parser.add_argument("--grep", help="only lines matching this regex")
    parser.add_argument("--width", type=int, default=160)
    parser.add_argument("--full", metavar="CALL_ID", help="print one complete tool result")
    args = parser.parse_args()
    if args.full:
        result = result_of(args.archive, args.full)
        if result is None:
            parser.error("no result for {}".format(args.full))
        print(result)
        return
    for line in lines_of(args.archive, args.conversation, args.width):
        if not args.grep or re.search(args.grep, line):
            print(line)


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        pass
