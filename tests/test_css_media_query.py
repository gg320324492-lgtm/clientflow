"""CSS block-structure guard for the web stylesheet.

CF-144 fixed a ``@media (max-width: 720px)`` block in
``apps/web/src/app/globals.css`` that had never been closed.  Everything after
it -- 145 rules covering the overview dashboard, integration settings, the
automation editor and the out-of-band pause panel -- was silently scoped to
mobile widths, so those pages were unstyled on desktop.

These tests parse the stylesheet's brace structure (ignoring braces inside
comments and strings) and pin the shape that regression produced: balanced
braces, the mobile-only rules inside the 720px query, and the shared page
rules at the top level.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
STYLESHEET = REPO_ROOT / "apps" / "web" / "src" / "app" / "globals.css"


@dataclass(frozen=True)
class Rule:
    """A brace-opening block: its nesting depth when it starts and its selector."""

    depth: int
    selector: str
    line: int


def _parse_rules(source: str) -> tuple[list[Rule], int, bool]:
    """Return ``(rules, final_depth, saw_negative_depth)`` for a CSS source.

    Brace counting skips comments and quoted strings so property values such as
    ``content: "{"`` cannot unbalance the result.  ``depth`` on each rule is the
    nesting level *outside* the rule, so a top-level rule has depth 0 and a rule
    directly inside one media query has depth 1.
    """
    rules: list[Rule] = []
    depth = 0
    line = 1
    in_comment = False
    quote: str | None = None
    escaped = False
    saw_negative = False
    selector_start = 0

    index = 0
    length = len(source)
    while index < length:
        char = source[index]

        if char == "\n":
            line += 1
            index += 1
            continue

        if in_comment:
            if char == "*" and source[index + 1 : index + 2] == "/":
                in_comment = False
                index += 2
                continue
            index += 1
            continue

        if quote is not None:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue

        if char == "/" and source[index + 1 : index + 2] == "*":
            in_comment = True
            index += 2
            continue

        if char in "\"'":
            quote = char
            index += 1
            continue

        if char == "{":
            selector = " ".join(source[selector_start:index].split())
            rules.append(Rule(depth=depth, selector=selector, line=line))
            depth += 1
            selector_start = index + 1
        elif char == "}":
            depth -= 1
            if depth < 0:
                saw_negative = True
            selector_start = index + 1

        index += 1

    return rules, depth, saw_negative


def _rules() -> list[Rule]:
    return _parse_rules(STYLESHEET.read_text(encoding="utf-8"))[0]


def _selectors(rules: list[Rule], depth: int) -> list[str]:
    return [rule.selector for rule in rules if rule.depth == depth]


def test_stylesheet_braces_are_balanced() -> None:
    source = STYLESHEET.read_text(encoding="utf-8")
    _, final_depth, saw_negative = _parse_rules(source)

    assert source.count("{") == source.count("}")
    assert final_depth == 0, (
        "globals.css ends inside an unclosed block; a media query or rule lost its closing brace"
    )
    assert not saw_negative, "globals.css has a closing brace with no matching opener"


def test_shared_page_rules_are_not_inside_a_media_query() -> None:
    rules = _rules()
    top_level = _selectors(rules, depth=0)

    for selector in (
        ".overview-freshness",
        ".integration-section",
        ".integration-card-list",
        ".editor-body",
        ".emergency-pause-section",
        ".activity-run-row",
        ".run-timeline-item",
    ):
        assert any(rule.startswith(selector) for rule in top_level), (
            f"{selector} must be a top-level rule; being nested in a media query "
            "would leave the page unstyled on desktop"
        )


def test_mobile_overrides_stay_inside_the_720px_query() -> None:
    rules = _rules()
    mobile_queries = [
        rule for rule in rules if rule.selector.startswith("@media (max-width: 720px)")
    ]

    assert len(mobile_queries) == 1, "expected exactly one 720px media query"
    query = mobile_queries[0]
    assert query.depth == 0, "the 720px media query must be at the top level"

    # Rules that restart directly on the next line have depth query.depth + 1.
    nested = {
        rule.selector for rule in rules if rule.depth == query.depth + 1 and rule.line > query.line
    }
    assert {
        ".activity-run-row",
        ".activity-run-open",
        ".run-timeline-item",
    } <= nested, "the mobile-only overrides must remain inside the 720px query"


def test_editor_single_column_query_is_top_level() -> None:
    rules = _rules()
    editor_queries = [
        rule for rule in rules if rule.selector.startswith("@media (max-width: 1000px)")
    ]

    assert len(editor_queries) == 1, "expected exactly one 1000px media query"
    assert editor_queries[0].depth == 0, "the editor's 1000px query must be top level"

    editor_rules = [
        rule
        for rule in rules
        if rule.depth == editor_queries[0].depth + 1
        and rule.line > editor_queries[0].line
        and rule.selector.startswith(".editor-body")
    ]
    assert editor_rules, "the editor single-column override must live in its own query"
