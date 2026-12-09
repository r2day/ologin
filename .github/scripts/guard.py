#!/usr/bin/env python3
"""Safeguards that the existing build workflows do not cover.

policy   Fail when a workflow can push an image on pull_request,
         or when a retired shell workflow still runs on push.
secrets  Fail when the commit range adds a private key or a live token.
gofmt    Fail when a changed Go file is not gofmt-clean.

Historical credentials already in the tree are not scanned. Only lines
added in the range are checked, so this job stays green until someone
introduces a new secret.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

PUSH_EVENT = re.compile(
    r"github\.event_name\s*==\s*['\"]push['\"]"
    r"|github\.event_name\s*!=\s*['\"]pull_request['\"]"
)
ZERO = "0000000000000000000000000000000000000000"
RETIRED = {"android.yml", "mac.yml", "windows.yml"}
CRED_FILE = re.compile(
    r"(^|/)(config\.ya?ml|public\.ya?ml|\.env)$|(^|/)[^/]+\.pem$|id_rsa$"
)
TOKEN_RULES = [
    (re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----"), "private key"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "aws access key"),
    (re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"), "github token"),
    (re.compile(r"\bgho_[A-Za-z0-9]{20,}\b"), "github oauth token"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "github fine-grained token"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"), "slack token"),
    (re.compile(r"\bsk_live_[A-Za-z0-9]{10,}\b"), "stripe live key"),
]
CRED_RULE = re.compile(
    r"(?i)\b(?:jwt\.key|rpc\.auth_token|rpc\.token|smtp\.password|redis\.password)"
    r"\s*:\s*['\"]?[A-Za-z0-9+/=_!$%*\-]{8,}"
)


def workflows(root: Path) -> list[Path]:
    directory = root / ".github" / "workflows"
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.iterdir()
        if path.suffix in {".yml", ".yaml"} and path.is_file()
    )


def has_pull_request(text: str) -> bool:
    return re.search(r"(?m)^  pull_request:\s*(?:$|#)", text) is not None


def gated(condition: str) -> bool:
    return bool(condition) and PUSH_EVENT.search(condition) is not None


def job_if_before(lines: list[str], steps_index: int) -> str:
    found = []
    for index in range(steps_index - 1, -1, -1):
        if re.match(r"^  [A-Za-z0-9_-]+:\s*(?:$|#)", lines[index]):
            break
        match = re.match(r"^    if:\s*(.+)$", lines[index])
        if match:
            found.append(match.group(1).strip())
    return " ".join(reversed(found))


def iter_steps(lines: list[str]):
    index = 0
    while index < len(lines):
        if not re.match(r"^\s+steps:\s*$", lines[index]):
            index += 1
            continue
        steps_at = index
        index += 1
        while index < len(lines) and lines[index].strip() == "":
            index += 1
        if index >= len(lines):
            return
        marker = re.match(r"^(\s*)- ", lines[index])
        if not marker:
            continue
        step_indent = len(marker.group(1))
        parent_if = job_if_before(lines, steps_at)
        current: list[tuple[int, str]] = []
        while index < len(lines):
            line = lines[index]
            if line.strip() == "":
                current.append((index, line))
                index += 1
                continue
            indent = len(line) - len(line.lstrip(" "))
            if indent <= step_indent and not line.startswith(" " * step_indent + "- "):
                break
            if indent == step_indent and line.startswith(" " * step_indent + "- "):
                if current:
                    yield parent_if, step_indent, current
                current = [(index, line)]
            else:
                current.append((index, line))
            index += 1
        if current:
            yield parent_if, step_indent, current


def step_if(step_lines: list[str], step_indent: int) -> str:
    key_indent = step_indent + 2
    for line in step_lines[1:]:
        if line.strip() == "":
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent < key_indent:
            break
        stripped = line.strip()
        if indent == key_indent and stripped.startswith("if:"):
            return stripped.split(":", 1)[1].strip()
        if indent == key_indent and (
            stripped.startswith("run:") or stripped.startswith("uses:") or stripped.startswith("with:")
        ):
            break
    return ""


def push_kind(step_lines: list[str]) -> str | None:
    blob = "\n".join(step_lines)
    if "mr-smithers-excellent/docker-build-push" in blob or "docker-build-push@" in blob:
        return "smithers"
    if "docker/build-push-action" in blob:
        match = re.search(r"(?m)^\s*push:\s*(.+)$", blob)
        if not match:
            return None
        value = match.group(1).strip()
        if value in {"false", "'false'", '"false"'}:
            return None
        if "SHOULD_PUSH" in value or PUSH_EVENT.search(value):
            return None
        return "build-push"
    if re.search(r"(?m)^\s*docker push\b", blob):
        return "docker-push"
    return None


def policy_text(name: str, text: str) -> list[str]:
    problems = []
    if Path(name).name in RETIRED and re.search(r"(?m)^  push:\s*(?:$|#)", text):
        problems.append(
            f"{name}: retired shell workflow still runs on push; the live build is build-apps.yml"
        )
    pull_request = has_pull_request(text)
    if "SHOULD_PUSH" in text and pull_request and "github.event_name" not in text:
        problems.append(f"{name}: SHOULD_PUSH is set without checking github.event_name")
    lines = text.splitlines()
    for parent_if, step_indent, numbered in iter_steps(lines):
        step_lines = [line for _, line in numbered]
        kind = push_kind(step_lines)
        if not kind or not pull_request:
            continue
        condition = step_if(step_lines, step_indent)
        if gated(condition) or gated(parent_if):
            continue
        label = step_lines[0].strip()
        problems.append(
            f"{name}: {kind} runs on pull_request without a push-only if ({label})"
        )
    return problems


def policy(root: Path) -> int:
    problems = []
    for path in workflows(root):
        problems.extend(policy_text(path.name, path.read_text(encoding="utf-8")))
    if problems:
        print("\n".join(problems))
        return 1
    print("workflow policy ok")
    return 0


def diff_range() -> tuple[str, str] | None:
    event = os.environ.get("GUARD_EVENT", "")
    base = os.environ.get("GUARD_BASE", "").strip()
    head = os.environ.get("GUARD_HEAD", "").strip() or "HEAD"
    if event == "workflow_dispatch" or not base or base == ZERO:
        print("no comparable base; skip diff checks")
        return None
    return base, head


def added_lines(base: str, head: str):
    diff = subprocess.check_output(
        ["git", "diff", "-U0", "--diff-filter=AM", base, head],
        text=True,
        errors="replace",
    )
    path = ""
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            path = line[6:]
            continue
        if line.startswith("+") and not line.startswith("+++"):
            yield path, line[1:]


def secrets() -> int:
    span = diff_range()
    if span is None:
        return 0
    base, head = span
    found = []
    for path, line in added_lines(base, head):
        if path.startswith("vendor/") or path.endswith(("go.sum", "yarn.lock", "package-lock.json")):
            continue
        for pattern, label in TOKEN_RULES:
            if pattern.search(line):
                found.append(f"{path}: added line looks like a {label}")
                break
        else:
            if CRED_FILE.search(path) and CRED_RULE.search(line):
                found.append(f"{path}: added line assigns a credential")
    if found:
        print("\n".join(found))
        return 1
    print("no new credentials in the diff")
    return 0


def gofmt() -> int:
    span = diff_range()
    if span is None:
        return 0
    base, head = span
    output = subprocess.check_output(
        ["git", "diff", "--name-only", "--diff-filter=ACM", base, head, "--", "*.go"],
        text=True,
    )
    files = [line for line in output.splitlines() if line.strip()]
    if not files:
        print("no changed Go files")
        return 0
    bad = subprocess.check_output(["gofmt", "-l", *files], text=True)
    if bad.strip():
        print(bad, end="" if bad.endswith("\n") else "\n")
        print("run gofmt -w on the files above")
        return 1
    print("gofmt ok")
    return 0


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in {"policy", "secrets", "gofmt"}:
        print("usage: guard.py policy|secrets|gofmt", file=sys.stderr)
        return 2
    command = sys.argv[1]
    if command == "policy":
        return policy(Path("."))
    if command == "secrets":
        return secrets()
    return gofmt()


if __name__ == "__main__":
    sys.exit(main())
