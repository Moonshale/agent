# -*- coding: utf-8 -*-
"""Rebuild manifest.csv by scanning the corpus files (front matter)."""

import csv
import os
import re

BASE = r"D:\agent-dev\data\rag_corpus"

rows = []
for cat in sorted(os.listdir(BASE)):
    cat_dir = os.path.join(BASE, cat)
    if not os.path.isdir(cat_dir) or cat.startswith("_"):
        continue
    for name in sorted(os.listdir(cat_dir)):
        if not name.endswith(".txt"):
            continue
        path = os.path.join(cat_dir, name)
        with open(path, encoding="utf-8") as fh:
            head = fh.read(800)
        meta = dict(re.findall(r"^(\w+):\s*(.*)$", head, re.M))
        rows.append(
            [
                cat,
                int(name[:2]),
                meta.get("title", name),
                "",
                meta.get("source", ""),
                meta.get("chars", ""),
                os.path.relpath(path, BASE),
            ]
        )

rows.sort(key=lambda r: (r[0], r[1]))
out = os.path.join(BASE, "manifest.csv")
with open(out, "w", encoding="utf-8-sig", newline="") as fh:
    writer = csv.writer(fh)
    writer.writerow(["category", "index", "title", "kind", "source", "chars", "path"])
    writer.writerows(rows)

print("manifest rows:", len(rows))
per = {}
for r in rows:
    per[r[0]] = per.get(r[0], 0) + 1
for k in sorted(per):
    print(" ", k, per[k])
