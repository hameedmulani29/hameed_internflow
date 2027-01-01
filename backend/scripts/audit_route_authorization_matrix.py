#!/usr/bin/env python3
"""Audit PASS matrix entries against route inventory and exact test functions."""

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from scripts.route_inventory import inventory


MATRIX = ROOT / "docs" / "ROUTE_AUTHORIZATION_MATRIX.md"
MAPPING = ROOT / "docs" / "route_test_evidence.json"


def test_function_exists(test_file, test_function):
    path = ROOT / test_file
    if not path.exists():
        return False
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == test_function for node in ast.walk(tree))


def test_route_literal_present(test_file, method, path):
    test_path = ROOT / test_file
    if not test_path.exists():
        return False
    source = test_path.read_text(encoding="utf-8")
    base = path.split("{", 1)[0].rstrip("/")
    return base in source


REQUIRED_EVIDENCE_FIELDS = {
    "test_file",
    "test_function",
    "authorization_boundary",
    "denial_condition",
    "assertion",
    "direct_route_assertion",
}


def main():
    evidence = json.loads(MAPPING.read_text(encoding="utf-8"))
    duplicate_keys = sorted(key for key in evidence if list(evidence).count(key) > 1)
    if duplicate_keys:
        raise SystemExit(json.dumps({"duplicate_mapping_keys": duplicate_keys}, indent=2))
    inv = inventory()
    registered_http = {(item["path"], method) for item in inv["http"] for method in item["methods"]}
    registered_ws = {item["path"] for item in inv["websocket"]}

    invalid_mapping = []
    for key, item in evidence.items():
        method, path = key.split(" ", 1)
        missing_fields = sorted(REQUIRED_EVIDENCE_FIELDS - set(item))
        if missing_fields:
            invalid_mapping.append({"key": key, "reason": "missing_evidence_fields", "fields": missing_fields})
            continue
        if item.get("direct_route_assertion") is not True:
            invalid_mapping.append({"key": key, "reason": "not_direct_route_assertion"})
        if method == "WEBSOCKET":
            route_registered = path in registered_ws
        else:
            route_registered = (path, method) in registered_http
        if not route_registered:
            invalid_mapping.append({"key": key, "reason": "route_not_registered"})
        if not test_function_exists(item["test_file"], item["test_function"]):
            invalid_mapping.append({"key": key, "reason": "test_function_missing"})
        if not test_route_literal_present(item["test_file"], method, path):
            invalid_mapping.append({"key": key, "reason": "route_literal_missing"})

    lines = MATRIX.read_text(encoding="utf-8").splitlines()
    pass_count = 0
    not_count = 0
    changes = 0
    matrix_keys = []

    for index, line in enumerate(lines):
        if not line.startswith("| "):
            continue
        cols = [col.strip() for col in line.strip("|").split("|")]
        if len(cols) < 7 or cols[0] not in {"GET", "POST", "PATCH", "PUT", "DELETE", "WEBSOCKET"}:
            continue
        key = f"{cols[0]} {cols[1].strip('`')}"
        matrix_keys.append(key)
        item = evidence.get(key)
        if item and not any(entry["key"] == key for entry in invalid_mapping):
            exact = (
                f"`{item['test_file']}::{item['test_function']}`; "
                f"boundary: {item['authorization_boundary']}; "
                f"denial: {item['denial_condition']}; "
                f"assertion: {item['assertion']}; "
                f"direct route: yes"
            )
            cols[5] = exact
            cols[6] = "PASS"
            pass_count += 1
        else:
            cols[5] = "No exact route-specific negative-test evidence in an audited test function."
            cols[6] = "NOT DIRECTLY TESTED"
            not_count += 1
        new_line = "| " + " | ".join(cols) + " |"
        if new_line != line:
            changes += 1
        lines[index] = new_line

    duplicate_matrix_keys = sorted({
        key for key in set(matrix_keys) if matrix_keys.count(key) > 1
    })
    if duplicate_matrix_keys:
        invalid_mapping.append({"key": "MATRIX", "reason": "duplicate_route_entries", "duplicates": duplicate_matrix_keys})

    MATRIX.write_text("\n".join(lines) + "\n", encoding="utf-8")
    final_lines = MATRIX.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(final_lines):
        if line.startswith("- Rows with direct route-specific PASS evidence:"):
            final_lines[index] = f"- Rows with direct route-specific PASS evidence: {pass_count}"
        elif line.startswith("- Rows with no direct negative-test evidence:"):
            final_lines[index] = f"- Rows with no direct negative-test evidence: {not_count}"
    MATRIX.write_text("\n".join(final_lines) + "\n", encoding="utf-8")

    print(json.dumps({
        "matrix_rows": pass_count + not_count,
        "pass_entries": pass_count,
        "not_directly_tested_entries": not_count,
        "matrix_rows_changed": changes,
        "invalid_mapping": invalid_mapping,
    }, indent=2))

    if invalid_mapping:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
