# -*- coding: utf-8 -*-
"""Build a 10-category x 10-document RAG test corpus under D:\agent-dev\data\rag_corpus.

Sources are public: chinese-poetry (public-domain classics), Project Gutenberg
(via NLTK mirror), MDN, IETF RFC, WHO fact sheets, arXiv, Chinese Wikipedia,
and Wikisource.  Everything is downloaded over HTTPS and normalised to UTF-8 text.
"""

import csv
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = r"D:\agent-dev\data\rag_corpus"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) dsh-rag-corpus/1.0"
MAX_CHARS = 1_500_000
PER_CATEGORY = 10


def log(msg):
    print(msg, flush=True)


def fetch(url, timeout=120, retries=3):
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                chunks = []
                total = 0
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    total += len(chunk)
                return b"".join(chunks)
        except urllib.error.HTTPError as exc:
            last = exc
            time.sleep(10 if exc.code == 429 else 2 * (attempt + 1))
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(2 * (attempt + 1))
    raise last


def decode(raw):
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def strip_html(fragment):
    fragment = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", fragment)
    fragment = re.sub(r"(?is)<br\s*/?>", "\n", fragment)
    fragment = re.sub(r"(?is)</(p|div|li|h[1-6]|tr|section|article|blockquote|pre)>", "\n", fragment)
    fragment = re.sub(r"(?is)<[^>]+>", "", fragment)
    fragment = html.unescape(fragment)
    fragment = fragment.replace("\u00a0", " ")
    fragment = re.sub(r"[ \t]+", " ", fragment)
    fragment = re.sub(r" *\n *", "\n", fragment)
    fragment = re.sub(r"\n{3,}", "\n\n", fragment)
    return fragment.strip()


def html_to_text(page, prefer=("article", "main")):
    body = None
    for tag in prefer:
        m = re.search(r"(?is)<%s[^>]*>(.*?)</%s>" % (tag, tag), page)
        if m and len(m.group(1)) > 2000:
            body = m.group(1)
            break
    if body is None and 'class="mw-parser-output"' in page:
        start = page.index('class="mw-parser-output"')
        start = page.index(">", start) + 1
        end = page.find('<div class="printfooter"', start)
        if end == -1:
            end = page.find("<!-- \n NewPP limit report", start)
        body = page[start : end if end != -1 else len(page)]
    if body is None:
        body = page
    return strip_html(body)


def flatten_json(obj, out):
    if isinstance(obj, str):
        return
    if isinstance(obj, dict):
        for key in ("title", "chapter", "section", "author", "rhythmic", "nickname"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                out.append(val.strip())
        for key, val in obj.items():
            if key in ("comment", "comments", "abstract"):
                continue
            if key in ("content", "paragraphs", "para", "lines"):
                if isinstance(val, list):
                    for line in val:
                        if isinstance(line, str) and line.strip():
                            out.append(line.strip())
                        elif isinstance(line, (dict, list)):
                            flatten_json(line, out)
                elif isinstance(val, str) and val.strip():
                    out.append(val.strip())
            elif isinstance(val, (list, dict)):
                flatten_json(val, out)
    elif isinstance(obj, list):
        for item in obj:
            flatten_json(item, out)


def poetry_to_text(raw):
    data = json.loads(decode(raw))
    out = []
    flatten_json(data, out)
    text = "\n".join(out)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def wiki_text(title):
    url = (
        "https://zh.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1"
        "&redirects=1&format=json&formatversion=2&titles=" + urllib.parse.quote(title)
    )
    data = json.loads(decode(fetch(url)))
    pages = data.get("query", {}).get("pages", [])
    if not pages:
        raise RuntimeError("no page")
    page = pages[0]
    if page.get("missing"):
        raise RuntimeError("missing page: " + title)
    text = page.get("extract", "")
    if len(text) < 500:
        raise RuntimeError("extract too short (%d chars)" % len(text))
    return text


def wikisource_text(title):
    url = (
        "https://zh.wikisource.org/w/api.php?action=parse&prop=text&format=json"
        "&formatversion=2&redirects=1&page=" + urllib.parse.quote(title)
    )
    data = json.loads(decode(fetch(url)))
    if "error" in data:
        raise RuntimeError(data["error"].get("info", "parse error"))
    page_html = data["parse"]["text"]
    text = html_to_text(page_html)
    if len(text) < 800:
        raise RuntimeError("text too short (%d chars)" % len(text))
    return text


def arxiv_text(arxiv_id):
    url = "https://arxiv.org/html/" + arxiv_id
    page = decode(fetch(url))
    text = html_to_text(page)
    if len(text) < 3000:
        raise RuntimeError("html version unavailable (%d chars)" % len(text))
    return text


def rfc_text(number):
    url = "https://www.rfc-editor.org/rfc/rfc%d.txt" % number
    raw = decode(fetch(url))
    if len(raw) < 1000:
        raise RuntimeError("rfc too short")
    return raw


def main_text(raw):
    text = decode(raw)
    if len(text) < 500:
        raise RuntimeError("too short")
    return text


def safe_name(name, limit=60):
    name = re.sub(r'[<>:"/\\|?*\r\n\t]', " ", name)
    name = re.sub(r"\s+", "_", name).strip("._ ")
    return name[:limit] or "untitled"


def write_doc(cat_dir, index, title, source, license_note, text):
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n\n[内容过长，已截断]\n"
    path = os.path.join(cat_dir, "%02d_%s.txt" % (index, safe_name(title)))
    header = (
        "---\n"
        "title: %s\n"
        "source: %s\n"
        "license: %s\n"
        "fetched: %s\n"
        "chars: %d\n"
        "---\n\n"
        % (title, source, license_note, time.strftime("%Y-%m-%d"), len(text))
    )
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(header + text)
    return path, len(text)


CATEGORIES = [
    {
        "id": "01_中国古典诗词",
        "license": "public-domain (chinese-poetry 项目整理)",
        "items": [
            ("诗经", "poetry", "诗经/shijing.json"),
            ("楚辞", "poetry", "楚辞/chuci.json"),
            ("全唐诗（卷一）", "poetry", "全唐诗/poet.tang.0.json"),
            ("宋词（卷一）", "poetry", "宋词/ci.song.0.json"),
            ("元曲", "poetry", "元曲/yuanqu.json"),
            ("曹操诗集", "poetry", "曹操诗集/caocao.json"),
            ("纳兰性德诗集", "poetry", "纳兰性德/纳兰性德诗集.json"),
            ("幽梦影", "poetry", "幽梦影/youmengying.json"),
            ("唐诗三百首", "poetry", "蒙学/tangshisanbaishou.json"),
            ("千家诗", "poetry", "蒙学/qianjiashi.json"),
            ("声律启蒙", "poetry", "蒙学/shenglvqimeng.json"),
            ("古文观止", "poetry", "蒙学/guwenguanzhi.json"),
            ("文字蒙求", "poetry", "蒙学/wenzimengqiu.json"),
        ],
    },
    {
        "id": "02_中国文化典籍",
        "license": "public-domain / CC BY-SA 4.0 (维基百科条目)",
        "items": [
            ("论语", "poetry", "论语/lunyu.json"),
            ("大学", "poetry", "四书五经/daxue.json"),
            ("中庸", "poetry", "四书五经/zhongyong.json"),
            ("孟子", "poetry", "四书五经/mengzi.json"),
            ("道德经", "wiki", "道德经"),
            ("庄子", "wiki", "庄子"),
            ("荀子", "wiki", "荀子"),
            ("韩非子", "wiki", "韩非子"),
            ("孙子兵法", "wiki", "孙子兵法"),
            ("墨子", "wiki", "墨子"),
            ("左传", "wiki", "左传"),
            ("礼记", "wiki", "礼记"),
            ("周易", "wiki", "周易"),
        ],
    },
    {
        "id": "03_世界文学名著",
        "license": "public-domain (Project Gutenberg / NLTK)",
        "items": [
            ("Emma", "gutenberg", "austen-emma.txt"),
            ("Persuasion", "gutenberg", "austen-persuasion.txt"),
            ("Moby Dick", "gutenberg", "melville-moby_dick.txt"),
            ("Paradise Lost", "gutenberg", "milton-paradise.txt"),
            ("Hamlet", "gutenberg", "shakespeare-hamlet.txt"),
            ("Macbeth", "gutenberg", "shakespeare-macbeth.txt"),
            ("Julius Caesar", "gutenberg", "shakespeare-caesar.txt"),
            ("Alice in Wonderland", "gutenberg", "carroll-alice.txt"),
            ("Leaves of Grass", "gutenberg", "whitman-leaves.txt"),
            ("Songs of Innocence", "gutenberg", "blake-poems.txt"),
            ("The Ball and the Cross", "gutenberg", "chesterton-ball.txt"),
            ("The King James Bible", "gutenberg", "bible-kjv.txt"),
            ("The Man Who Was Thursday", "gutenberg", "chesterton-thursday.txt"),
        ],
    },
    {
        "id": "04_计算机技术文档",
        "license": "CC BY-SA 2.5 (MDN)",
        "items": [
            ("JavaScript 指南", "mdn", "files/en-us/web/javascript/guide/index.md"),
            ("JavaScript Array", "mdn", "files/en-us/web/javascript/reference/global_objects/array/index.md"),
            ("HTML 参考", "mdn", "files/en-us/web/html/index.md"),
            ("CSS 参考", "mdn", "files/en-us/web/css/index.md"),
            ("HTTP 概述", "mdn", "files/en-us/web/http/index.md"),
            ("Fetch API", "mdn", "files/en-us/web/api/fetch_api/index.md"),
            ("无障碍访问", "mdn", "files/en-us/web/accessibility/index.md"),
            ("Web 性能", "mdn", "files/en-us/web/performance/index.md"),
            ("Web 安全", "mdn", "files/en-us/web/security/index.md"),
            ("渐进式 Web 应用", "mdn", "files/en-us/web/progressive_web_apps/index.md"),
            ("JavaScript 函数", "mdn", "files/en-us/web/javascript/reference/functions/index.md"),
            ("HTML 表单", "mdn", "files/en-us/web/html/reference/elements/form/index.md"),
        ],
    },
    {
        "id": "05_网络协议标准",
        "license": "IETF Trust (RFC, 可自由分发)",
        "items": [
            ("RFC 791 IPv4", "rfc", 791),
            ("RFC 793 TCP", "rfc", 793),
            ("RFC 1035 DNS", "rfc", 1035),
            ("RFC 2616 HTTP/1.1", "rfc", 2616),
            ("RFC 5321 SMTP", "rfc", 5321),
            ("RFC 6455 WebSocket", "rfc", 6455),
            ("RFC 7519 JWT", "rfc", 7519),
            ("RFC 8259 JSON", "rfc", 8259),
            ("RFC 8446 TLS 1.3", "rfc", 8446),
            ("RFC 9110 HTTP Semantics", "rfc", 9110),
            ("RFC 6749 OAuth 2.0", "rfc", 6749),
            ("RFC 7230 HTTP/1.1 消息语法", "rfc", 7230),
        ],
    },
    {
        "id": "06_医学健康",
        "license": "CC BY-NC-SA 3.0 IGO (WHO)",
        "items": [
            ("糖尿病", "who", "diabetes"),
            ("高血压", "who", "hypertension"),
            ("肥胖与超重", "who", "obesity-and-overweight"),
            ("心血管疾病", "who", "cardiovascular-diseases-(cvds)"),
            ("癌症", "who", "cancer"),
            ("精神障碍", "who", "mental-disorders"),
            ("结核病", "who", "tuberculosis"),
            ("艾滋病毒/艾滋病", "who", "hiv-aids"),
            ("疟疾", "who", "malaria"),
            ("丙型肝炎", "who", "hepatitis-c"),
            ("痴呆症", "who", "dementia"),
            ("哮喘", "who", "asthma"),
        ],
    },
    {
        "id": "07_人工智能论文",
        "license": "arXiv 非独占许可（作者保留版权）",
        "items": [
            ("GPT-4 Technical Report", "arxiv", "2303.08774"),
            ("LLaMA", "arxiv", "2302.13971"),
            ("Llama 2", "arxiv", "2307.09288"),
            ("Mistral 7B", "arxiv", "2310.06825"),
            ("QLoRA", "arxiv", "2305.14314"),
            ("Mamba", "arxiv", "2312.00752"),
            ("Segment Anything", "arxiv", "2304.02643"),
            ("FlashAttention-2", "arxiv", "2307.08691"),
            ("Gemini", "arxiv", "2312.11805"),
            ("Llama 3", "arxiv", "2407.21783"),
            ("Phi-3", "arxiv", "2404.14219"),
            ("Qwen2", "arxiv", "2407.10671"),
        ],
    },
    {
        "id": "08_历史人文",
        "license": "CC BY-SA 4.0 (维基百科)",
        "items": [
            ("唐朝", "wiki", "唐朝"),
            ("罗马帝国", "wiki", "罗马帝国"),
            ("文艺复兴", "wiki", "文艺复兴"),
            ("工业革命", "wiki", "工业革命"),
            ("第二次世界大战", "wiki", "第二次世界大战"),
            ("丝绸之路", "wiki", "丝绸之路"),
            ("蒙古帝国", "wiki", "蒙古帝国"),
            ("法国大革命", "wiki", "法国大革命"),
            ("冷战", "wiki", "冷战"),
            ("印刷术", "wiki", "印刷术"),
            ("宋朝", "wiki", "宋朝"),
            ("古埃及", "wiki", "古埃及"),
        ],
    },
    {
        "id": "09_经济金融",
        "license": "CC BY-SA 4.0 (维基百科)",
        "items": [
            ("通货膨胀", "wiki", "通货膨胀"),
            ("国内生产总值", "wiki", "国内生产总值"),
            ("货币政策", "wiki", "货币政策"),
            ("股票市场", "wiki", "股票市场"),
            ("供应链", "wiki", "供应链"),
            ("关税", "wiki", "关税"),
            ("房地产泡沫", "wiki", "房地产泡沫"),
            ("比特币", "wiki", "比特币"),
            ("中央银行", "wiki", "中央银行"),
            ("失业", "wiki", "失业"),
            ("量化宽松", "wiki", "量化宽松"),
            ("国际贸易", "wiki", "国际贸易"),
            ("经济增长", "wiki", "经济增长"),
            ("财政政策", "wiki", "财政政策"),
            ("利率", "wiki", "利率"),
            ("汇率", "wiki", "汇率"),
            ("金融危机", "wiki", "金融危机"),
            ("债券", "wiki", "债券"),
            ("垄断", "wiki", "垄断"),
        ],
    },
    {
        "id": "10_法律法规",
        "license": "public-domain / CC BY-SA (维基文库)",
        "items": [
            ("中华人民共和国民法典", "wikisource", "中华人民共和国民法典"),
            ("中华人民共和国宪法", "wikisource", "中华人民共和国宪法"),
            ("中华人民共和国刑法", "wikisource", "中华人民共和国刑法"),
            ("中华人民共和国劳动法", "wikisource", "中华人民共和国劳动法"),
            ("中华人民共和国劳动合同法", "wikisource", "中华人民共和国劳动合同法"),
            ("中华人民共和国公司法", "wikisource", "中华人民共和国公司法"),
            ("中华人民共和国消费者权益保护法", "wikisource", "中华人民共和国消费者权益保护法"),
            ("中华人民共和国网络安全法", "wikisource", "中华人民共和国网络安全法"),
            ("中华人民共和国数据安全法", "wikisource", "中华人民共和国数据安全法"),
            ("中华人民共和国个人信息保护法", "wikisource", "中华人民共和国个人信息保护法"),
            ("中华人民共和国著作权法", "wikisource", "中华人民共和国著作权法"),
            ("中华人民共和国反不正当竞争法", "wikisource", "中华人民共和国反不正当竞争法"),
        ],
    },
]


def load_gutenberg():
    """Download the NLTK Gutenberg archive once and index file contents."""
    cache = os.path.join(BASE, "_cache")
    os.makedirs(cache, exist_ok=True)
    zip_path = os.path.join(cache, "gutenberg.zip")
    if not os.path.exists(zip_path):
        raw = fetch("https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/packages/corpora/gutenberg.zip", timeout=180)
        with open(zip_path, "wb") as fh:
            fh.write(raw)
    import zipfile

    texts = {}
    with zipfile.ZipFile(zip_path) as zf:
        for name in zf.namelist():
            if name.lower().endswith(".txt"):
                texts[os.path.basename(name)] = zf.read(name)
    return texts


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    only = None
    for arg in sys.argv[1:]:
        if arg.startswith("--only="):
            only = arg.split("=", 1)[1]

    os.makedirs(BASE, exist_ok=True)
    manifest = []
    failures = []
    gutenberg = None
    started = time.time()

    for cat in CATEGORIES:
        if only and not cat["id"].startswith(only):
            continue
        cat_dir = os.path.join(BASE, cat["id"])
        os.makedirs(cat_dir, exist_ok=True)
        log("\n=== %s ===" % cat["id"])
        got = 0
        for title, kind, ref in cat["items"]:
            if got >= PER_CATEGORY:
                break
            try:
                source = ""
                if kind in ("wiki", "wikisource"):
                    time.sleep(1.2)
                if kind == "poetry":
                    url = (
                        "https://raw.githubusercontent.com/chinese-poetry/chinese-poetry/master/"
                        + urllib.parse.quote(ref)
                    )
                    source = url
                    text = poetry_to_text(fetch(url))
                elif kind == "wiki":
                    source = "https://zh.wikipedia.org/wiki/" + urllib.parse.quote(ref)
                    text = wiki_text(ref)
                elif kind == "wikisource":
                    source = "https://zh.wikisource.org/wiki/" + urllib.parse.quote(ref)
                    text = wikisource_text(ref)
                elif kind == "arxiv":
                    source = "https://arxiv.org/abs/" + ref
                    text = arxiv_text(ref)
                elif kind == "rfc":
                    source = "https://www.rfc-editor.org/rfc/rfc%d.txt" % ref
                    text = rfc_text(ref)
                elif kind == "mdn":
                    source = "https://developer.mozilla.org/" + ref
                    text = main_text(fetch("https://raw.githubusercontent.com/mdn/content/main/" + ref))
                elif kind == "who":
                    source = "https://www.who.int/news-room/fact-sheets/detail/" + ref
                    text = html_to_text(decode(fetch(source)))
                elif kind == "gutenberg":
                    if gutenberg is None:
                        gutenberg = load_gutenberg()
                    if ref not in gutenberg:
                        raise RuntimeError("not in gutenberg archive: " + ref)
                    source = "https://www.gutenberg.org/ebooks/ (NLTK mirror) " + ref
                    text = decode(gutenberg[ref])
                else:
                    raise RuntimeError("unknown kind " + kind)

                text = text.strip()
                if len(text) < 800:
                    raise RuntimeError("extracted text too short (%d chars)" % len(text))

                got += 1
                path, chars = write_doc(cat_dir, got, title, source, cat["license"], text)
                manifest.append(
                    [cat["id"], got, title, kind, source, chars, os.path.relpath(path, BASE)]
                )
                log("  [ok] %-34s %8d chars" % (title, chars))
            except Exception as exc:  # noqa: BLE001
                failures.append([cat["id"], title, kind, str(ref), str(exc)[:160]])
                log("  [fail] %-32s %s" % (title, str(exc)[:110]))

    with open(os.path.join(BASE, "manifest.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["category", "index", "title", "kind", "source", "chars", "path"])
        writer.writerows(manifest)

    with open(os.path.join(BASE, "failures.csv"), "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["category", "title", "kind", "ref", "error"])
        writer.writerows(failures)

    log("\n===== SUMMARY =====")
    log("documents : %d" % len(manifest))
    log("failures  : %d" % len(failures))
    log("elapsed   : %.1fs" % (time.time() - started))
    for cat in CATEGORIES:
        n = sum(1 for row in manifest if row[0] == cat["id"])
        log("  %-22s %d/10" % (cat["id"], n))


if __name__ == "__main__":
    main()
