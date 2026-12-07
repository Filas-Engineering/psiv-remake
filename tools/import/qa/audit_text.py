"""Static audit of the imported text: tags, line widths, lines per page, keys the scripts name but no table has.

    python3 -I tools/import/qa/audit_text.py [DATA_DIR] > source-material/import/qa/audit_text.txt
"""
import collections
import glob
import json
import os
import re
import sys

data = sys.argv[1] if len(sys.argv) > 1 else "source-material/import/qa/data/game_full"
strings = collections.OrderedDict()
for line in open(os.path.join(data, "text", "en.strings"), encoding="utf-8"):
	m = re.match(r"([A-Za-z0-9_.\-]+) = (.*)", line.rstrip("\n"))
	if m:
		strings[m[1]] = m[2]
table = json.load(open(os.path.join(data, "text", "en.json")))["text"]
core = json.load(open(os.path.join(data, "..", "core", "text_en.json")))
core = core.get("text", core)
print(f"en.strings {len(strings)} keys, en.json {len(table)} keys, core text {len(core)} keys")

tags = collections.Counter()
odd = collections.defaultdict(list)
WIDTH = 31  # the original's dialogue window holds 32 characters a line
for key, text in strings.items():
	for t in re.findall(r"\{[^}]*\}", text):
		tags[re.sub(r":.*", ":*}", t)] += 1
	plain = re.sub(r"\{[^}]*\}", "\x00", text)
	if re.search(r"[<>\[\]$@\\^_|~`]", plain.replace("\\n", "")):
		odd["odd characters"].append(f"{key} = {text[:100]}")
	if "{" in plain or "}" in plain:
		odd["unbalanced braces"].append(f"{key} = {text[:100]}")
	if not key.startswith(("dlg.", "msg.", "npc.", "spot.", "obj.", "run.", "cut.")):
		continue
	for page in re.split(r"\{page\}", text):
		lines = re.sub(r"\{[^}]*\}", "", page).split("\\n")
		if len(lines) > 2:
			odd["page of more than 2 lines"].append(f"{key}: {len(lines)} lines: {page[:90]}")
		for l in lines:
			if len(l) > WIDTH + 1:
				odd[f"line longer than {WIDTH + 1} characters"].append(f"{key}: {len(l)}: {l}")
		if page.strip() == "" and text.strip():
			odd["empty page"].append(f"{key} = {text[:100]}")
	if re.search(r"  +", plain) :
		odd["double spaces"].append(f"{key} = {text[:100]}")
	if re.search(r"\b(\w+) \1\b", plain, re.I):
		odd["doubled word"].append(f"{key} = {text[:120]}")
print("tags:", dict(tags))

used = collections.Counter()
for path in glob.glob(os.path.join(data, "events", "**", "*.ev"), recursive=True):
	for line in open(path, encoding="utf-8"):
		for m in re.finditer(r"@([A-Za-z0-9_.\-]+)", line):
			used[m[1]] += 1
allkeys = set(strings) | set(table) | set(core)
missing = [k for k in used if k not in allkeys and not any(a.startswith(k + ".") for a in allkeys)]
dlg_unused = [k for k in strings if k.startswith("dlg.") and k not in used]
print("unused sample:", dlg_unused[:8])
print(f"keys named by event scripts: {len(used)}; not in any table: {len(missing)}; dlg keys no script names: {len(dlg_unused)}")
for k in missing[:60]:
	print("  missing", k)
for name, rows in sorted(odd.items(), key=lambda kv: -len(kv[1])):
	print(f"\n## {name}: {len(rows)}")
	for r in rows[:40]:
		print("  " + r)
