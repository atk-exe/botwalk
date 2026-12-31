"""Turn a Report into text, JSON or a Mermaid map."""

from __future__ import annotations

import json

from .crawler import Path, Report


def show_path(path: Path) -> str:
    return " > ".join(map(str, path))


def to_text(report: Report) -> str:
    lines: list[str] = []
    for issue in sorted(report.issues, key=lambda i: i.severity):
        lines.append(f"{issue.severity.upper():7} {issue.code}: {show_path(issue.path)}")
        lines.append(f"        {issue.detail}")
    if lines:
        lines.append("")
    if report.skipped:
        lines.append(f"Not clickable here (links, web apps, payments): {', '.join(report.skipped)}")
    if report.truncated:
        lines.append("Stopped at a limit; raise --max-steps or --max-depth to see everything.")
    lines.append(
        f"{len(report.steps)} steps walked, "
        f"{len(report.errors)} errors, {len(report.warnings)} warnings"
    )
    return "\n".join(lines)


def to_json(report: Report) -> str:
    data = {
        "ok": report.ok,
        "truncated": report.truncated,
        "steps": [[str(step) for step in path] for path in report.steps],
        "skipped": report.skipped,
        "issues": [
            {
                "code": issue.code,
                "severity": issue.severity,
                "path": [str(step) for step in issue.path],
                "detail": issue.detail,
            }
            for issue in report.issues
        ],
    }
    return json.dumps(data, ensure_ascii=False, indent=2)


def to_mermaid(report: Report) -> str:
    """Draw the walked paths as a tree; broken steps are red."""
    broken = {issue.path for issue in report.errors}
    ids = {path: f"n{number}" for number, path in enumerate(report.steps)}
    lines = ["flowchart LR"]
    for path, node in ids.items():
        label = path[-1].label.replace("&", "&amp;").replace('"', "&quot;")
        label = label.replace("<", "&lt;").replace("\n", " ")
        lines.append(f'  {node}["{label}"]' + (":::broken" if path in broken else ""))
        if path[:-1] in ids:
            lines.append(f"  {ids[path[:-1]]} --> {node}")
    lines.append("  classDef broken fill:#fdd,stroke:#c00,color:#600")
    return "\n".join(lines) + "\n"
