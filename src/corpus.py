"""Page-local excerpts and task retrieval. Quotes always come from the PDF reader."""

import math
import re
from collections import Counter
from dataclasses import dataclass

from evidence import compact

NUMBERED = re.compile(
    r"^(?:[（(]?\d{1,2}[.)）、．](?!\d)|(?:问题|任务|第)\s*[一二三四五六七八九十\d]+[问题、.：:\s]*"
    r"|(?:task|question|problem)\s+\d{1,2}\b|[•●▪◆])",
    re.I,
)
END = re.compile(
    r"^(?:your pdf solution|deliverables\s*$|note:|new mcm|glossary|references\b|copyright|"
    r"提交要求|参考文献|名词解释|附件[：:]|注意事项|附录[：:])",
    re.I,
)


@dataclass(frozen=True)
class Excerpt:
    id: str
    page: int
    text: str
    ocr: bool = False

    def export(self):
        return {
            "id": self.id,
            "page": self.page,
            "text": self.text,
            "ocr": self.ocr,
            "doc": "problem" if self.id.startswith("Q") else "paper",
        }

    def line(self):
        return f"[{self.id}] {self.text}"


def parts(text, limit=265):
    """Preserve literal text apart from whitespace. Keep tables and task starts separate."""
    buffer = ""
    for line in text.splitlines() + [""]:
        s = compact(line)
        separated = (
            not s
            or NUMBERED.match(s)
            or END.match(s)
            or re.search(r"\S[ \t]{3,}\S", line)
            or re.match(r"^(?:Figure|Fig\.|Table|图|表)\s*\d+", s, re.I)
        )
        if buffer and (
            separated
            or len(buffer) + len(s) >= limit
            or re.search(r"(?:[。！？!?]|[.](?<!\bFig.))$", buffer)
        ):
            yield buffer
            buffer = ""
        while len(s) > limit:
            cut = max([s.rfind(c, 0, limit) for c in (" ", "。", "，", ".", "；")])
            cut = cut + 1 if cut > limit // 2 else limit
            yield s[:cut].strip()
            s = s[cut:].lstrip()
        if s:
            buffer = compact(buffer + " " + s)
        if buffer and separated and re.search(r"\S[ \t]{3,}\S", line):
            yield buffer
            buffer = ""
    if buffer:
        yield buffer


def excerpts(doc, prefix="P"):
    if doc is None:
        return []
    return [
        Excerpt(f"{prefix}{p}.{i}", p, text, p in doc.ocr)
        for p, raw in doc.pages.items()
        for i, text in enumerate(parts(doc.ocr.get(p, raw)), 1)
    ]


def weight(s):
    return len(s) + 2 * len(re.findall(r"[^\x00-\x7F]", s))


def chunks(rows, size=13500):
    """Group contiguous text; no truncation at a model context boundary."""
    chunk, used = [], 0
    for r in rows:
        cost = weight(r.line()) + 1
        if chunk and (used + cost > size or (chunk[-1].page != r.page and used > 0.78 * size)):
            yield chunk
            chunk, used = [], 0
        chunk.append(r)
        used += cost
    if chunk:
        yield chunk


def task_groups(doc):
    """Recover numbered or bullet tasks independently of model inclinations."""
    if not doc:
        return []
    candidates = []
    current = []
    closed = False
    for p, raw in doc.pages.items():
        for line in doc.ocr.get(p, raw).splitlines():
            s = compact(line)
            if not s or s.startswith(("|", "©")) or re.search(r"©.*COMAP", s):
                continue
            if END.match(s) and candidates:
                closed = True
                break
            if NUMBERED.match(s):
                current = []
                candidates.append(current)
            if candidates:
                current.append((p, s))
        if closed:
            break
    out = []
    for group in candidates:
        # A requirement may continue onto the next physical page.
        pages = {}
        for p, s in group:
            pages.setdefault(p, []).append(s)
        if len(compact(" ".join(s for _, s in group))) < 5:
            continue
        out.append(
            [
                Excerpt(f"Q{p}.T{len(out) + 1}", p, compact(" ".join(lines))[:1050], p in doc.ocr)
                for p, lines in pages.items()
            ]
        )
    return out


STOP = set(
    "the a an on your or in of for model with you and to will is at be that are by this as "
    "our these from can we two it use how would under has should more may each their must "
    "analysis also per which using if all one what its about into first different".split()
)
SYNONYMS = [
    "recommend letter memo council 建议 备忘录 信件 建议书 致信",
    "validate validation test reliability robust uncertainty calibration 验证 检验 可靠 稳健 测试",
    "sensitivity perturbation 敏感 灵敏 扰动",
    "environment emissions environmental pollution carbon 环境 排放 碳排 污染",
    "water needs supply drinking 用水 需求 供水",
    "duration time timeline cost schedule 工期 费用 成本 时间",
    "failure fail swaying weather disruption lost nonideal 风险 故障 失效",
    "adapted adaptation transfer generalization 迁移 推广 泛化",
]


def tokens(text):
    en = {
        s.rstrip("s") if s.endswith("s") and len(s) > 4 else s
        for s in re.findall(r"[a-z]{2,}|\d{2,}", text.lower())
        if s not in STOP
    }
    cn = {s[i : i + 2] for s in re.findall(r"[\u3400-\u9fff]{2,}", text) for i in range(len(s) - 1)}
    result = en | cn
    for i, group in enumerate(SYNONYMS):
        if result.intersection(group.split()):
            result.add(f"topic{i}")
    return result


class Search:
    def __init__(self, rows):
        self.rows = rows
        self.terms = [tokens(r.text) for r in rows]
        counts = Counter(t for ts in self.terms for t in ts)
        self.idf = {t: 1 + math.log((1 + len(rows)) / (1 + n)) for t, n in counts.items()}

    def find(self, query, k=8):
        q = tokens(query)
        ranked = []
        for i, (row, words) in enumerate(zip(self.rows, self.terms)):
            if len(row.text) < 16 or not q & words:
                continue
            score = sum(self.idf[t] for t in sorted(q & words)) / (8 + len(words)) ** 0.42
            if re.search(r"\.{3,}|(?:\. ){4,}|©|/ / |contents|references", row.text, re.I):
                score *= 0.12
            ranked.append((-score, i))
        result, counts = [], Counter()
        for _, i in sorted(ranked):
            row = self.rows[i]
            if counts[row.page] < 3:
                counts[row.page] += 1
                result.append(row)
            if len(result) == k:
                break
        return result
