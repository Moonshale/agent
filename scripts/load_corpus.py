# -*- coding: utf-8 -*-
"""Load the local RAG corpus into plain Python dicts.

Usage:
    python scripts/load_corpus.py            # print stats
    python scripts/load_corpus.py --sample   # print one document per category
"""

import pathlib
import sys

BASE = pathlib.Path(r"D:\agent-dev\data\rag_corpus")


def load_docs(base=BASE):
    for path in sorted(base.glob("*/*.txt")):
        raw = path.read_text(encoding="utf-8")
        parts = raw.split("---", 2)
        meta = {}
        body = raw
        if len(parts) == 3:
            body = parts[2].strip()
            for line in parts[1].strip().splitlines():
                if ":" in line:
                    key, value = line.split(":", 1)
                    meta[key.strip()] = value.strip()
        yield {
            "doc_id": path.stem,
            "category": path.parent.name,
            "title": meta.get("title", path.stem),
            "source": meta.get("source", ""),
            "license": meta.get("license", ""),
            "text": body,
            "path": str(path),
        }


def main():
    docs = list(load_docs())
    print("documents:", len(docs))
    total = sum(len(d["text"]) for d in docs)
    print("total chars:", total)

    per = {}
    for doc in docs:
        per[doc["category"]] = per.get(doc["category"], 0) + 1
    for category in sorted(per):
        print("  %-24s %d" % (category, per[category]))

    if "--sample" in sys.argv:
        seen = set()
        for doc in docs:
            if doc["category"] in seen:
                continue
            seen.add(doc["category"])
            print("\n--- %s / %s (%d chars) ---" % (doc["category"], doc["title"], len(doc["text"])))
            print(doc["text"][:300].replace("\n", " "))


if __name__ == "__main__":
    main()
