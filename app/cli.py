"""Command line: ask a question, read the answer.

    python3 -m app.cli "Is plant 1010 at risk, and why?"      # live if ANTHROPIC_API_KEY is set (in the environment or in .env)
    python3 -m app.cli --offline                              # no key, no network: the fixed rule and the template
    python3 -m app.cli --full --save demo/sample_run.md       # the full briefing and the audit trail, saved

It holds no logic: the pipeline answers, this file prints.
"""
import argparse
import sys
from pathlib import Path

from app.context import ROOT
from app.llm import Client, load_env_file
from app.pipeline import answer, document, terminal
from app.tools import Toolbox

DEFAULT_QUESTION = "Is plant 1010 at risk, and why?"


def main(argv=None, out=None, env_file=None):
    out = out or sys.stdout
    parser = argparse.ArgumentParser(prog="python3 -m app.cli", description="Supplier delay risk agent")
    parser.add_argument("question", nargs="?", default=DEFAULT_QUESTION, help="the question (default: %s)" % DEFAULT_QUESTION)
    parser.add_argument("--offline", action="store_true", help="do not use a model, even if a key is set")
    parser.add_argument("--full", action="store_true", help="print the full briefing and the audit trail")
    parser.add_argument("--save", metavar="FILE", help="write the full briefing and audit trail to FILE")
    args = parser.parse_args(argv)
    load_env_file(str(env_file or ROOT / ".env"))
    try:
        box = Toolbox()
    except (OSError, ValueError, KeyError) as error:
        print("Could not load the data or the context files: %s" % error, file=out)
        return 2
    try:
        client = None if args.offline else Client()
        result = answer(args.question, box, client)
    finally:
        box.close()
    text = document(result)
    if args.save:
        Path(args.save).parent.mkdir(parents=True, exist_ok=True)
        Path(args.save).write_text(text, encoding="utf-8")
    print(text if args.full else terminal(result), file=out)
    if args.save:
        print("Saved to %s" % args.save, file=out)
    return 0 if result["verification"]["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
