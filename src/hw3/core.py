"""Read-only table access and deterministic artefacts for homework 3."""
from __future__ import annotations
import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COLUMNS = ["indicator", "category", "method", "sensitivity",
           "sensitivity_target", "source_file", "source_page"]
ALLOWED = {
    "category": {"chemical", "physical", "biological", "labile carbon"},
    "sensitivity": {"high", "medium-high", "medium", "low"},
    "sensitivity_target": {"land_use_change", "tillage", "organic_input", "general"},
}
DESCRIPTION = (
    "Read the project's registered soil-health indicators and their source locators. "
    "Use this tool for inventories, counts by category, sensitivity or management "
    "practice, or selecting indicators by those fields. Empty filters return the "
    "complete table. Returns existing assessments, methods, source files and pages; "
    "does not infer scientific accuracy or change the table."
)

def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def encoded(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()

def atomic(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with tmp.open("wb") as f:
        f.write(encoded(value))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)

def event(folder: Path, kind: str, **fields) -> None:
    record = {"time_utc": datetime.now(timezone.utc).isoformat(), "event": kind, **fields}
    data = (json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n").encode()
    fd = os.open(folder / "events.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)

def read_table() -> list[dict]:
    text = (ROOT / "paper/indicators_table.md").read_text(encoding="utf-8-sig")
    lines = [s.strip() for s in text.splitlines() if s.strip().startswith("|")]
    header = [s.strip() for s in lines[0].strip("|").split("|")]
    if header != COLUMNS:
        raise ValueError("Unexpected table schema")
    rows = []
    for line in lines[2:]:
        values = [s.strip() for s in line.strip("|").split("|")]
        if len(values) != len(COLUMNS):
            raise ValueError("Malformed table row")
        row = dict(zip(COLUMNS, values))
        for key, allowed in ALLOWED.items():
            if row[key] not in allowed:
                raise ValueError(f"Invalid {key}")
        source = Path(row["source_file"])
        if source.is_absolute() or ".." in source.parts or "\\" in row["source_file"]:
            raise ValueError("Source must be a relative path without traversal")
        rows.append(row)
    if len({r["indicator"].casefold() for r in rows}) != len(rows):
        raise ValueError("Duplicate indicators")
    return rows

def query(category: str = "", sensitivity: str = "", sensitivity_target: str = "") -> dict:
    filters = {"category": category, "sensitivity": sensitivity,
               "sensitivity_target": sensitivity_target}
    for key, value in filters.items():
        if value and value not in ALLOWED[key]:
            raise ValueError(f"Invalid {key}: {value}")
    rows = [r for r in read_table() if all(not v or r[k] == v for k, v in filters.items())]
    rows.sort(key=lambda row: row["indicator"].casefold())
    # Reuse an existing, previously tested project function.
    from scripts.table_ops import count_by_category
    return {
        "schema_version": 1,
        "source_file": "paper/indicators_table.md",
        "source_sha256": sha(ROOT / "paper/indicators_table.md"),
        "filters": filters,
        "row_count": len(rows),
        "by_category": dict(sorted(count_by_category(rows).items())),
        "by_sensitivity": dict(sorted(Counter(r["sensitivity"] for r in rows).items())),
        "by_target": dict(sorted(Counter(r["sensitivity_target"] for r in rows).items())),
        "rows": rows,
    }

def render(data: dict) -> str:
    lines = ["# Паспорт таблицы индикаторов", "",
             f"Источник: {data['source_file']}",
             f"SHA256: {data['source_sha256']}", f"Всего строк: {data['row_count']}", ""]
    for title, key in [("Категории", "by_category"), ("Чувствительность", "by_sensitivity"),
                       ("Воздействия", "by_target")]:
        lines += [f"## {title}", ""]
        lines += [f"- {k}: {v}" for k, v in data[key].items()]
        lines.append("")
    lines += ["## Зарегистрированные показатели", "",
              "| Показатель | Категория | Чувствительность | Воздействие | Источник | Страница |",
              "|---|---|---|---|---|---|"]
    for row in data["rows"]:
        lines.append("| " + " | ".join(row[k] for k in
                     ["indicator", "category", "sensitivity", "sensitivity_target",
                      "source_file", "source_page"]) + " |")
    return "\n".join(lines) + "\n"
