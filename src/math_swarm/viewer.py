"""Inspect View with tool execution spans collapsed by default.

Usage: python -m math_swarm.viewer --log-dir logs/math_swarm --recursive
All arguments are forwarded to Inspect's view command. Only a temporary copy
of the pinned frontend is customized; installed packages and logs are untouched.
"""

from importlib.metadata import version
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory


def customize_frontend(source: Path, destination: Path):
    if version("inspect-ai") != "0.3.257":
        raise RuntimeError("Review the viewer customization before upgrading Inspect 0.3.257")
    javascript = source / "assets" / "index.js"
    contents = javascript.read_text()
    # Inspect has separate default-collapse policies for loaded events and the
    # lightweight timeline skeleton. Keep both consistent. ToolEvent cards
    # already have their own policy; these spans hold nested JSON info events.
    changes = {
        '\treturn (span.type === "tool" || span.type === "subtask") && Boolean(span.children[span.type]);':
        '\tif (span.type === "tool") return true;\n'
        '\treturn (span.type === "tool" || span.type === "subtask") && Boolean(span.children[span.type]);',
        '\t(event) => event.event === "tool" && !event.agent && !event.failed,':
        '\t(event) => event.event === "span_begin" && event.type === "tool",\n'
        '\t(event) => event.event === "tool" && !event.agent && !event.failed,',
    }
    for original, replacement in changes.items():
        if contents.count(original) != 1:
            raise RuntimeError("Inspect frontend changed; refusing to apply an uncertain viewer customization")
        contents = contents.replace(original, replacement)
    shutil.copytree(source, destination)
    (destination / "assets" / "index.js").write_text(contents)


def main():
    from inspect_ai._cli.main import main as inspect_main
    from inspect_ai._view import _dist

    with TemporaryDirectory(prefix="math-swarm-view-") as temporary:
        destination = Path(temporary) / "dist"
        customize_frontend(_dist.resolve_dist_directory(), destination)
        original_dist, original_args = _dist._DIST_DIR, sys.argv
        try:
            _dist._DIST_DIR = destination
            sys.argv = [sys.argv[0], "view", *sys.argv[1:]]
            inspect_main()
        finally:
            _dist._DIST_DIR, sys.argv = original_dist, original_args


if __name__ == "__main__":
    main()
