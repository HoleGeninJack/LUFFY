#!/usr/bin/env python3
import json
import os
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

ROOT = os.environ.get("GITHUB_WORKSPACE", os.getcwd())
os.chdir(ROOT)
BASE = "266cbc22215201a93c02e37200fe32be98a9e931"
USER_DEV = "7463fefd0f55ae2ba0b919e06527588022893495"
README_PATH = "README.md"
HEADING = "### 📝 Complete TODO List"
TEMP_DEV_PATHS = [
    ".github/todo_inspect.py",
    ".github/todo_apply.py",
    ".github/workflows/todo-inspect.yml",
]
EXPECTED_CHANGED_PY = {
    "luffy/deepscaler/utils.py",
    "luffy/verl/verl/protocol.py",
}


def sh(args, check=True):
    p = subprocess.run(args, cwd=ROOT, capture_output=True)
    out = p.stdout.decode("utf-8", "replace")
    err = p.stderr.decode("utf-8", "replace")
    if check and p.returncode != 0:
        raise RuntimeError("Command failed: %s\nSTDOUT:\n%s\nSTDERR:\n%s" % (args, out, err))
    return out


def git_show(ref, path):
    return sh(["git", "show", "%s:%s" % (ref, path)])


sh(["git", "fetch", "origin", "main", "dev", "--force", "--tags"], check=False)

name_status = sh(["git", "diff", "--name-status", "%s..%s" % (BASE, USER_DEV)])
remove_paths = set()
scan_paths = set()
for raw_line in name_status.splitlines():
    if not raw_line.strip():
        continue
    parts = raw_line.split("\t")
    status = parts[0][0]
    if status in ("R", "C"):
        old_path, new_path = parts[1], parts[2]
        remove_paths.add(old_path)
        if new_path.endswith(".py"):
            scan_paths.add(new_path)
    elif status == "D":
        remove_paths.add(parts[1])
    elif status in ("A", "M"):
        path = parts[1]
        remove_paths.add(path)
        if path.endswith(".py"):
            scan_paths.add(path)
    else:
        path = parts[-1]
        remove_paths.add(path)
        if path.endswith(".py"):
            scan_paths.add(path)

remove_py = {p for p in remove_paths if p.endswith(".py")}
if scan_paths != EXPECTED_CHANGED_PY:
    raise RuntimeError("Unexpected changed Python files: %r" % sorted(scan_paths))

readme = git_show(USER_DEV, README_PATH)
readme_lines = readme.splitlines()
heading_indices = [i for i, line in enumerate(readme_lines) if line.strip() == HEADING]
if len(heading_indices) != 1:
    raise RuntimeError("Expected exactly one TODO heading, found %r" % heading_indices)
heading_idx = heading_indices[0]
section_end = len(readme_lines)
for i in range(heading_idx + 1, len(readme_lines)):
    if re.match(r"^#{1,6}\s+", readme_lines[i]):
        section_end = i
        break

entry_re = re.compile(r"^- \[ \] \*\*(?P<path>.+?):(?P<line>\d+)\*\* - (?P<text>.*)$")
old_entries = []
for i in range(heading_idx + 1, section_end):
    line = readme_lines[i]
    if not line.strip():
        continue
    match = entry_re.match(line)
    if not match:
        raise RuntimeError("Unparseable README TODO line %d: %s" % (i + 1, line))
    item = match.groupdict()
    item["line"] = int(item["line"])
    item["readme_line"] = i + 1
    item["raw"] = line
    old_entries.append(item)

kept_entries = [e for e in old_entries if e["path"] not in remove_py]
removed_old_entries = [e for e in old_entries if e["path"] in remove_py]


def extract_todo_text(line):
    match = re.search(r"#\s*TODO\b:?\s*(.*)$", line)
    if match:
        return match.group(1).strip()
    pos = line.find("TODO")
    if pos >= 0:
        return line[pos + 4:].lstrip(": ").strip()
    return None


fresh_entries = []
scan_summary = {}
for path in sorted(scan_paths):
    try:
        code = git_show(USER_DEV, path)
    except RuntimeError:
        scan_summary[path] = "deleted-or-missing"
        continue
    count = 0
    for lineno, line in enumerate(code.splitlines(), 1):
        if "TODO" not in line:
            continue
        text = extract_todo_text(line)
        if not text:
            continue
        fresh_entries.append({"path": path, "line": lineno, "text": text})
        count += 1
    scan_summary[path] = count

new_entries = kept_entries + fresh_entries
new_entries.sort(key=lambda e: (e["path"], e["line"]))
for prev, nxt in zip(new_entries, new_entries[1:]):
    if (prev["path"], prev["line"]) > (nxt["path"], nxt["line"]):
        raise RuntimeError("Sorted order validation failed near %r -> %r" % (prev, nxt))

formatted_entries = []
for entry in new_entries:
    if "raw" in entry and entry["path"] not in scan_paths:
        formatted_entries.append(entry["raw"])
    else:
        formatted_entries.append(
            "- [ ] **%s:%d** - %s" % (entry["path"], entry["line"], entry["text"])
        )

expected_total = len(old_entries) - len(removed_old_entries) + len(fresh_entries)
if len(new_entries) != expected_total:
    raise RuntimeError("Count mismatch: %d != %d" % (len(new_entries), expected_total))
if len(old_entries) != 226:
    raise RuntimeError("Unexpected baseline entry count: %d" % len(old_entries))
if len(removed_old_entries) != 29:
    raise RuntimeError("Unexpected changed-path baseline count: %d" % len(removed_old_entries))
if scan_summary != {
    "luffy/deepscaler/utils.py": 11,
    "luffy/verl/verl/protocol.py": 7,
}:
    raise RuntimeError("Unexpected fresh scan summary: %r" % scan_summary)
if len(new_entries) != 215:
    raise RuntimeError("Unexpected final entry count: %d" % len(new_entries))

raw_lines = readme.splitlines(keepends=True)
heading_eol = "\r\n" if raw_lines[heading_idx].endswith("\r\n") else "\n"
before_heading_end = "".join(raw_lines[:heading_idx + 1])
from_next_heading = "".join(raw_lines[section_end:])
middle = heading_eol + "".join(line + heading_eol for line in formatted_entries) + heading_eol
new_readme = before_heading_end + middle + from_next_heading
if HEADING not in new_readme:
    raise RuntimeError("Original heading missing after transformation")
if new_readme.count(HEADING) != 1:
    raise RuntimeError("Heading count changed")
Path(ROOT, README_PATH).write_text(new_readme, encoding="utf-8", newline="")

summary = {
    "base": BASE,
    "user_dev": USER_DEV,
    "changed_name_status": name_status,
    "old_count": len(old_entries),
    "removed_changed_baseline_count": len(removed_old_entries),
    "fresh_count": len(fresh_entries),
    "new_count": len(new_entries),
    "scan_summary": scan_summary,
    "changed_new_lines": [
        "- [ ] **%s:%d** - %s" % (e["path"], e["line"], e["text"])
        for e in fresh_entries
    ],
}
print("APPLY_SUMMARY " + json.dumps(summary, ensure_ascii=False, indent=2))

sh(["git", "config", "user.name", "github-actions[bot]"])
sh(["git", "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com"])
for path in TEMP_DEV_PATHS:
    sh(["git", "rm", "-f", "--ignore-unmatch", "--", path], check=False)
sh(["git", "add", "--", README_PATH])
status = sh(["git", "status", "--short"])
print("GIT_STATUS_BEFORE_COMMIT\n" + status)
status_lines = [s for s in status.splitlines() if s.strip()]
for status_line in status_lines:
    if not (status_line.startswith("M  README.md") or status_line.startswith("D  .github/")):
        raise RuntimeError("Unexpected staged/working change: %s" % status_line)

sh(["git", "commit", "-m", "docs: update complete TODO list for dev changes"])
token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
repo = os.environ.get("GITHUB_REPOSITORY")
if token and repo:
    remote_url = "https://x-access-token:%s@github.com/%s.git" % (token, repo)
    sh(["git", "remote", "set-url", "origin", remote_url])
sh(["git", "push", "origin", "HEAD:dev"])
print("PUSHED_DEV_README_UPDATE")


def github_api(method, path, payload=None):
    if not token or not repo:
        return None
    url = "https://api.github.com/repos/%s/%s" % (repo, path.lstrip("/"))
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(req) as response:
            body = response.read().decode("utf-8")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as error:
        print("API_WARNING", method, path, error.code, error.read().decode("utf-8", "replace")[:1000])
        return None


github_api("DELETE", "git/refs/heads/todo-update-test")
issues = github_api("GET", "issues?state=open&per_page=100") or []
for issue in issues:
    title = issue.get("title", "")
    if title.startswith("TODO inspection data run") or title.startswith("TODO plan data run"):
        node_id = issue.get("node_id")
        deleted = False
        if node_id:
            graphql_payload = {
                "query": "mutation($id: ID!) { deleteIssue(input: {issueId: $id}) { clientMutationId } }",
                "variables": {"id": node_id},
            }
            req = urllib.request.Request(
                "https://api.github.com/graphql",
                data=json.dumps(graphql_payload).encode("utf-8"),
                method="POST",
                headers={
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
            try:
                with urllib.request.urlopen(req) as response:
                    graphql_result = json.loads(response.read().decode("utf-8"))
                    deleted = not graphql_result.get("errors")
                    print("GRAPHQL_DELETE_ISSUE", issue.get("number"), graphql_result)
            except urllib.error.HTTPError as error:
                print("GRAPHQL_DELETE_FAILED", issue.get("number"), error.code, error.read().decode("utf-8", "replace")[:1000])
        if not deleted:
            github_api("PATCH", "issues/%s" % issue.get("number"), {"state": "closed"})

print("DONE")
