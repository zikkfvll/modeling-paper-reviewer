"""Local PDF reading, evidence locations, and conservative checks. Python 3.9+."""

import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from decimal import Decimal as D
from pathlib import Path
from typing import Dict, List

CONFLICT = "确定矛盾"
ASK = "待核实"
OK = "复算相容"
LIMIT = "条件结论"
SKIP = "证据不足"
LABELS = [CONFLICT, LIMIT, ASK, SKIP, OK]


def compact(s):
    return re.sub(r"\s+", " ", s).strip()


def halfstep(s):
    """Half of one unit at the printed last place, including trailing zeroes."""
    return D(5).scaleb(D(s).as_tuple().exponent - 1)


def disjoint(a, b):
    # Conservative closed intervals. A touching endpoint alone never triggers a flag.
    return max(a[0], b[0]) > min(a[1], b[1])


def interval(s, factor=D(1)):
    v, h = D(s), halfstep(s)
    return ((v - h) * factor, (v + h) * factor)


def fmt(v, places=4):
    return f"{v:,.{places}f}"


def filehash(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def extract(path, *options):
    tool = shutil.which("pdftotext")
    if not tool:
        raise ValueError("未找到 Poppler 的 pdftotext，请先安装 Poppler。")
    # No shell invocation, network calls, or execution of PDF content.
    p = subprocess.run(
        [tool, *options, "-enc", "UTF-8", str(path.resolve()), "-"], capture_output=True, timeout=100
    )
    if p.returncode:
        raise ValueError("PDF 读取失败，可能有密码、权限限制或文件损坏。")
    return p.stdout.decode("utf-8", "replace")


@dataclass
class Paper:
    name: str
    sha: str
    pages: Dict[int, str]
    path: Path = None
    power_cache: dict = field(default_factory=dict)
    ocr: dict = field(default_factory=dict)

    @classmethod
    def read(cls, file):
        path = Path(file).expanduser().resolve()
        if not path.is_file() or path.suffix.lower() != ".pdf":
            raise ValueError("请输入本地 PDF 文件，不接受网址或目录。")
        with path.open("rb") as f:
            if b"%PDF-" not in f.read(1024):
                raise ValueError("文件头与 PDF 不符。")
        digest = filehash(path)
        raw = extract(path, "-layout").split("\f")
        if raw and not raw[-1].strip():
            raw.pop()
        if not raw:
            raise ValueError("未读到任何物理页，无法审稿。")
        if digest != filehash(path):
            raise ValueError("读入期间文件版本发生变化，请重新运行。")
        return cls(path.name, digest, dict(enumerate(raw, 1)), path)

    def local_ocr(self):
        """Supplement the locator for pages with little text; never feed OCR into arithmetic."""
        sparse = [p for p, t in self.pages.items() if len(re.sub(r"\s+", "", t)) < 24]
        if not sparse or not self.path or sys.platform != "darwin":
            return
        sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk")
        tool = Path("/usr/bin/swift")
        helper = Path(__file__).resolve().with_name("ocr.swift")
        if not (sdk.is_dir() and tool.is_file() and helper.is_file()):
            return
        cmd = [str(tool), "-sdk", str(sdk), str(helper), str(self.path), *map(str, sparse)]
        try:
            result = subprocess.run(cmd, capture_output=True, timeout=100 + len(sparse) * 12, check=True)
            raw = json.loads(result.stdout)
            self.ocr = {
                p: raw[str(p)]
                for p in sparse
                if isinstance(raw.get(str(p)), str) and len(compact(raw[str(p)])) >= 24
            }
        except (OSError, ValueError, subprocess.SubprocessError):
            self.ocr = {}

    def hits(self, pattern, flags=re.I):
        rule = re.compile(pattern, flags) if isinstance(pattern, str) else pattern
        for p, text in self.pages.items():
            for m in rule.finditer(text):
                yield p, m

    def unique(self, pattern, flags=re.I):
        hits = list(self.hits(pattern, flags))
        return hits[0] if len(hits) == 1 else (None, None)

    def powers(self, p):
        """Confirm adjacent, raised, smaller digits instead of reading 10⁸ as 108."""
        if p not in self.power_cache:
            if not self.path:
                return []
            xml = extract(self.path, "-f", str(p), "-l", str(p), "-bbox")
            words = []
            for attrs, text in re.findall(r"<word\s+([^>]*)>(.*?)</word>", xml):
                coords = dict(
                    (k, float(v)) for k, v in re.findall(r'([xy](?:Min|Max))="([-.\d]+)"', attrs)
                )
                if len(coords) == 4:
                    words.append((html.unescape(text), coords))
            self.power_cache[p] = raised_tons(words)
        return self.power_cache[p]


def raised_tons(words):
    found = []
    for i in range(1, len(words) - 2):
        (base, b), (digit, d), (unit, _) = words[i : i + 3]
        if not (
            base.lstrip("(") == "10"
            and digit.isdigit()
            and len(digit) == 1
            and unit.lower().startswith("tons")
        ):
            continue
        h, k = b["yMax"] - b["yMin"], d["yMax"] - d["yMin"]
        if (
            h > 0
            and 0.35 * h < k < 0.91 * h
            and 0.15 * h < b["yMax"] - d["yMax"] < h
            and abs(d["xMin"] - b["xMax"]) < 0.3 * h
        ):
            found.append((" ".join(w[0] for w in words[max(0, i - 8) : i]), int(digit)))
    return found


@dataclass
class Check:
    rule: str
    status: str
    pages: List[int]
    title: str
    proof: str
    next_step: str
    source: str = ""

    def record(self):
        return asdict(self)


@dataclass
class Audit:
    doc: Paper
    question: Paper = None
    checks: list = field(default_factory=list)
    facts: dict = field(default_factory=dict)
    index: list = field(default_factory=list)
    tracks: list = field(default_factory=list)
    profile: str = "通用文本核查"
    allow_ocr: bool = False

    def add(self, key, status, pages, title, proof, next_step, source=""):
        loc = sorted(set(n for n in pages if n is not None))
        if not set(loc).issubset(self.doc.pages):
            raise ValueError("证据页不在论文内")
        self.checks.append(Check(key, status, loc, title, proof, next_step, compact(source)[:200]))

    def fact(self, key, val, pages, unit, basis):
        self.facts[key] = dict(value=str(val), unit=unit, pages=sorted(set(pages)), basis=basis)

    def by(self, key):
        return [x for x in self.checks if x.rule == key]


HEAD = re.compile(
    r"^\s*(?:\d+(?:\.\d+){0,3}\s+)?(?:abstract|summary(?: sheet)?|contents|introduction|"
    r"(?:problem|task|question)\s*\d+\s*[:：]|assumptions?|sensitivity analysis|"
    r"conclusions?|references|bibliography|appendix|report on use of ai|"
    r"摘要|目录|问题[一二三四五六七八九0-9]+|模型假设|结论|参考文献|附录|灵敏度分析|敏感性分析)",
    re.I,
)
TOPICS = {
    "假设": r"\bassum(?:ption|e)|假设|假定",
    "约束": r"constraint|subject to|capacity|约束|容量|上限",
    "对照": r"baseline|compar(?:e|ison)|benchmark|ablation|基线|基准|消融|对照",
    "验证": r"\bvalidat|cross.validation|backtest|out.of.sample|验证|检验|回测",
    "敏感性": r"sensitiv|敏感性|灵敏度",
    "随机性": r"monte carlo|stochastic|随机|蒙特卡洛",
    "局限": r"weakness|limitation|不足|局限",
    "建议": r"recommend|recommendation|建议|决策",
}
FIGURE = re.compile(r"(?:^|[ \t]{2,})(?:Figure|Fig\.?|图)\s*(\d+)\s*[:：.](?!\d)", re.I | re.M)
TABLE = re.compile(r"(?:^|[ \t]{2,})(?:Table|表)\s*(\d+)\s*[:：.](?!\d)", re.I | re.M)
EQ = re.compile(r"\s{2,}\((\d{1,3})\)\s*$", re.M)
AI_START = re.compile(
    r"^\s*(?:\d+[.\s]+)?(?:report\s+on\s+(?:the\s+)?use\s+of\s+(?:generative\s+)?ai(?:\s+tools?)?|ai\s+(?:use|usage)\s+report|"
    r"人工智能(?:工具)?使用(?:报告|说明))\s*$",
    re.I | re.M,
)
REF = re.compile(r"^\s*(?:\d+\.?\s+)?(?:references|bibliography|参考文献)\s*$", re.I | re.M)


def overview(a):
    doc = replace(a.doc, pages={**a.doc.pages, **a.doc.ocr})
    if doc.ocr:
        a.fact(
            "ocr",
            len(doc.ocr),
            list(doc.ocr),
            "页",
            "短页 OCR 用于索引、版面定位与语义审读，不作数值判错依据",
        )
    refs, cites = defaultdict(set), defaultdict(set)
    in_refs = False
    for p, text in doc.pages.items():
        lines = [compact(s) for s in text.splitlines() if compact(s)]
        lines = [s for s in lines if not re.match(r"Team\s*#.*Page \d+ of \d+", s, re.I)]
        body = " ".join(lines)
        titles = [
            s[:85]
            for s in lines
            if HEAD.match(s) and not re.search(r"(?:\. ){4}|^Task \d+: w[cet] =|^Conclusion[.:] ", s)
        ]
        topics = [k for k, pattern in TOPICS.items() if re.search(pattern, body, re.I)]
        entry = dict(
            page=p,
            ocr=p in doc.ocr,
            chars=len(re.sub(r"\s+", "", body)),
            headings=titles[:4],
            figures=FIGURE.findall(text),
            tables=TABLE.findall(text),
            equations=EQ.findall(text),
            topics=topics,
        )
        a.index.append(entry)
        if entry["chars"] < 24:
            a.add(
                "text.sparse",
                SKIP,
                [p],
                "本页可读文本过少",
                f"识别到 {entry['chars']} 个非空白字符。",
                "查看原页是否为图像、空页或扫描件。",
            )
        for m in re.finditer(
            r"(?<!\w)(?:TODO|FIXME|PLACEHOLDER)(?!\w)|待填写|此处待补充|待插入图表", text
        ):
            a.add(
                "text.placeholder", ASK, [p], "可能留有写作标记", m[0], "确认是讨论对象还是待替换的文字。"
            )
        if AI_START.search(text):
            in_refs = False
            continue
        for line in text.splitlines():
            if REF.fullmatch(line):
                in_refs = True
                continue
            if in_refs:
                m = re.match(r"^\s*\[(\d{1,3})\]\s+\S", line)
                if m:
                    refs[m[1]].add(p)
            else:
                for m in re.finditer(r"(?<![\d=])\[(\d{1,3})\](?!\s*[×+−])", line):
                    cites[m[1]].add(p)
    if refs:
        for key in sorted(set(cites) - set(refs), key=int):
            a.add(
                "refs.unresolved",
                ASK,
                cites[key],
                f"方括号编号 [{key}] 未匹配到文末编号",
                "仅核对独立的数字引用和带方括号的参考条目。",
                "区分数组下标、图中编号与文献，再检查条目。",
            )
        a.fact(
            "references",
            len(refs),
            set().union(*refs.values()),
            "条",
            "文末单编号条目，未联网核验来源真实性",
        )
        a.fact(
            "citations_matched",
            len(set(cites) & set(refs)),
            sorted({p for k in cites if k in refs for p in cites[k]}),
            "种",
            "正文可定位的独立数字引用",
        )
    for k, label in [("figures", "图题"), ("tables", "表题"), ("equations", "行末编号")]:
        ps = [r["page"] for r in a.index if r[k]]
        a.fact(
            k,
            len({v for r in a.index for v in r[k]}),
            ps,
            "个",
            f"按{label}去重，可能漏掉图片内文本或误认编号",
        )
    ai = [
        p
        for p, m in doc.hits(AI_START)
        if len(compact(doc.pages[p][: m.start()])) < 170
        and not re.search(r"(?im)^\s*(?:contents|table of contents|目录)\s*$", doc.pages[p])
    ]
    if ai:
        a.fact("ai", len(ai), ai, "处", "仅识别报告标题，不能判断实际使用行为或披露充分性")
    track_numbers(a, min(ai, default=len(doc.pages) + 1))
    if not a.question:
        return
    qtext = compact(" ".join({**a.question.pages, **a.question.ocr}.values()))
    limit = re.search(r"PDF solution of no more than (\d{1,3}) total pages", qtext, re.I)
    if limit:
        max_pages = int(limit[1])
        excluded = bool(
            re.search(
                r"(?:AI Use Report|Report on Use of AI).{0,45}(?:does not count|will not be counted)",
                qtext,
                re.I,
            )
        )
        n = len(doc.pages)
        amount = n
        reason = "按 PDF 物理页统计"
        if excluded and len(ai) == 1 and ai[0] > 1 and ai[0] >= n * 0.5:
            amount = ai[0] - 1
            reason = "暂按独立 AI 使用报告标题之前的物理页计数，报告需位于末尾"
        a.fact("page_budget", amount, [1, amount], "页", f"{reason}。题面上限 {max_pages} 页")
        if max_pages >= 1 and amount > max_pages:
            a.add(
                "pages.limit",
                ASK,
                [max_pages + 1, amount],
                "论文计入页数可能超过题面上限",
                f"候选计入范围共 {amount} 页，题面上限为 {max_pages} 页。",
                "复核 AI 报告边界、扫描页与共用页后再判断。",
            )
    if not re.search(r"\bone[- ]page (?:recommendation )?letter\b|一页(?:的)?(?:建议)?信", qtext, re.I):
        return
    stop = min(ai, default=len(doc.pages) + 1)
    # One salutation may be preceded by a recipient line and the same page can
    # also carry a heading. Do not count those as separate letters.
    start_re = r"^[ \t]*(?:(?:Distinguished|Dear|Honou?rable)\s+[^\n]{1,96}[,，:：]|To the (?:Board|Director|Council)\b[^\n]{0,112}|尊敬的.{1,45}[：:])[ \t]*$"
    starts = sorted({p for p, _ in doc.hits(start_re, re.I | re.M) if p < stop})
    if not starts:
        starts = sorted(
            {
                p
                for p, _ in doc.hits(r"^[ \t]*To[ ：:]+[^\n]{3,120}$", re.I | re.M)
                if p < stop
                and re.search(r"^(?:[ \t]*)(?:Subject|From)\s*[:：]", doc.pages[p], re.I | re.M)
            }
        )
    end_re = r"^[ \t]*(?:Sincerely(?: yours)?|Yours (?:truly|sincerely|faithfully)|(?:Best|Kind|Warm) regards|Respectfully(?: submitted)?|此致)[,，]?[ \t]*$"
    ends = sorted({p for p, _ in doc.hits(end_re, re.I | re.M) if p < stop})
    if len(starts) == len(ends) == 1 and starts[0] <= ends[0]:
        begin, end = starts[0], ends[0]
        status = CONFLICT if begin != end else OK
        if begin in doc.ocr or end in doc.ocr or a.question.ocr:
            status = ASK
        a.add(
            "letter.pages",
            status,
            [begin, end],
            "信件抬头与落款跨页" if begin != end else "信件抬头与落款同页",
            f"题面要求一页信。抬头在第 {begin} 页，落款在第 {end} 页。",
            "检查独立信件的起止与导出分页，不能据此推断实际扣分。",
        )
    else:
        a.add(
            "letter.pages",
            SKIP,
            sorted(set(starts + ends)),
            "未能唯一定位一页信的边界",
            "题面要求一页信。文本中的抬头、落款不足以确定范围。",
            "请看原页。未匹配到不等于缺交。",
        )


# Deliberately accept only simple, stand-alone statements. No eval of input.
NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d{1,14})(?:\.\d{1,10})?"
UNIT = r"(?:kg|mg|g|t|tons?|tonnes?|kilograms?|克|千克|公斤|吨|万吨|年|years?|yr|天|days?|小时|hours?|h|分钟|min|seconds?|s|秒|%|％|USD|美元|元|万元|万元人民币|km|m|cm|公里|米|千米)"
PREFIX = r"(?:[A-Za-z\u4e00-\u9fff][^=≈\n]{0,48}?[：:=]\s*)?"
ARITH = re.compile(
    rf"{PREFIX}({NUMBER})\s*([+×*÷/−-])\s*({NUMBER})\s*(?:=|≈)\s*(-?{NUMBER})(?:\s*({UNIT}))?[.。]?", re.I
)
CONVERSION = re.compile(rf"{PREFIX}({NUMBER})\s*({UNIT})\s*(?:=|≈)\s*({NUMBER})\s*({UNIT})[.。]?", re.I)
PROB = re.compile(
    rf"(?:(?:failure|success|event|alert|survival|risk|launch failure)\s+)?(?:probability|(?:失效|成功|失败|告警|生存|发生)?概率)\s*[:：=]\s*(-?{NUMBER})\s*([%％]?)[.。]?",
    re.I,
)
SAME = re.compile(
    rf"(ideal|robust|baseline|eco|hybrid|理想|稳健|基准|环保|混合)(?:\s*(?:strategy|scenario|方案|情景))?\s*(cost|duration|time|工期|费用|成本|运量)\s*[:：=]\s*({NUMBER})\s*({UNIT})[.。]?",
    re.I,
)
UNITS = {}
for group, scale, words in [
    ("kg", "1", "kg kilogram kilograms 千克 公斤"),
    ("kg", "0.001", "g 克"),
    ("kg", "0.000001", "mg"),
    ("kg", "1000", "t ton tons tonne tonnes 吨"),
    ("kg", "10000000", "万吨"),
    ("s", "1", "s second seconds 秒"),
    ("s", "60", "min 分钟"),
    ("s", "3600", "h hour hours 小时"),
    ("s", "86400", "day days 天"),
    ("yr", "1", "year years yr 年"),
    ("pct", "1", "% ％"),
    ("usd", "1", "usd 美元"),
    ("cny", "1", "元"),
    ("cny", "10000", "万元 万元人民币"),
    ("m", "1", "米 m"),
    ("m", "1000", "km 千米 公里"),
    ("m", "0.01", "cm"),
]:
    for word in words.split():
        UNITS[word] = group, D(scale)


def simple_calculation(x, op, y):
    if op in ("×", "*"):
        return x * y
    if op in ("÷", "/"):
        return x / y
    if op in ("-", "−"):
        return x - y
    return x + y


def elementary(a):
    same = defaultdict(list)
    for p, raw in a.doc.pages.items():
        for rawline in raw.splitlines():
            if not rawline.strip() or len(rawline.strip()) > 210:
                continue
            line = compact(rawline)
            m = ARITH.fullmatch(line)
            if m:
                x, op, y, z, u = m.groups()
                x, y, z = [t.replace(",", "") for t in (x, y, z)]
                if op in ("÷", "/") and D(y) == 0:
                    a.add("arith.zero", ASK, [p], "分母显示为零", line, "回查原分母与显示精度。")
                    continue
                nums = [simple_calculation(x1, op, y1) for x1 in interval(x) for y1 in interval(y)]
                val = simple_calculation(D(x), op, D(y))
                if u in ("%", "％") and op in ("÷", "/"):
                    nums, val = [v * 100 for v in nums], val * 100
                if disjoint((min(nums), max(nums)), interval(z)):
                    a.add(
                        "arith.mismatch",
                        ASK,
                        [p],
                        "单行算式超出显示舍入范围",
                        f"按显示值复算为 {val:.9g} {u or ''}，原式为 {z}。",
                        "核实上标、单位和版面，确认后更正。",
                        line,
                    )
                else:
                    a.add(
                        "arith.match",
                        OK,
                        [p],
                        "单行算式未排除舍入",
                        f"中心值为 {val:.9g}，原式为 {z}。",
                        "区间重叠只表示相容。",
                        line,
                    )
                continue
            m = CONVERSION.fullmatch(line)
            if m:
                x, u, y, v = m.groups()
                f1, s1 = UNITS[u.lower()]
                f2, s2 = UNITS[v.lower()]
                if f1 != f2:
                    continue
                x, y = x.replace(",", ""), y.replace(",", "")
                err = disjoint(interval(x, s1), interval(y, s2))
                a.add(
                    "units.convert",
                    ASK if err else OK,
                    [p],
                    "单位换算有疑点" if err else "单位换算相容",
                    f"{x} {u} 按相同量纲换算为 {D(x) * s1 / s2:.9g} {v}，原文为 {y} {v}。",
                    "先核查质量、货币或时间的定义。",
                    line,
                )
                continue
            m = PROB.fullmatch(line)
            if m:
                x = m[1].replace(",", "")
                high = D(100) if m[2] else D(1)
                err = disjoint(interval(x), (D(0), high))
                a.add(
                    "prob.bound",
                    ASK if err else OK,
                    [p],
                    "概率超出范围" if err else "概率在允许范围内",
                    f"显示值为 {x}{m[2]}，对应范围为 0 到 {high}。",
                    "检查百分号和概率定义。",
                    line,
                )
                continue
            m = SAME.fullmatch(line)
            if m:
                scene, name, x, u = m.groups()
                kind, scale = UNITS[u.lower()]
                same[(scene.lower(), name.lower(), kind)].append(
                    (p, line, interval(x.replace(",", ""), scale))
                )
    for entries in same.values():
        first = min(entries, key=lambda e: e[2][1])
        last = max(entries, key=lambda e: e[2][0])
        if first[2][1] < last[2][0] and first[0] != last[0]:
            a.add(
                "claim.repeated",
                ASK,
                [first[0], last[0]],
                "同名情景的数值不相容",
                f"第 {first[0]} 页写 {first[1]}，第 {last[0]} 页写 {last[1]}。",
                "确认样本、年份、分母和统计量一致，再决定是否应改。",
            )


# A retrieval aid, not a contradiction rule. Never equate two measures just
# because their printed values look the same.
CLAIM = re.compile(
    rf"(?<![.\d\w−-])({NUMBER})\s*"
    r"(trillion\s+(?:usd|dollars?)|billion\s+(?:usd|dollars?)|million\s+(?:metric\s+)?tons?|"
    r"metric\s+tons?|years?|yrs?|days?|hours?|kilometers?|km|tons?|kg|mt|usd|"
    r"万亿美元|亿美元|万美元|亿元|万元|万吨|吨|千克|小时|个月|年|天|[%％])"
    r"(?![a-zA-Z0-9/])",
    re.I,
)


def track_numbers(a, stop):
    appearances = defaultdict(dict)
    aliases = {
        "％": "%",
        "years": "year",
        "yr": "year",
        "yrs": "year",
        "days": "day",
        "hours": "hour",
        "tons": "ton",
    }
    for p, raw in a.doc.pages.items():
        if p >= stop or (REF.search(raw) and not raw[: REF.search(raw).start()].strip()):
            continue
        text = compact(REF.split(raw, 1)[0])
        suspect = r"(?<![.\d])10(\d)\s+tons?\b"
        if re.search(suspect, text, re.I):
            # If plain extraction merged a raised exponent, do not list this
            # value as a literal count of tonnes. Keep it available in the PDF.
            raised = {str(i) for _, i in a.doc.powers(p)}
            text = re.sub(
                suspect, lambda z: "10^" + z[1] + " tons" if z[1] in raised else z[0], text, flags=re.I
            )
        for m in CLAIM.finditer(text):
            if m.start() > 0 and text[m.start() - 1] == "^":
                continue
            unit = aliases.get(m[2].lower(), m[2].lower())
            val = D(m[1].replace(",", ""))
            if unit in ("year", "年") and D(1900) <= val <= D(2200):
                continue
            start = max(0, m.start() - 33)
            end = min(len(text), m.end() + 31)
            if start:
                start = max(0, text.rfind(" ", max(0, start - 10), start) + 1 or start)
            if re.search(r"(?<![.\d])10\d(?![.\d])", text[start : m.start()]):
                start = m.start()
            if re.search(r"(?<![.\d])10\d(?![.\d])", text[m.end() : end]):
                end = m.end()
            fragment = ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")
            appearances[(val, unit)].setdefault(p, (m[0], fragment))
    out = []
    for (num, unit), places in appearances.items():
        if len(places) < 2:
            continue
        ps = sorted(places)
        if num in (D(0), D(1), D(100)) and unit == "%":
            continue
        out.append(
            {
                "literal": places[ps[0]][0],
                "pages": ps,
                "first": places[ps[0]][1],
                "last": places[ps[-1]][1],
            }
        )
    a.tracks = sorted(
        out, key=lambda r: (r["pages"][0] != 1, -len(r["pages"]), r["pages"][0], r["literal"])
    )


# Validate a directly stated relative change only when direction and both
# endpoints are explicit, with no percentage endpoints or ambiguous units.
CHANGE_EN = re.compile(
    rf"\b(increased?|rose|grew|increases|decreased?|fell|dropped|declined|decreases|reduced)\s+"
    rf"from\s+({NUMBER})\s*({UNIT})?\s+to\s+({NUMBER})\s*({UNIT})?"
    r"(?:,\s*|\s+)(?:an?\s+)?(?:relative\s+)?(?:change|increase|decrease|gain|drop|decline|reduction)?\s*"
    rf"(?:of|by|\()\s*({NUMBER})\s*[%％]",
    re.I,
)
CHANGE_ZH = re.compile(
    rf"(?:从|由)\s*({NUMBER})\s*({UNIT})?\s*(上升|增加|增长|下降|降低|减少|降|升)(?:至|到)\s*"
    rf"({NUMBER})\s*({UNIT})?\s*[,，]\s*(?:相对)?(?:变化率|增幅|降幅|增长率|下降幅度|增加|下降|增长|减少|降低)"
    rf"(?:为|是|达|约|了)?\s*({NUMBER})\s*[%％]"
)
RATIO = re.compile(
    rf"\b({NUMBER})\s+(?:out of|of)\s+({NUMBER})(?:\s+[a-zA-Z-]+){{0,3}}\s*\(\s*({NUMBER})%\s*\)", re.I
)


def narrative(a):
    for p, raw in a.doc.pages.items():
        text = compact(raw)
        for rx in (CHANGE_EN, CHANGE_ZH):
            for m in rx.finditer(text):
                if rx is CHANGE_ZH:
                    x, u, verb, y, v, pct = m.groups()
                else:
                    verb, x, u, y, v, pct = m.groups()
                if (u or "").lower() != (v or "").lower() or u in ("%", "％"):
                    continue
                x, y, pct = (t.replace(",", "") for t in (x, y, pct))
                sign = (
                    1
                    if verb.lower()
                    in (
                        "increase",
                        "increased",
                        "increases",
                        "rose",
                        "grew",
                        "增加",
                        "上升",
                        "增长",
                        "升",
                    )
                    else -1
                )
                if D(x) <= 0 or (D(y) - D(x)) * sign <= 0:
                    continue
                mid = (D(y) / D(x) - 1) * 100 * sign
                lo, hi = interval(x)
                low, high = interval(y)
                bounds = sorted([(low / hi - 1) * 100 * sign, (high / lo - 1) * 100 * sign])
                err = disjoint(bounds, interval(pct))
                a.add(
                    "change.percent",
                    ASK if err else OK,
                    [p],
                    "相对变化率有疑点" if err else "相对变化与舍入相容",
                    f"由 {x} 到 {y}，用起点作分母，幅度约 {mid:.5f}%，文中为 {pct}%。",
                    "请核对是否使用了同一分母，区分相对变化与百分点。",
                    m[0],
                )
        for m in RATIO.finditer(text):
            x, y, pct = [s.replace(",", "") for s in m.groups()]
            if "." in x or "." in y or not (D(0) <= D(x) <= D(y) and D(y) > 0):
                continue
            value = D(x) * 100 / D(y)
            err = disjoint((value, value), interval(pct))
            a.add(
                "ratio.percent",
                ASK if err else OK,
                [p],
                "计数占比有疑点" if err else "计数占比相容",
                f"{x} ÷ {y} × 100% = {value:.6g}%，显示 {pct}%。",
                "核查分母是否为实际有效样本量。",
                m[0],
            )


UNIT_SUM = re.compile(
    rf"{PREFIX}({NUMBER})\s*({UNIT})\s*([+−-])\s*({NUMBER})\s*({UNIT})"
    rf"\s*(?:=|≈)\s*({NUMBER})\s*({UNIT})[.。]?",
    re.I,
)
SHARE_CN = re.compile(
    rf"(?:全部|总共|共有|在|共)\s*({NUMBER})\s*(?:个|位|条|名|次|笔|台|份)?(?:样本|记录|对象|人|设备|任务|订单|观测|受访者)?(?:中|里)?"
    rf"\s*[,，]\s*(?:其中)?[\u4e00-\u9fff]{{0,10}}\s*({NUMBER})\s*(?:个|位|条|名|次|笔|台|份|人)?\s*"
    rf"[,，]?\s*(?:占比(?:为|是)?|占(?:总数的?|全部的?)?)\s*({NUMBER})\s*[%％]"
)
DOLLAR_SUM = re.compile(
    rf"\$\s*({NUMBER})(?!\d|\.\d)(?: (?!million|billion|trillion|thousand|per\b)[a-z-]+){{0,4}}?"
    rf"\s+plus\s+(?:a\s+|an\s+)?\$\s*({NUMBER})(?!\d|\.\d)"
    r"(?: (?!million|billion|trillion|thousand|per\b)[a-z-]+){0,4}?(?:,\s*|\s+)"
    rf"(?:(?:gives?|equals?|yields?|makes?|for|is)\s+)?(?:a\s+)?total(?:ing|ling|s|\s+of)?\s+\$\s*({NUMBER})"
    r"(?![\d,]|\.\d|\s*(?:million|billion|trillion|thousand|per\b|/))",
    re.I,
)


def mixed_totals(a):
    for p, raw in a.doc.pages.items():
        for line in raw.splitlines():
            if len(line) > 220:
                continue
            m = UNIT_SUM.fullmatch(compact(line))
            if not m:
                continue
            x, u, op, y, v, z, w = m.groups()
            x, y, z = [s.replace(",", "") for s in (x, y, z)]
            (cx, sx), (cy, sy), (cz, sz) = [UNITS[t.lower()] for t in (u, v, w)]
            if cx != cy or cx != cz or cx == "pct":
                continue
            val = simple_calculation(D(x) * sx, op, D(y) * sy) / sz
            limits = [simple_calculation(i, op, j) for i in interval(x, sx) for j in interval(y, sy)]
            bad = disjoint((min(limits), max(limits)), interval(z, sz))
            a.add(
                "units.sum",
                ASK if bad else OK,
                [p],
                "换算后总数有疑点" if bad else "混合单位加减相容",
                f"按 {w} 计算，得到 {val:.9g}，原式写 {z}。",
                "先统一量纲，并核对每项的计量范围。",
                m[0],
            )
        text = compact(raw)
        for m in SHARE_CN.finditer(text):
            total, part, pct = [s.replace(",", "") for s in m.groups()]
            if "." in total or "." in part or D(total) <= 0 or D(part) < 0:
                continue
            v = D(part) * 100 / D(total)
            bad = disjoint((v, v), interval(pct))
            a.add(
                "ratio.cn",
                ASK if bad else OK,
                [p],
                "样本占比有疑点" if bad else "样本占比相容",
                f"{part} ÷ {total} × 100% = {v:.6g}%，文内为 {pct}%。",
                "分子与分母应对应同一批样本。",
                m[0],
            )
        for m in DOLLAR_SUM.finditer(text):
            x, y, z = [t.replace(",", "") for t in m.groups()]
            lo, hi = interval(x)
            left, right = interval(y)
            bad = disjoint((lo + left, hi + right), interval(z))
            a.add(
                "currency.sum",
                ASK if bad else OK,
                [p],
                "金额加总有疑点" if bad else "金额加总相容",
                f"{x} + {y} = {D(x) + D(y)}，文中总额为 {z}。",
                "确认两笔费用是否同币种、同一数量级且没有减免。",
                m[0],
            )
        # Only check rows immediately following an explicit column-total heading.
        # Gaps in PDF layout identify columns. Exclude percent rows and ranks.
        active = 0
        skip_label = False
        for line in raw.splitlines():
            if not line.strip():
                continue
            cells = re.split(r"[ \t]{2,}", line.strip())
            if len(cells) >= 3 and re.fullmatch(r"(?:total|sum|合计|总计|总和)", cells[-1], re.I):
                active = len(cells)
                skip_label = bool(
                    re.fullmatch(
                        r"(?:year|month|day|id|no\.?|item|stage|scenario|group|period|time|index|年份?|月份?|日期|季度|批次|行号|序号|编号|类别|项目|方案|时间|地区|城市)",
                        cells[0],
                        re.I,
                    )
                )
                continue
            if not active:
                continue
            if len(cells) != active:
                active = 0
                continue
            if (
                re.fullmatch(NUMBER, cells[0])
                and not skip_label
                and D(cells[0].replace(",", "")) in range(1900, 2201)
            ):
                # The leading year may be a row label. Decline to guess when unlabeled.
                continue
            nums = cells if not skip_label and re.fullmatch(NUMBER, cells[0]) else cells[1:]
            if len(nums) < 3 or len(nums) > 10 or not all(re.fullmatch(NUMBER, t) for t in nums):
                active = 0
                continue
            vals = [t.replace(",", "") for t in nums]
            lhs = vals[:-1]
            result = vals[-1]
            val = sum(map(D, lhs))
            tol = sum(map(halfstep, lhs))
            bad = disjoint((val - tol, val + tol), interval(result))
            a.add(
                "table.sum",
                ASK if bad else OK,
                [p],
                "表格合计有疑点" if bad else "表格行合计相容",
                f"按可加总的分项计算，{' + '.join(lhs)} = {val}，表内合计为 {result}。",
                "请核对列对齐、行名、单位及各项是否互斥，不能把比率直接相加。",
                line,
            )
