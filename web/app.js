"use strict";
// No libraries, telemetry, third-party fonts, persistent storage or remote endpoints.
const $ = id => document.getElementById(id);
const mobile = matchMedia("(max-width:890px)");
const picked = {paper: null, problem: null};
const limits = {paper: 32, problem: 12};
const headings = {paper: "论文", problem: "赛题"};
let statusInfo, job, report, polling, toastTimer, activeTab, currentDoc = "paper";
let currentPage = 1, zoom = 0, generation = 0, busy = false, previewing = false;
let filter = "全部", lastFocus, sourceTicket = 0, returnFocus;
const labels = ["确定矛盾", "条件结论", "待核实", "证据不足", "复算相容"];

function el(tag, cls, content) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (content !== undefined) node.textContent = String(content);
  return node;
}
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#i-" + name);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}
function button(title, cls, onClick, symbol) {
  const b = el("button", cls);
  b.type = "button";
  if (symbol) b.append(icon(symbol));
  b.append(title);
  b.onclick = onClick;
  return b;
}
function para(content, cls) { return el("p", cls || "", content); }
function textLine(label, content, cls) {
  const p = para("", cls);
  p.append(el("b", "", label), content);
  return p;
}
function toast(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("toast").hidden = true, 3900);
}
function alertStart(message) {
  $("startError").textContent = message;
  $("startError").hidden = !message;
}
function view(id) {
  for (const page of ["start","waiting","report"]) $(page).hidden = page !== id;
  document.body.classList.toggle("reviewing", id === "report");
  window.scrollTo(0, 0);
  if (id === "waiting") $("waitTitle").focus();
  if (id === "report") $("resultName").focus({preventScroll:true});
}
function dialog(title, ...items) {
  $("dialogTitle").textContent = title;
  $("dialogBody").replaceChildren(...items);
  if (!$("dialog").open) $("dialog").showModal();
}
$("closeDialog").onclick = () => $("dialog").close();
$("dialog").addEventListener("click", e => {
  const b = $("dialog").getBoundingClientRect();
  if (e.target === $("dialog") && (e.clientX < b.left || e.clientX > b.right ||
      e.clientY < b.top || e.clientY > b.bottom)) $("dialog").close();
});

function help() {
  const state = statusInfo || {};
  const reason = state.ready ? "视觉模型已就绪。模型和规则均在本机运行。" : (state.reason || "尚未连接本机服务。");
  dialog("审稿说明",
    el("h3", "", "本机环境"), para(reason),
    para("深审使用 " + (state.model || "Qwen3.5 4B") + "。首次安装需要联网下载模型，审稿时无需网络。"),
    el("h3", "", "两种审稿方式"),
    para("快速核查会检索算式、单位、比例、同名情景、引用编号和部分题面规范。未匹配的项目不会自动算作通过。"),
    para("自动深审还会分段精读、对照赛题、复核候选图表页并生成四维评议。视觉模型每个候选页最多选一处。引文来自原稿，模型解释、图像读数与 OCR 仍需人工核对。"),
    el("h3", "", "文件与隐私"),
    para("论文最多 60 页、32 MB，赛题最多 20 页、12 MB。文件只送往这台电脑的本机服务。临时稿会在清除任务、正常关闭服务或任务完成后闲置 30 分钟时删除。"),
    para("刷新页面会失去当前报告入口。请及时导出，导出的内容可能含原文片段。"));
}
$("engine").onclick = $("help").onclick = help;

async function api(path, options = {}) {
  const response = await fetch(path, {cache:"no-store", ...options});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "本机服务暂时不可用。");
  return data;
}
function errorMessage(e) {
  return e instanceof TypeError ? "无法连接本机服务。请确认启动窗口仍在运行。" : e.message;
}
function mode() { return $("files").elements.mode.value; }
function setReady() {
  const locked = busy || !statusInfo || !!statusInfo.missing.length;
  $("submit").disabled = locked || !picked.paper || (mode() === "deep" && !statusInfo.ready);
  $("sample").disabled = locked || !statusInfo.sample;
  $("loadExample").disabled = locked;
  $("modeInfo").textContent = mode() === "deep"
    ? "核验数值与单位，精读正文和图表，生成模拟评议和答辩追问。"
    : "核对算式、单位、数值与引用等可识别项目。此模式不运行模型。";
  if (statusInfo && !statusInfo.ready) $("modeInfo").textContent += " 本机尚未启用深审，点顶部状态查看。";
}
async function init() {
  try {
    statusInfo = await api("/api/status");
    const missing = statusInfo.missing.length;
    if (missing) alertStart("本机缺少 " + statusInfo.missing.join("、") + "，请安装 Poppler 后重启。");
    $("engineText").textContent = missing ? "缺少 PDF 工具" : statusInfo.ready ? "本机模型已就绪" : "仅规则核查";
    $("engine").classList.toggle("off", !statusInfo.ready || !!missing);
    if (!statusInfo.ready) {
      document.querySelector("input[value=deep]").disabled = true;
      document.querySelector("input[value=rules]").checked = true;
    }
  } catch (e) {
    $("engineText").textContent = "本机服务未连接";
    $("engine").classList.add("off");
    alertStart(errorMessage(e));
  }
  setReady();
}
$("files").elements.mode.forEach(r => r.addEventListener("change", setReady));

function showFile(which) {
  const file = picked[which], slot = $(which + "Chosen");
  $(which + "Label").hidden = !!file;
  slot.hidden = !file;
  if (file) {
    const info = el("div");
    info.append(el("b", "", file.name), el("small", "", Math.max(1, Math.round(file.size/1024)).toLocaleString("zh-CN")+" KB"));
    info.title = file.name;
    const buttons = el("div","chosen-buttons");
    const remove = button("", "icon", () => { choose(which, null); $(which).focus(); }, "close");
    remove.setAttribute("aria-label", "移除" + headings[which]);
    buttons.append(button("更换", "text-button", () => $(which).click()), remove);
    slot.replaceChildren(icon("paper"), info, buttons);
  } else slot.replaceChildren();
  setReady();
}
function choose(which, file) {
  alertStart("");
  $(which).value = "";
  if (file) {
    if (!/\.pdf$/i.test(file.name) || file.size < 5)
      return alertStart("请为" + headings[which] + "选择有效的 PDF 文件。");
    if (file.size > limits[which]*1024*1024)
      return alertStart(headings[which] + "不能超过 " + limits[which] + " MB。");
  }
  picked[which] = file;
  showFile(which);
}
for (const which of Object.keys(picked)) {
  const drop = $(which+"Drop");
  $(which).onchange = e => { if (e.target.files.length) choose(which, e.target.files[0]); };
  drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("drag"); });
  drop.addEventListener("dragleave", e => { if (!drop.contains(e.relatedTarget)) drop.classList.remove("drag"); });
  drop.addEventListener("drop", e => {
    e.preventDefault(); drop.classList.remove("drag");
    if (e.dataTransfer.files.length !== 1) return alertStart("请在每个位置放入一份 PDF。");
    choose(which, e.dataTransfer.files[0]);
  });
}
for (const type of ["dragover", "drop"]) document.addEventListener(type, e => e.preventDefault());

async function loadExample() {
  try {
    busy = true; setReady();
    const files = await Promise.all(["paper", "problem"].map(async which => {
      const res = await fetch("/example/" + which + ".pdf");
      if (!res.ok) throw new Error("样稿未找到。");
      return new File([await res.blob()], "渡船补给方案-" + headings[which] + ".pdf", {type: "application/pdf"});
    }));
    if (job) return;
    choose("paper", files[0]);
    choose("problem", files[1]);
    toast("已载入虚构论文与赛题，可重新运行审稿。");
    $("files").scrollIntoView({block: "center"});
  } catch (e) { alertStart(errorMessage(e)); }
  finally { busy = false; setReady(); }
}
$("loadExample").onclick = () => {
  if (!picked.paper && !picked.problem) return loadExample();
  const actions = el("div", "actions");
  actions.append(button("保留自选稿", "quiet", () => $("dialog").close()),
    button("载入样稿", "primary", () => { $("dialog").close(); loadExample(); }));
  dialog("替换当前选择？", para("这只会更换网页中的选中文件，磁盘原件保持不变。"), actions);
};
function endpoint(suffix="") { return "/api/jobs/" + job + suffix; }
function progress(percent, step) {
  $("progress").value = $("liveProgress").value = percent;
  $("pct").textContent = percent + "%";
  $("waitStep").textContent = step;
  $("runningStep").textContent = "深审中 · " + step;
}
async function begin(kind) {
  if (busy || !statusInfo || (kind !== "sample" && !picked.paper)) return;
  const stamp = ++generation;
  busy = true;
  setReady(); alertStart("");
  previewing = false;
  $("early").hidden = true;
  $("waitName").textContent = kind === "sample" ? "渡船补给方案 · 虚构样稿" : picked.paper.name;
  $("waitInfo").textContent = kind === "deep" ? "精读需要几分钟。数值核查完成后可先看结果。" :
    kind === "sample" ? "正在载入已生成的本机模型示例。" : "只在本机运行规则核查。";
  progress(0, "准备文件");
  view("waiting");
  const headers = {"X-Review-Token":statusInfo.token,"X-Review-Mode":kind};
  let body = new Blob([]);
  if (kind !== "sample") {
    headers["Content-Type"] = "application/octet-stream";
    headers["X-Paper-Bytes"] = String(picked.paper.size);
    headers["X-Paper-Name"] = encodeURIComponent(picked.paper.name);
    if (picked.problem) headers["X-Problem-Name"] = encodeURIComponent(picked.problem.name);
    body = new Blob([picked.paper, ...(picked.problem ? [picked.problem] : [])]);
  }
  try {
    const response = await api("/api/jobs", {method:"POST", headers, body});
    if (stamp !== generation) { await discard(response.id); return; }
    job = response.id;
    await poll(stamp);
  } catch (e) { if (stamp === generation) fail(errorMessage(e)); }
}
$("files").onsubmit = e => { e.preventDefault(); if (!$("submit").disabled) begin(mode()); };
$("sample").onclick = () => begin("sample");

async function poll(stamp) {
  if (stamp !== generation || !job) return;
  try {
    const state = await api(endpoint());
    if (stamp !== generation) return;
    progress(state.percent, state.text);
    $("early").hidden = !state.early;
    if (state.state === "error") return fail(state.text);
    if (state.state === "done") {
      const result = await api(endpoint("/result"));
      if (stamp !== generation) return;
      const wasReading = previewing;
      busy = false; previewing = false;
      showReport(result, wasReading);
      if (wasReading) toast(result.state_label + "，已更新章节。");
      return;
    }
    polling = setTimeout(() => poll(stamp), 900);
  } catch (e) { if (stamp === generation) fail(errorMessage(e)); }
}
$("early").onclick = async () => {
  const stamp = generation;
  try {
    const early = await api(endpoint("/result"));
    if (stamp !== generation || !busy) return;
    previewing = true;
    showReport(early);
  } catch (e) { toast(errorMessage(e)); }
};
function discard(id) {
  return api("/api/jobs/" + id, {method:"DELETE", headers:{"X-Review-Token":statusInfo.token}});
}
function clearView() {
  ++generation;
  clearTimeout(polling);
  job = report = null;
  previewing = busy = false;
  $("reader").classList.remove("open");
  $("contents").replaceChildren();
  $("print").replaceChildren();
  $("tabs").replaceChildren();
  $("original").removeAttribute("src");
  $("original").hidden = true;
  $("sourceQuote").textContent = $("resultName").textContent = $("waitName").textContent = "";
  ++sourceTicket;
  view("start");
  setReady();
}
async function fail(message) {
  const old = job;
  clearView();
  alertStart(message);
  if (old) {
    try { await discard(old); }
    catch { toast("暂时无法确认清理。请关闭本机服务以清除临时稿。"); }
  }
}
async function reset(clearFiles=true) {
  const old = job;
  ++generation;
  clearTimeout(polling);
  if (old) {
    try { await discard(old); }
    catch (e) { toast("清理未确认，请重试或关闭服务。"); return; }
  }
  clearView();
  if (clearFiles) { choose("paper", null); choose("problem", null); }
  $("paper").focus();
  toast("已清除本次审稿。");
}
function askReset() {
  const running = busy;
  if (report?.sample && !running) return reset(false);
  const actions = el("div","actions");
  actions.append(button("返回", "quiet", () => $("dialog").close()),
    button(running ? "取消并清除" : "清除并新建", "danger", () => {
      $("dialog").close(); reset(!running);
    }));
  dialog(running ? "取消本次审稿？" : "清除本次报告？",
    para(running ? "当前进程将停止，临时稿和中间结果将删除，选中的原件仍可重新提交。"
      : "将删除服务中的临时稿和报告。尚未保存的修改建议请先导出，原件与已下载的文件不受影响。"), actions);
}
$("cancel").onclick = $("cancelLive").onclick = $("reset").onclick = askReset;

// Source reader. A page can only come from the active job and one of two documents.
function adjustZoom(delta) {
  zoom = delta === 0 ? 0 : Math.max(-1, Math.min(4, zoom + delta));
  $("original").className = zoom < 0 ? "compact" : zoom ? "z" + zoom : "";
  $("smaller").disabled = zoom === -1;
  $("bigger").disabled = zoom === 4;
  $("fit").textContent = ["80%", "适宽", "125%", "155%", "200%", "250%"][zoom+1];
}
function showPage(n, doc="paper", quote="", reveal=true) {
  if (!report) return;
  const source = doc === "problem" ? report.problem : report.source;
  if (!source) return;
  const max = source.physical_pages;
  currentDoc = doc;
  currentPage = Math.min(max, Math.max(1, Math.trunc(Number(n)) || 1));
  $("doc").value = doc;
  $("page").max = max; $("page").value = currentPage;
  $("pageTotal").textContent = "/ " + max;
  $("prev").disabled = currentPage <= 1;
  $("next").disabled = currentPage >= max;
  $("sourceQuote").hidden = !quote;
  $("sourceQuote").textContent = quote;
  $("sourceQuote").scrollTop = 0;
  for (const chip of document.querySelectorAll("#contents .chip"))
    chip.classList.toggle("active", chip.dataset.at === currentDoc + currentPage);
  const pic = $("original");
  const ticket = ++sourceTicket;
  $("viewport").scrollTo(0,0);
  pic.hidden = true;
  $("imageState").textContent = "正在读取原页…";
  $("imageState").hidden = false;
  pic.alt = headings[doc] + "原件第 " + currentPage + " 页";
  pic.onload = () => {
    if (sourceTicket !== ticket) return;
    pic.hidden = false; $("imageState").hidden = true;
  };
  pic.onerror = () => {
    if (sourceTicket !== ticket) return;
    $("imageState").textContent = "原页读取失败。请检查任务是否过期，或尝试其他页码。";
  };
  pic.src = endpoint("/"+doc+"/"+currentPage);
  if (mobile.matches && reveal) {
    if (!$("reader").classList.contains("open")) returnFocus = document.activeElement;
    $("reader").classList.add("open");
    $("reader").setAttribute("role", "dialog");
    $("reader").setAttribute("aria-modal", "true");
    $("closeDoc").focus();
  }
}
function hideDoc() {
  $("reader").classList.remove("open");
  $("reader").removeAttribute("role"); $("reader").removeAttribute("aria-modal");
  if (returnFocus?.isConnected) returnFocus.focus();
  returnFocus = null;
}
$("showDoc").onclick = () => showPage(currentPage, currentDoc, $("sourceQuote").textContent);
$("closeDoc").onclick = hideDoc;
$("doc").onchange = e => showPage(1, e.target.value, "", false);
$("prev").onclick = () => showPage(currentPage-1, currentDoc, "", false);
$("next").onclick = () => showPage(currentPage+1, currentDoc, "", false);
$("page").onchange = e => showPage(e.target.value, currentDoc, "", false);
$("page").onkeydown = e => { if (e.key === "Enter") e.target.blur(); };
$("smaller").onclick = () => adjustZoom(-1);
$("bigger").onclick = () => adjustZoom(1);
$("fit").onclick = () => adjustZoom(0);
mobile.addEventListener("change", hideDoc);
document.addEventListener("keydown", e => {
  if ($("dialog").open || !$("reader").classList.contains("open")) return;
  if (e.key === "Escape") hideDoc();
  if (e.key === "Tab") {
    const first = $("doc"), last = $("closeDoc");
    if (e.shiftKey && document.activeElement === first) { last.focus(); e.preventDefault(); }
    else if (!e.shiftKey && document.activeElement === last) { first.focus(); e.preventDefault(); }
  }
});

function tag(label) {
  const color = ({"确定矛盾":"bad","待核实":"warn","条件结论":"info","复算相容":"ok",
    "有对应证据":"ok","需补证":"warn","模拟追问":"info","模型评议":"info",
    "图像线索":"info","原稿":"ok"})[label] || "";
  return el("span","tag "+color,label);
}
function chip(n, doc="paper", quote="") {
  const b = button((doc === "problem" ? "题面 " : "")+"第 "+n+" 页", "chip",
                   () => showPage(n, doc, quote), "paper");
  b.dataset.at = doc + n;
  if (currentDoc === doc && n === currentPage) b.classList.add("active");
  return b;
}
function quotes(refs) {
  const box = el("div","citation-list");
  for (const ref of refs) {
    const b = button("", "quote", () => showPage(ref.page, ref.doc, ref.text));
    const head = (ref.doc === "problem" ? "题面" : "论文") + "第 " + ref.page + " 页" + (ref.ocr ? " · OCR" : "");
    b.append(el("span","cite",head), ref.text);
    box.append(b);
  }
  return box;
}
function entry(title, tags=[], pages=[]) {
  const node = el("article","entry");
  const line = el("div","badge-line");
  for (const t of tags) line.append(tag(t));
  for (const p of pages) line.append(chip(p));
  node.append(line, el("h3","",title));
  return node;
}
function finding(f) {
  const n = entry(f.title, [f.status], f.pages);
  n.append(para(f.proof));
  if (f.source) n.append(el("blockquote", "", f.source));
  n.append(textLine("建议",f.next_step,"fix"));
  return n;
}
function taskCard(t) {
  const n = entry("第 " + t.number + " 项 · " + t.label,[t.status],t.rule_pages || []);
  n.append(quotes(t.requirements));
  if (t.answer) n.append(para(t.answer));
  if (t.refs.length) n.append(quotes(t.refs));
  if (t.action) n.append(textLine("建议",t.action,"fix"));
  return n;
}
function reviewCard(r) {
  const n = entry(r.title,["待核实",r.rule_id ? "反例复核" : r.topic]);
  n.append(para(r.reason),quotes(r.refs),textLine("建议", r.action, "fix"));
  return n;
}
function panelCard(p) {
  const n = entry(p.dimension,["模型评议"]);
  n.append(para(p.comment), quotes(p.refs),textLine("答辩追问", p.question,"question"),
           textLine("改稿建议",p.action,"fix"));
  return n;
}
function heading(title, note) {
  const box = el("div","section-heading");
  box.append(el("h2","",title));
  if (note) box.append(para(note));
  return box;
}
function navLink(tab, title, small, count) {
  const b = button("", "nav-link", () => goTab(tab));
  const name = el("span","link-title",title);
  if (small) name.append(el("small","",small));
  b.append(name,el("span","",count),icon("next"));
  return b;
}
function summary(node, printing=false) {
  const m = report.deep, c = m.coverage, items = report.findings;
  const concerns = items.filter(f => labels.slice(0,3).includes(f.status));
  const incompatible = items.filter(f => f.status === "确定矛盾").length;
  const qualified = items.filter(f => f.status === "条件结论").length;
  const open = items.filter(f => f.status === "待核实").length;
  if (report.sample) node.append(para("虚构样稿的预生成报告。可返回首页载入样稿，重新运行。", "near"));
  const summaryText = "规则记录 " + incompatible + " 项确定矛盾、" + qualified + " 项条件结论、" +
    open + " 项待核实。模型意见单独列出。";
  node.append(heading("优先复核", summaryText));
  for (const w of m.warnings) node.append(para(w,"warning"));
  if (!report.problem) node.append(para("未提供赛题，本次不判断分问是否完成。","fine"));
  if (!concerns.length) node.append(para("规则未定位到需要优先复算的项目。未匹配或未能辨读的内容仍需回看原文。","empty"));
  if (!printing) {
    for (const f of concerns.slice(0,2)) node.append(finding(f));
    if (concerns.length > 2) node.append(navLink("checks","查看全部核验项", "包括条件、待核实项和相容结果", items.length+" 项"));
  } else {
    for (const f of concerns.slice(0,3)) node.append(para(f.title + "　" + f.next_step));
  }
  if (m.reviews.length) {
    node.append(el("h3","group-title","主张与反例"),
      para("模型根据原句提出的核实方向，需对照作者的假设和适用范围。","section-note"));
    for (const item of m.reviews) node.append(reviewCard(item));
  }
  if (!printing) {
    if (m.tasks.length) node.append(navLink("tasks","题面逐问对照","从赛题要求定位论文回应", m.tasks.length+" 项"));
    if (m.visuals.length) node.append(navLink("figures","原页图表复核","用原图核对标注与模型读数",m.visuals.length+" 页"));
    if (m.panels.length) node.append(navLink("panel","模拟评委与答辩","按建模、创新、论证、表达追问",m.panels.length+" 项"));
  }
  const d = el(printing ? "section" : "details","source-details");
  d.append(el(printing ? "h3" : "summary", "", "审稿范围与文件校验"));
  d.append(para(report.profile + "。PDF 页码从首页起计。"));
  if (m.mode === "deep") {
    d.append(para((m.engine ? m.engine+"。" : "")+"模型精读覆盖 "+c.text_pages.length+" 页文字。"
      +c.visual_candidates.length+" 个图表或扫描候选页中，已查看 "+c.visual_pages.length+" 页，视觉模型每页最多取一处。"));
    if (c.repeated_text_pages?.length) d.append(para("第 "+c.repeated_text_pages.join("、")+" 页另有仅含重复字符的片段，已跳过这些片段。"));
    if (c.unexpanded) d.append(para("另有 "+c.unexpanded+" 组候选摘录未展开反例检验。"));
    if (c.screened) d.append(para("有 "+c.screened+" 条初稿在事实复核时被拦截或重写。"));
  }
  for (const doc of [report.source,report.problem].filter(Boolean)) {
    d.append(para(doc.filename + " · " + doc.physical_pages + " 页"),para("SHA-256　"+doc.sha256));
    if (doc.ocr_pages.length) d.append(para("使用本机 OCR 补充定位的页码　"+doc.ocr_pages.join("、")));
  }
  node.append(d);
}
function tasks(node) {
  const list = report.deep.tasks;
  node.append(heading("题面逐问对照","点击题面或论文摘录即可查看对应原页。未定位到回应不能直接判为漏答。"));
  if (!report.problem) node.append(para("本次没有提供题面。将论文和赛题一起提交可启用对照。","empty"));
  else if (!list.length) node.append(para("无法稳定划分题面要求，请对照赛题原件。","empty"),chip(1,"problem"));
  else list.forEach(t => node.append(taskCard(t)));
}
function checks(node, printing=false) {
  const all = report.findings;
  const bar = el("div","row-between");
  bar.append(el("h2","","规则核验"));
  if (!printing) {
    const select = el("select");
    select.setAttribute("aria-label","筛选核验状态");
    for (const label of ["全部", ...labels]) {
      const count = label === "全部" ? all.length : all.filter(f => f.status === label).length;
      const opt = new Option(label + "（" + count + "）",label);
      opt.disabled = count === 0 && label !== "全部";
      select.add(opt);
    }
    select.value = filter;
    select.onchange = () => { filter = select.value; goTab("checks"); $("contents").querySelector("select").focus(); };
    bar.append(select);
  }
  node.append(bar, para("按对结论的影响排列。相容只表示当前精度下未发现冲突，单位、情景和条件仍需核实。","section-note"));
  const list = all.filter(f => printing || filter === "全部" || f.status === filter);
  if (!list.length) node.append(para("没有匹配到可报告的检查项。未检出问题不等于内容已经核实。","empty"));
  let group = "";
  for (const f of list) {
    if (group !== f.priority) {
      group = f.priority;
      node.append(el("h3","group-title",group));
    }
    node.append(finding(f));
  }
  if (!printing && report.repeated_values.length) {
    node.append(el("h3","group-title","跨页数字回查"),
      para("相同读数可能属于不同指标或情景。以下最多列十项，其余见 JSON。","section-note"));
    for (const t of report.repeated_values.slice(0,10)) {
      const n = entry(t.literal, ["同值定位"], t.pages);
      n.append(para(t.first), para(t.last));
      node.append(n);
    }
  }
}
function figures(node) {
  const m = report.deep;
  const data = m.visuals;
  node.append(heading("图表复核","标有「表格文字层复核」的记录按印刷值排序。其他读数来自视觉模型，可能误识别数字、图例或单位。请点页码比对。"));
  if (!data.length) node.append(para(m.mode === "rules" ? "快速核查只索引图表编号。自动深审会查看候选图表页。" : "本次没有形成可展示的图表记录。","empty"));
  for (const v of data) {
    const n = entry(v.label,[v.origin === "table_text" ? "表格文字层复核" : "图像线索"],[v.page]);
    n.append(para(v.observation),textLine("复核", v.verify,"fix"));
    if (v.unconfirmed.length) n.append(para("同页文字未匹配到的读数　" + v.unconfirmed.join("、") + "。请以原图为准。","warning"));
    node.append(n);
  }
  for (const n of m.coverage.visual_skipped || []) {
    const p = el("div","entry");
    p.append(chip(n),para("未辨认出可稳定解读的数据图表，请回看原页。","fine"));
    node.append(p);
  }
}
function panel(node) {
  const items = report.deep.panels;
  if (items.length) {
    node.append(heading("模拟评委与答辩","这些评议基于所引摘录，不是官方评分，也不预测奖次。"));
    items.forEach(item => node.append(panelCard(item)));
    const absent = ["建模","创新","论证","表达"].filter(k => !items.some(i => i.dimension === k));
    if (absent.length) node.append(para(absent.join("、")+"未形成通过验证的意见。","warning"));
  } else {
    node.append(heading("阅读提示","本次未生成模型评议。下列自查提纲来自本地规则。"));
    for (const item of report.reading_prompts) {
      const n = entry(item.dimension,["规则提示"],item.pages);
      n.append(para(item.comment));
      if (item.source) n.append(el("blockquote","",item.source));
      n.append(textLine("提问",item.question,"question"));
      node.append(n);
    }
  }
}
function pageIndex(node) {
  const facts = report.facts;
  node.append(heading("逐页索引","按 PDF 物理页排列。编号可能受排版、图像和上下标影响。"));
  node.append(para("识别到 " + facts.figures.value + " 个图号、" + facts.tables.value + " 个表号、" + facts.equations.value + " 个行末公式编号。","meta-note"));
  for (const key of ["page_budget","ai","references","citations_matched","ocr"]) {
    const item = facts[key];
    if (item) node.append(para(item.basis+"　"+item.value+" "+item.unit,"meta-note"));
  }
  for (const row of report.page_index) {
    const n = el("div","index-row"), content = el("div");
    content.append(el("b","", row.headings.filter(Boolean).slice(0,2).join(" · ") || row.topics.join("、") || "查看原页"));
    const desc = [row.chars+" 个可读字符"];
    if (row.ocr) desc.push("OCR 补充");
    for (const [key, label] of [["figures","图"],["tables","表"],["equations","式"]]) {
      if (row[key].length) desc.push(label + " " + [...new Set(row[key])].join("、"));
    }
    content.append(para(desc.join("　")));
    n.append(chip(row.page),content);
    node.append(n);
  }
}
const chapters = [
  ["summary","审稿重点",summary],["tasks","逐问对照",tasks],["checks","核验项",checks],
  ["figures","图表",figures],["panel","模拟评委",panel],["index","页索引",pageIndex]
];
function goTab(key, focus=false) {
  activeTab = key;
  for (const b of $("tabs").children) {
    if (b.dataset.tab === key) {
      b.setAttribute("aria-current","page");
      b.scrollIntoView({block:"nearest",inline:"nearest"});
      if (focus) b.focus();
    } else b.removeAttribute("aria-current");
  }
  $("contents").replaceChildren();
  chapters.find(c => c[0] === key)[2]($("contents"));
  $("contents").scrollTop = 0;
}
function showReport(d, preserve=false) {
  const oldScroll = $("contents").scrollTop;
  report = d;
  $("resultName").textContent = d.sample ? "渡船补给方案 · 示例报告" : d.source.filename;
  $("resultInfo").textContent = d.source.physical_pages+" 页论文 · " + (d.problem ? d.problem.physical_pages+" 页赛题" : "未附赛题")
    + " · " + d.state_label;
  $("resetText").textContent = d.sample ? "返回" : "新审稿";
  $("doc").options[1].disabled = !d.problem;
  $("runningBar").hidden = !previewing;
  $("export").disabled = previewing;
  $("cancelLive").disabled = !previewing;
  $("tabs").replaceChildren();
  for (const [key, name] of chapters) {
    const b = button(key === "panel" && !d.deep.panels.length ? "阅读提示" : name,"",() => goTab(key));
    b.dataset.tab = key;
    $("tabs").append(b);
  }
  view("report");
  if (!preserve) {
    filter = "全部";
    adjustZoom(0);
    showPage(d.findings[0]?.pages[0] || d.deep.reviews[0]?.refs[0]?.page || 1, "paper","",false);
  }
  goTab(preserve ? activeTab : "summary");
  if (preserve) $("contents").scrollTop = oldScroll;
}
function buildPrint() {
  if (!report) return;
  const dest = $("print");
  dest.replaceChildren(el("h1","","数学建模审稿意见"),para($("resultName").textContent),para($("resultInfo").textContent,"meta-note"));
  for (const [, , render] of chapters) render(dest,true);
  return dest;
}
function printReport() {
  $("dialog").close();
  buildPrint();
  window.print();
}
addEventListener("beforeprint", buildPrint);
addEventListener("afterprint", () => $("print").replaceChildren());
$("export").onclick = () => {
  const link = (type, title, desc) => {
    const n = el(type ? "a" : "button", "export-link");
    if (type) {
      n.href = endpoint("/report."+type);
      n.download = "审稿报告."+type;
    } else n.onclick = printReport;
    const text = el("span","",title);
    text.append(el("small","",desc));
    n.append(icon(type ? "download" : "print"),text);
    return n;
  };
  dialog("导出报告",para("文件会包含原文摘录，请按论文的保密要求保存。"),
    ...(report.pdf_available ? [link("pdf","PDF 审稿报告","自动排版，包含可跳转的章节书签")] : []),
    link("md","Markdown 报告","按章节阅读，适合继续标注意见"),
    link("json","JSON 证据","保留来源、校验值和结构化核查记录"),
    link(null,"打印或保存为 PDF","在系统打印窗口选择保存为 PDF"));
};
init();
