#!/usr/bin/env python3
import json, os, re, subprocess, urllib.request
from pathlib import Path

ROOT = os.environ.get("GITHUB_WORKSPACE", os.getcwd())
os.chdir(ROOT)
BASE = "266cbc22215201a93c02e37200fe32be98a9e931"
DEV = "7463fefd0f55ae2ba0b919e06527588022893495"
CHANGED = ["luffy/deepscaler/utils.py", "luffy/verl/verl/protocol.py"]

def sh(args, check=True):
    p = subprocess.run(args, cwd=ROOT, capture_output=True)
    out = p.stdout.decode("utf-8", "replace")
    err = p.stderr.decode("utf-8", "replace")
    if check and p.returncode != 0:
        raise RuntimeError(f"{args}\nSTDOUT:{out}\nSTDERR:{err}")
    return out

def show(ref, path):
    return sh(["git", "show", f"{ref}:{path}"])

def parse_todo_text(line):
    # Mirror the README generator: consume '#' and TODO, optional colon, keep '(author)'.
    m = re.search(r"#\s*TODO\b:?\s*(.*)$", line)
    if m:
        return m.group(1).strip()
    idx = line.find("TODO")
    if idx >= 0:
        return line[idx + 4:].lstrip(": ").strip()
    return None

def scan(ref, path):
    rows=[]
    text=show(ref,path)
    for n,line in enumerate(text.splitlines(),1):
        if "TODO" in line:
            rows.append({"line":n, "text":parse_todo_text(line), "raw":line.rstrip()})
    return rows

readme = show(DEV, "README.md")
rlines = readme.splitlines()
heading = "### 📝 Complete TODO List"
h = next(i for i,l in enumerate(rlines) if l.strip()==heading)
# find next markdown heading after h+1
end = len(rlines)
for j in range(h+1,len(rlines)):
    if re.match(r"^#{1,6}\s+", rlines[j]):
        end=j; break
entry_re = re.compile(r"^- \[ \] \*\*(?P<path>.+?):(?P<line>\d+)\*\* - (?P<text>.*)$")
entries=[]
parse_errors=[]
for i in range(h+1,end):
    line=rlines[i]
    if not line.strip():
        continue
    m=entry_re.match(line)
    if m:
        d=m.groupdict(); d["line"]=int(d["line"]); d["readme_line"]=i+1; d["raw"]=line
        entries.append(d)
    elif line.strip().startswith("-"):
        parse_errors.append({"readme_line":i+1,"line":line})

base_changed_entries=[e for e in entries if e["path"] in CHANGED]
base_other=[e for e in entries if e["path"] not in CHANGED]
scans={}
for path in CHANGED:
    scans[path]={"base":scan(BASE,path), "dev":scan(DEV,path)}

# Candidate regenerated entries for changed paths only.
new_changed=[]
for path in CHANGED:
    for r in scans[path]["dev"]:
        if r["text"]:
            new_changed.append({"path":path,"line":r["line"],"text":r["text"]})
candidate_entries = base_other + new_changed
candidate_entries.sort(key=lambda e:(e["path"], e["line"]))

def fmt(e):
    return f"- [ ] **{e['path']}:{e['line']}** - {e['text']}"
new_section_lines = [heading, ""] + [fmt(e) for e in candidate_entries]
# Preserve one blank line before following heading, matching common layout.
prefix = rlines[:h]
suffix = rlines[end:]
new_readme = "\n".join(prefix + new_section_lines + [""] + suffix)
# Compare old section text to candidate.
old_section = "\n".join(rlines[h:end]).strip("\n")
new_section = "\n".join(new_section_lines)

old_keys=[(e["path"],e["line"],e["text"]) for e in entries]
new_keys=[(e["path"],e["line"],e["text"]) for e in candidate_entries]
old_set=set(old_keys); new_set=set(new_keys)
added=[x for x in new_keys if x not in old_set]
removed=[x for x in old_keys if x not in new_set]

# order validation
order_bad=[]
for a,b in zip(candidate_entries,candidate_entries[1:]):
    if (a["path"],a["line"]) > (b["path"],b["line"]):
        order_bad.append((a,b))

diff = sh(["git","diff","--unified=30",f"{BASE}..{DEV}","--"]+CHANGED)

report = {
  "readme_context_before_heading": [{"n":i+1,"line":rlines[i]} for i in range(max(0,h-8),h+4)],
  "readme_section_end_context": [{"n":i+1,"line":rlines[i]} for i in range(max(0,end-8),min(len(rlines),end+8))],
  "heading_index_zero_based": h,
  "section_end_index_zero_based_exclusive": end,
  "old_entry_count": len(entries),
  "parse_error_count": len(parse_errors),
  "parse_errors": parse_errors[:20],
  "base_changed_entry_count": len(base_changed_entries),
  "base_changed_entries": [{k:e[k] for k in ("readme_line","path","line","text")} for e in base_changed_entries],
  "base_code_scan": {p:scans[p]["base"] for p in CHANGED},
  "dev_code_scan": {p:scans[p]["dev"] for p in CHANGED},
  "candidate_changed_entries": new_changed,
  "candidate_total_count": len(candidate_entries),
  "added_vs_baseline": added,
  "removed_vs_baseline": removed,
  "order_bad_count": len(order_bad),
  "order_bad": order_bad[:5],
  "old_new_section_equal": old_section == new_section,
  "readme_diff_stat": sh(["git","diff","--stat",f"{BASE}..{DEV}","--","README.md"], check=False),
  "code_diff": diff,
  "candidate_changed_readme_lines": [fmt(e) for e in candidate_entries if e["path"] in CHANGED],
  "neighbors": [],
}
# neighbors around changed path positions
for p in CHANGED:
    idx=next((i for i,e in enumerate(candidate_entries) if e["path"]==p), None)
    if idx is not None:
        report["neighbors"].append({"path":p, "start_index":idx, "lines":[fmt(e) for e in candidate_entries[max(0,idx-3):idx+len([x for x in candidate_entries if x['path']==p])+3]]})

text=json.dumps(report,ensure_ascii=False,indent=2)
Path(ROOT,"todo_plan_report.json").write_text(text,encoding="utf-8")
print(text[:50000])
print("REPORT_CHARS",len(text))

token=os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
repo=os.environ.get("GITHUB_REPOSITORY")
if token and repo:
    def api(path,payload=None):
        data=None if payload is None else json.dumps(payload).encode()
        req=urllib.request.Request(f"https://api.github.com/repos/{repo}/{path}",data=data,method="POST" if payload is not None else "GET",headers={"Authorization":f"Bearer {token}","Accept":"application/vnd.github+json","Content-Type":"application/json"})
        with urllib.request.urlopen(req) as r: return json.loads(r.read().decode())
    issue=api("issues",{"title":f"TODO plan data run {os.environ.get('GITHUB_RUN_ID')}","body":"Automated temporary plan report."})
    body=f"### Plan report\n\n```json\n{text[:55000]}\n```"
    api(f"issues/{issue['number']}/comments",{"body":body})
    print("ISSUE",issue["number"])
