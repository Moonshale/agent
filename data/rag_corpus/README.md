# RAG 测试语料库

`agent-dev` 工作区内的 RAG 实验语料：**10 个类别 × 10 篇 = 100 篇文档，约 9.29 M 字符 / 10.9 MB**，全部为 UTF-8 纯文本，可直接用于切分、embedding、检索和评测。

## 目录结构

```
data/rag_corpus/
├── README.md                 # 本文件
├── manifest.csv              # 100 篇文档的清单（类别/标题/来源/字符数/路径）
├── failures.csv              # 生成时失败的候选（可忽略）
├── 01_中国古典诗文/           # 10 篇
├── 02_中国文化典籍/           # 10 篇
├── 03_世界文学名著/           # 10 篇（英文）
├── 04_计算机技术文档/         # 10 篇
├── 05_网络协议标准/           # 10 篇（RFC）
├── 06_医学健康/              # 10 篇（WHO 事实清单，英文）
├── 07_人工智能论文/           # 10 篇（arXiv，英文）
├── 08_历史人文/              # 10 篇
├── 09_经济金融/              # 10 篇
└── 10_法律法规/              # 10 篇
```

## 文件格式

每篇文档统一为「YAML front matter + 正文」：

```markdown
---
title: 诗经
source: https://raw.githubusercontent.com/chinese-poetry/.../shijing.json
license: public-domain (chinese-poetry 项目整理)
fetched: 2026-12-04
chars: 41416
---

《诗经》正文……
```

`manifest.csv` 列：`category, index, title, kind, source, chars, path`。

## 分类清单

### 01 中国古典诗文（462,903 字符）
诗经、楚辞、全唐诗（卷一）、宋词（卷一）、纳兰性德诗集、幽梦影、唐诗三百首、千家诗、声律启蒙、古文观止

### 02 中国文化典籍（131,990 字符）
论语、大学、孟子（原文）+ 道德经、庄子、荀子、韩非子、孙子兵法、墨子、左传（维基百科条目）

### 03 世界文学名著（4,312,821 字符）
Emma、Persuasion、Moby Dick、Paradise Lost、Hamlet、Macbeth、Julius Caesar、Alice in Wonderland、Leaves of Grass、Songs of Innocence

### 04 计算机技术文档（149,431 字符）
JavaScript 指南、JavaScript Array、HTML 参考、CSS 参考、HTTP 概述、Fetch API、无障碍访问、Web 性能、Web 安全、渐进式 Web 应用

### 05 网络协议标准（2,133,892 字符）
RFC 791 IPv4、RFC 793 TCP、RFC 1035 DNS、RFC 2616 HTTP/1.1、RFC 5321 SMTP、RFC 6455 WebSocket、RFC 7519 JWT、RFC 8259 JSON、RFC 8446 TLS 1.3、RFC 9110 HTTP Semantics

### 06 医学健康（112,829 字符）
糖尿病、高血压、肥胖与超重、心血管疾病、癌症、精神障碍、结核病、艾滋病毒/艾滋病、疟疾、丙型肝炎

### 07 人工智能论文（1,437,077 字符）
GPT-4 Technical Report、LLaMA、Llama 2、Mistral 7B、QLoRA、Segment Anything、FlashAttention-2、Gemini、Llama 3、Phi-3

### 08 历史人文（255,765 字符）
唐朝、罗马帝国、文艺复兴、工业革命、第二次世界大战、丝绸之路、蒙古帝国、法国大革命、冷战、印刷术

### 09 经济金融（53,956 字符）
通货膨胀、国内生产总值、货币政策、股票市场、关税、比特币、中央银行、失业、国际贸易、经济增长

### 10 法律法规（240,546 字符）
民法典、宪法、劳动法、劳动合同法、公司法、消费者权益保护法、网络安全法、数据安全法、个人信息保护法、著作权法

## 数据来源与许可

| 来源 | 用途 | 许可 |
|---|---|---|
| [chinese-poetry](https://github.com/chinese-poetry/chinese-poetry) | 古典诗文、四书 | 公有领域古籍（项目整理） |
| [Project Gutenberg](https://www.gutenberg.org/)（NLTK 镜像） | 英文名著 | Public Domain |
| [MDN Web Docs](https://developer.mozilla.org/) | 计算机文档 | CC BY-SA 2.5 |
| [IETF RFC](https://www.rfc-editor.org/) | 网络协议 | IETF Trust，可自由分发 |
| [WHO Fact Sheets](https://www.who.int/news-room/fact-sheets) | 医学健康 | CC BY-NC-SA 3.0 IGO（**仅限非商业**） |
| [arXiv](https://arxiv.org/) | AI 论文 | 非独占许可，**版权归作者** |
| [中文维基百科](https://zh.wikipedia.org/) | 历史/经济/典籍条目 | CC BY-SA 4.0（需署名） |
| [维基文库](https://zh.wikisource.org/) | 法律法规 | 公有领域 / CC BY-SA |

> 本语料仅用于本地 RAG 实验。对外分发或商用前请逐项确认许可，尤其是 WHO（非商业）和 arXiv（作者版权）。

## 建议的切分与检索参数

| 文档类型 | chunk_size | overlap | 建议分隔符 |
|---|---|---|---|
| 中文古典/现代文 | 400–600 汉字 | 50–80 | `\n\n`、`\n`、`。`、`！`、`？`、`；` |
| 英文小说/论文 | 500–800 tokens | 15% | 段落 + 句号 |
| RFC / 技术文档 | 800–1200 tokens | 10% | 按章节标题切 |
| 法律法规 | 600–900 字 | 50 | 按「第 X 条」切 |

- Embedding 建议 `BAAI/bge-m3`（1024 维，中英通吃）；建库与查询必须同一模型。
- 检索建议混合检索（BM25 + 向量）+ `bge-reranker` 重排，这套语料里 RFC 的精确术语和法条编号特别能体现混合检索的价值。
- 语料里存在**跨文档重复**（如《唐诗三百首》与《全唐诗》），正好可以用来测试去重与多来源融合。

## 加载示例

```python
import pathlib
import re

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
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip()
        yield {
            "doc_id": path.stem,
            "category": path.parent.name,
            "title": meta.get("title", path.stem),
            "source": meta.get("source", ""),
            "text": body,
            "path": str(path),
        }

docs = list(load_docs())
print(len(docs), docs[0]["category"], docs[0]["title"], len(docs[0]["text"]))
```

## 质量说明与已知限制

- 全部 `.txt` 为 UTF-8（无 BOM）、LF 换行；已校验无 HTML 残留、无乱码字符。`manifest.csv` / `failures.csv` 为 UTF-8 with BOM，方便 Excel 直接打开。
- RFC 文本保留原始分页（含换页符与页眉页脚），切分前建议先 `re.sub(r"\f", "\n", text)` 并去掉纯页码行。
- 法律法规来自维基文库，正文首尾带少量站点导航行与版权声明（每篇 10 行以内），切分前可按 `^(本文是|相关|本作品|Public domain)` 过滤。
- MDN 文档为 Markdown，正文开头自带一层 YAML front matter，属正常现象。
- 部分维基条目较短（2–4 K 字符），适合做「短文档召回」的对照样本。
- 古籍为竖排转横排后的纯文本，标点风格不统一（有的用新式标点，有的靠换行断句）。
- 生成时的失败候选见 `failures.csv`（元曲 4 MB 下载不完整、部分维基条目不存在或过短，均已用备选补齐）。

## 重新生成

```powershell
cd D:\agent-dev
python scripts\build_rag_corpus.py            # 全量重建
python scripts\build_rag_corpus.py --only=09  # 只重建某一类
python scripts\rebuild_manifest.py            # 从文件重建 manifest.csv
```
