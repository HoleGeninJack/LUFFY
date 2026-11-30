#!/usr/bin/env python3
import base64
import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path

ROOT = os.environ.get("GITHUB_WORKSPACE", os.getcwd())
os.chdir(ROOT)


def sh(args, check=True):
    p = subprocess.run(args, cwd=ROOT, capture_output=True)
    out = p.stdout.decode("utf-8", "replace")
    err = p.stderr.decode("utf-8", "replace")
    if check and p.returncode != 0:
        raise RuntimeError(f"Command failed {args}: {err}\n{out}")
    return out


sh(["git", "fetch", "origin", "main:refs/remotes/origin/main"], check=False)
head = sh(["git", "rev-parse", "HEAD"]).strip()
try:
    main_sha = sh(["git", "rev-parse", "origin/main"]).strip()
    main_ref = "origin/main"
except Exception:
    main_sha = "266cbc22215201a93c02e37200fe32be98a9e931"
    main_ref = main_sha


def git_text(ref, path):
    return sh(["git", "show", f"{ref}:{path}"])


def scan(ref):
    files = [x for x in sh(["git", "ls-tree", "-r", "--name-only", ref]).splitlines() if x.endswith(".py")]
    all_todo = []
    hash_todo = []
    ci_todo = []
    for path in files:
        try:
            text = git_text(ref, path)
        except Exception:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            rec = {"path": path, "line": lineno, "text": line.strip()}
            if "TODO" in line:
                all_todo.append(rec)
            if re.search(r"#\s*TODO\b", line):
                hash_todo.append(rec)
            if "todo" in line.lower():
                ci_todo.append(rec)
    return {
        "file_count": len(files),
        "all_TODO_count": len(all_todo),
        "hash_TODO_count": len(hash_todo),
        "case_insensitive_count": len(ci_todo),
        "all_TODO": all_todo,
        "hash_TODO": hash_todo,
        "case_insensitive_TODO": ci_todo,
    }


readme_path = Path(ROOT) / "README.md"
readme = readme_path.read_text(encoding="utf-8")
readme_lines = readme.splitlines()
heading = "### 📝 Complete TODO List"
heading_matches = [i + 1 for i, line in enumerate(readme_lines) if heading in line]
heading_line = heading_matches[0] if heading_matches else None
section_end = len(readme_lines) + 1
if heading_line:
    for j in range(heading_line, len(readme_lines)):
        if j + 1 > heading_line and re.match(r"^#{1,3}\s+", readme_lines[j]):
            section_end = j + 1
            break
section = "\n".join(readme_lines[(heading_line - 1 if heading_line else 0):(section_end - 1 if heading_line else 0)])

readme_entries = []
for i, line in enumerate(readme_lines, 1):
    if ".py:" in line and re.match(r"^\s*(?:[-*]|\d+\.)\s+", line):
        readme_entries.append({"line": i, "text": line})

main_scan = scan(main_ref)
dev_scan = scan(head)
changed = sh(["git", "diff", "--name-status", f"{main_ref}...HEAD"])
diff = sh([
    "git", "diff", "--unified=100", f"{main_ref}...HEAD", "--",
    "luffy/deepscaler/utils.py", "luffy/verl/verl/protocol.py"
])
paths = ["luffy/deepscaler/utils.py", "luffy/verl/verl/protocol.py"]
file_data = {}
for path in paths:
    for label, ref in [("main", main_ref), ("dev", head)]:
        try:
            txt = git_text(ref, path)
            file_data[f"{label}:{path}"] = base64.b64encode(txt.encode("utf-8")).decode("ascii")
        except Exception as e:
            file_data[f"{label}:{path}"] = "ERROR: " + repr(e)

summary = {
    "run_id": os.environ.get("GITHUB_RUN_ID"),
    "repository": os.environ.get("GITHUB_REPOSITORY"),
    "head": head,
    "main": main_sha,
    "changed_name_status": changed,
    "readme_lines": len(readme_lines),
    "readme_bytes": len(readme.encode("utf-8")),
    "heading_matches": heading_matches,
    "section_end_line_exclusive": section_end,
    "readme_entry_count": len(readme_entries),
    "readme_first_entries": readme_entries[:15],
    "readme_last_entries": readme_entries[-15:],
    "main_scan_counts": {k: v for k, v in main_scan.items() if not isinstance(v, list)},
    "dev_scan_counts": {k: v for k, v in dev_scan.items() if not isinstance(v, list)},
    "main_files_with_TODO": sorted({r["path"] for r in main_scan["all_TODO"]}),
    "dev_files_with_TODO": sorted({r["path"] for r in dev_scan["all_TODO"]}),
}

parts = [
    ("SUMMARY_JSON", json.dumps(summary, ensure_ascii=False, indent=2)),
    ("README_BASE64", base64.b64encode(readme.encode("utf-8")).decode("ascii")),
    ("README_SECTION", section),
    ("MAIN_TODOS_JSON", json.dumps(main_scan, ensure_ascii=False, indent=2)),
    ("DEV_TODOS_JSON", json.dumps(dev_scan, ensure_ascii=False, indent=2)),
]
for key, value in file_data.items():
    parts.append((f"FILE_BASE64 {key}", value))
parts.append(("DIFF_MAIN_TO_DEV", diff))
report = "\n\n".join(f"===== {name} =====\n{content}" for name, content in parts)
Path(ROOT, "todo_inspect_report.txt").write_text(report, encoding="utf-8")
print(report[:30000])
print("\nREPORT_CHARS", len(report))

token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
repo = os.environ.get("GITHUB_REPOSITORY")
if not token or not repo:
    print("No token/repo environment; skipping issue creation")
    raise SystemExit(0)


def api(path, payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/{path}",
        data=data,
        method="POST" if payload is not None else "GET",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))


try:
    title = f"TODO inspection data run {os.environ.get('GITHUB_RUN_ID')}"
    issue = api("issues", {"title": title, "body": "Automated temporary inspection report. Safe to close."})
    number = issue["number"]
    print("CREATED_ISSUE", number, issue.get("html_url"))
    chunk_size = 45000
    chunks = [report[i:i + chunk_size] for i in range(0, len(report), chunk_size)]
    for idx, chunk in enumerate(chunks, 1):
        body = f"### Report chunk {idx}/{len(chunks)}\n\n```text\n{chunk}\n```"
        api(f"issues/{number}/comments", {"body": body})
    print("ISSUE_NUMBER", number, "CHUNKS", len(chunks))
except Exception as e:
    print("ISSUE_CREATION_FAILED", repr(e))
    raise
