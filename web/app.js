/* stat-agent 界面逻辑：上传 → 分析 → 勾选 → 汇总表 → 导出 */
"use strict";

const S = {
  snap: null,
  selected: new Set(),
  yearFrom: null,
  yearTo: null,
  filter: "all",
  search: "",
  building: false,
  buildSeq: 0,
  userCleared: false,
  overrides: {},      // cellId -> 数值 | null（手工留空）
  table: null,        // 最近一次 /api/build 的结果
  inspectId: null,    // 当前打开的格子
  mode: null,         // tables=还原表格 / fill=填进模板
  tableIdx: 0,        // 当前查看的表
  rowSel: null,       // 当前表的选中行
  colSel: null,       // 当前表的选中列
  selByTable: {},     // 每张表各记各的勾选：切换表格/数据源不会互相顶掉
  yearOnly: null,     // 只显示某一年（null=全部列）
};

const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* ---------------- 小工具 ---------------- */

function toast(msg, isErr = false) {
  const el = $("toast");
  el.textContent = msg;
  el.className = "toast show" + (isErr ? " err" : "");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (el.className = "toast"), 2600);
}

function progress(pct, text) {
  const wrap = $("progress");
  if (pct == null) {
    wrap.className = "progress";
    return;
  }
  wrap.className = "progress show";
  $("progressBar").style.width = Math.round(pct * 100) + "%";
  $("progressText").innerHTML =
    esc(text || "") + '　<a href="#" id="progressEscape" style="color:#93c5fd;text-decoration:none">卡住了？点这里</a>';
  const esc2 = $("progressEscape");
  if (esc2) {
    esc2.onclick = (e) => {
      e.preventDefault();
      progress(null);
      toast("已停止等待，可以点「重新分析」或刷新页面");
    };
  }
}

function fmt(v) {
  if (v == null) return "";
  if (typeof v !== "number") return String(v);
  const s = Math.abs(v) >= 1000 ? v.toLocaleString("zh-CN", { maximumFractionDigits: 2 })
    : String(Math.round(v * 10000) / 10000);
  return s;
}

function fmtSize(n) {
  if (!n) return "";
  if (n < 1024) return n + " B";
  if (n < 1024 * 1024) return (n / 1024).toFixed(0) + " KB";
  return (n / 1024 / 1024).toFixed(1) + " MB";
}

const ICON = { pdf: "📕", excel: "📊", image: "🖼️", text: "📄" };

/* ---------------- 请求 ---------------- */

async function apiGet(path) {
  const r = await fetch(path);
  const j = await r.json();
  if (!r.ok || j.ok === false) throw new Error(j.error || "请求失败");
  return j;
}

async function apiPost(path, body) {
  const r = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  const ct = r.headers.get("Content-Type") || "";
  if (!ct.includes("json")) {
    if (!r.ok) throw new Error("请求失败 " + r.status);
    return { blob: await r.blob(), headers: r.headers };
  }
  const j = await r.json();
  if (!r.ok || j.ok === false) throw new Error(j.error || "请求失败");
  return j;
}

/* ---------------- 上传 ---------------- */

function uploadOne(file, idx, total, role) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const q = `/api/upload?name=${encodeURIComponent(file.name)}` + (role ? `&role=${role}` : "");
    xhr.open("POST", q);
    xhr.upload.onprogress = (e) => {
      if (!e.lengthComputable) return;
      const mb = (n) => (n / 1048576).toFixed(1);
      const frac = (idx + e.loaded / Math.max(1, e.total)) / Math.max(1, total);
      progress(Math.min(0.4, 0.4 * frac),
        `上传 ${file.name}　${mb(e.loaded)} / ${mb(e.total)} MB`);
    };
    xhr.onload = () => {
      let j = null;
      try { j = JSON.parse(xhr.responseText || "{}"); } catch (_e) { /* 非 JSON */ }
      if (xhr.status === 200 && j && j.ok) resolve(j);
      else reject(new Error((j && j.error) || `上传失败 ${xhr.status}`));
    };
    xhr.onerror = () => reject(new Error("上传中断（网络或文件被占用）"));
    xhr.ontimeout = () => reject(new Error("上传超时"));
    xhr.send(file);
  });
}

async function uploadFiles(fileList, role) {
  const files = Array.from(fileList || []);
  if (!files.length) return;
  if (role === "template") {
    const bad = files.filter((f) => !/\.(xlsx|xlsm|xls)$/i.test(f.name));
    if (bad.length) {
      toast("目标表只能是 Excel 文件：" + bad.map((f) => f.name).join("、"), true);
      return;
    }
  }
  for (let i = 0; i < files.length; i++) {
    const f = files[i];
    progress(0.01, `准备上传 ${f.name}`);
    try {
      await uploadOne(f, i, files.length, role);
    } catch (e) {
      progress(null);
      toast(`上传失败：${f.name}（${e.message}）`, true);
      return;
    }
  }
  await doAnalyze();
}

async function doAnalyze() {
  // 换了文件，之前手工改过的格子可能已经没意义了
  S.overrides = {};
  if (S.inspectId) closePop();
  const pages = ($("pageRange").value || "").trim();
  const yearHint = ($("yearHint").value || "").trim();
  try {
    await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pages, yearHint }),
    });
  } catch (e) {
    toast("无法启动分析：" + e.message, true);
    return;
  }
  progress(0.02, "分析中…");
  const t0 = Date.now();
  let lastState = "";
  for (;;) {
    let st;
    try {
      st = await apiGet("/api/status");
    } catch (e) {
      progress(null);
      toast("分析状态读取失败（服务可能重启了）：" + e.message, true);
      return;
    }
    lastState = st.state || "unknown";
    if (lastState === "done") break;
    if (lastState === "error") {
      progress(null);
      toast("分析失败：" + st.error, true);
      return;
    }
    // 服务重启后状态会变回 idle —— 这时候死等下去页面就“卡住了”
    if (lastState !== "running") {
      progress(null);
      toast("分析中断了（服务状态 " + lastState + "），请点「重新分析」再试", true);
      await loadSnapshot(false).catch(() => {});
      return;
    }
    const secs = Math.floor((Date.now() - t0) / 1000);
    if (secs > 60 * 45) {
      progress(null);
      toast("分析超过 45 分钟，已停止等待。可以填「页码范围」缩短范围", true);
      return;
    }
    let eta = "";
    if (st.pct > 0.03 && secs > 4) {
      const left = Math.round(secs / st.pct - secs);
      if (left > 5) eta = `　约剩 ${left >= 60 ? Math.floor(left / 60) + " 分 " + (left % 60) + " 秒" : left + " 秒"}`;
    }
    progress(Math.max(0.02, st.pct || 0), `${st.msg || "分析中…"}　${secs}s${eta}`);
    await sleep(350);
  }
  progress(1, "分析完成");
  await loadSnapshot(true);
  setTimeout(() => progress(null), 700);
}

/* ---------------- 快照渲染 ---------------- */

async function loadSnapshot(resetSelection) {
  const snap = await apiGet("/api/snapshot");
  S.snap = snap;
  if (resetSelection) S.selByTable = {};   // 重新分析后表格重排，旧的勾选作废
  const mg = snap.merge || { enabled: true, groups: [] };
  const chk = $("chkMerge");
  if (chk) chk.checked = !!mg.enabled;
  const cnt = $("mergeCount");
  if (cnt) {
    cnt.textContent = (mg.groups || []).length;
    cnt.classList.toggle("zero", !(mg.groups || []).length);
    cnt.title = (mg.groups || []).map((g) => `${g.title}  ${g.years.join("/")}`).join("\n")
      || "没有可合并的同名表（每个指标只有一年）";
  }

  // 第一次拿到数据、或点了“重新分析”时给出默认勾选：优先选匹配上目标表的指标
  const shouldDefault = resetSelection || (!S.userCleared && S.selected.size === 0);
  if (shouldDefault) {
    S.selected = new Set(defaultSelection(snap));
  }
  if (!S.yearFrom || !S.yearTo) {
    const tplYears = snap.template && snap.template.years && snap.template.years.length
      ? snap.template.years : (snap.years || []);
    if (tplYears.length) {
      S.yearFrom = Math.min(...tplYears);
      S.yearTo = Math.max(...tplYears);
    }
  }
  if (S.yearFrom) $("yearFrom").value = S.yearFrom;
  if (S.yearTo) $("yearTo").value = S.yearTo;

  if (!S.mode) {
    // 默认给「还原表格」：它不依赖目标表结构，打开就能看到 18 个市 × 各年
    S.mode = "tables";
  }
  syncModeSeg();
  renderHead();
  renderFiles();
  renderTemplate();
  renderIndicators();
  await rebuild();
  openFromHash();
}

/** 支持用 #cell=指标|年份 直接打开某一格的检查器（方便截图/分享） */
function openFromHash() {
  if (!location.hash.startsWith("#cell=")) return;
  const id = decodeURIComponent(location.hash.slice(6));
  const td = document.querySelector(`td[data-id="${CSS.escape(id)}"]`);
  if (td) openPop(td);
}

function defaultSelection(snap) {
  const inds = snap.indicators || [];
  const matched = inds.filter((i) => i.matchRow);
  if (matched.length) return matched.map((i) => i.key);
  return inds.slice(0, 6).map((i) => i.key);
}

function renderHead() {
  const snap = S.snap || {};
  const st = snap.stats || {};
  $("pillRecords").textContent = `${st.records || 0} 条记录`;
  $("pillInds").textContent = `${st.indicators || 0} 个指标`;
  const ys = snap.years || [];
  $("pillYears").textContent = ys.length ? `${ys[0]}–${ys[ys.length - 1]}` : "—";
  const nf = (snap.files || []).length;
  $("headline").textContent = nf
    ? `${nf} 个文件 · ${st.records || 0} 条记录 · 勾选右侧指标即可填入下方汇总表`
    : "把年鉴拖进左侧，右侧挑数据，下方看汇总表";
}

function renderFiles() {
  const list = $("fileList");
  const files = (S.snap && S.snap.files) || [];
  $("fileCount").textContent = files.length ? `(${files.length})` : "";
  const nSrc = files.filter((f) => f.role !== "template").length;
  const clearBtn = $("btnClearSrc");
  if (clearBtn) {
    clearBtn.disabled = nSrc === 0;
    clearBtn.textContent = nSrc ? `清空数据源（${nSrc}）` : "清空数据源";
  }
  if (!files.length) {
    list.innerHTML = '<div class="empty-hint">还没有文件</div>';
    return;
  }
  list.innerHTML = "";
  files.forEach((f) => {
    const el = document.createElement("div");
    el.className = "file";
    const isTpl = f.role === "template";
    const canTpl = f.kind === "excel";
    const sub = [];
    if (f.kind === "pdf" || f.kind === "excel" || f.kind === "image") {
      sub.push(`${f.records || 0} 条记录`);
    }
    sub.push(fmtSize(f.size));
    el.innerHTML = `
      <div class="ico">${ICON[f.kind] || "📄"}</div>
      <div class="meta">
        <div class="nm" title="${esc(f.name)}">${esc(f.name)}</div>
        <div class="sub">
          <span class="tag ${isTpl ? "tpl" : ""}">${isTpl ? "目标表" : "数据源"}</span>
          <span>${sub.join(" · ")}</span>
        </div>
      </div>
      <button class="x" title="移除">×</button>`;
    const toggle = el.querySelector(".tag");
    if (canTpl) {
      toggle.style.cursor = "pointer";
      toggle.title = isTpl ? "点击改为数据源" : "点击设为目标表";
      toggle.onclick = async (ev) => {
        ev.stopPropagation();
        try {
          const j = await apiPost("/api/role", { name: f.name, role: isTpl ? "source" : "template" });
          S.snap = j;
          S.selByTable = {};
          renderHead();
          renderFiles();
          renderTemplate();
          renderIndicators();
          await rebuild();          // 只重读目标表的结构，不重跑 OCR
          toast(isTpl ? "已改为数据源" : "已设为目标表");
        } catch (e) {
          toast(e.message, true);
        }
      };
    }
    el.querySelector(".x").onclick = async () => {
      try {
        const j = await apiPost("/api/remove", { name: f.name });
        S.snap = j;
        S.selByTable = {};
        renderHead();
        renderFiles();
        renderTemplate();
        renderIndicators();
        await rebuild();            // 记录已按文件摘掉，不需要重新识别
        toast(`已移除：${f.name}`);
      } catch (e) {
        toast(e.message, true);
      }
    };
    list.appendChild(el);
  });
}

function renderTemplate() {
  const card = $("tplCard");
  const snap = S.snap || {};
  if (snap.templateError) {
    card.innerHTML = `<div class="tpl-err">目标表识别失败：${esc(snap.templateError)}</div>`;
    return;
  }
  const t = snap.template;
  if (!t) {
    card.innerHTML = '<div class="empty-hint">未设置。放一个 Excel 进来会自动识别。</div>';
    return;
  }
  const matched = (t.matches || []).filter((m) => m.key && m.score >= 70).length;
  card.innerHTML = `
    <div class="row"><span>工作表</span><span>${esc(t.sheet)}</span></div>
    <div class="row"><span>年份</span><span>${t.years.length ? `${t.years[0]}–${t.years[t.years.length - 1]}` : "—"}</span></div>
    <div class="row"><span>指标行</span><span>${t.rows.length}</span></div>
    <div class="row"><span>已匹配</span><span>${matched} / ${t.rows.length}</span></div>
    <div class="row"><span></span><button class="btn tiny" id="btnTplView">预览目标表</button></div>`;
  const vb = $("btnTplView");
  if (vb) vb.onclick = openTemplate;
}

function renderIndicators() {
  const box = $("indList");
  const snap = S.snap || {};
  const all = snap.indicators || [];
  const notes = (snap.files || []).flatMap((f) => f.notes || []);

  // 还原表格模式：右侧列“表”，不是“指标”
  if (S.mode === "tables") {
    $("selCount").textContent = "";
    $("btnSelMatched").style.display = "none";
    $("btnSelNone").style.display = "none";
    $("search").style.display = "none";
    $("filterSeg").style.display = "none";
    return renderTableCards();
  }
  $("btnSelMatched").style.display = "";
  $("btnSelNone").style.display = "";
  $("search").style.display = "";
  $("filterSeg").style.display = "";

  if (!all.length) {
    const noteHtml = notes.length
      ? `<div class="note-list">${notes.slice(0, 4).map((n) => `<p>· ${esc(n)}</p>`).join("")}</div>`
      : "";
    box.innerHTML = `<div class="empty-hint big">
        <p>${notes.length ? "识别到内容，但没能整理成数据" : "把年鉴 PDF 和目标 Excel 拖到左边"}</p>
        <p class="dim">${notes.length ? "" : "识别出的指标会出现在这里，勾选后填进下方汇总表"}</p>
        ${noteHtml}</div>`;
    return;
  }

  const q = S.search.trim().toLowerCase();
  const maxYears = Math.max(1, ...all.map((i) => i.years.length));
  const rows = all.filter((i) => {
    if (q && !i.name.toLowerCase().includes(q) && !(i.unit || "").toLowerCase().includes(q)) return false;
    if (S.filter === "matched" && !i.matchRow) return false;
    if (S.filter === "rich" && i.years.length < Math.max(2, maxYears - 2)) return false;
    return true;
  });

  box.innerHTML = "";
  if (notes.length) {
    const bar = document.createElement("div");
    bar.className = "note-bar";
    bar.innerHTML = notes.slice(0, 2).map((n) => `<p>· ${esc(n)}</p>`).join("");
    box.appendChild(bar);
  }
  if (!rows.length) {
    box.appendChild(Object.assign(document.createElement("div"), {
      className: "empty-hint", textContent: "没有符合条件的指标",
    }));
    return;
  }
  rows.forEach((i) => {
    const on = S.selected.has(i.key);
    const el = document.createElement("div");
    el.className = "ind" + (on ? " on" : "");
    const yrs = i.years.length > 8
      ? `${i.years[0]}–${i.years[i.years.length - 1]}（${i.years.length} 年）`
      : i.years.join("、");
    let badge = "";
    if (i.matchRow) {
      const low = i.matchScore < 90;
      badge = `<span class="badge ${low ? "low" : ""}" title="匹配度 ${i.matchScore}">对应第 ${i.matchRow} 行${low ? " · " + i.matchScore : ""}</span>`;
    }
    el.innerHTML = `
      <div class="cb"></div>
      <div class="body">
        <div class="ttl">
          <span class="name">${esc(i.name)}</span>
          ${i.unit ? `<span class="unit">${esc(i.unit)}</span>` : ""}
          ${badge}
        </div>
        <div class="ylist">${esc(yrs)}　·　${i.count} 个值</div>
        <div class="src">${esc(i.tables[0] || (i.sources[0] || ""))}</div>
      </div>
      <div class="cov">
        <span class="n">${i.years.length}</span><span class="u">年</span>
        <div class="bar-cover"><i style="width:${Math.round((i.years.length / maxYears) * 100)}%"></i></div>
      </div>`;
    el.onclick = () => toggle(i.key);
    box.appendChild(el);
  });
  $("selCount").textContent = `已选 ${S.selected.size}`;
}

function toggle(key) {
  if (S.selected.has(key)) S.selected.delete(key);
  else S.selected.add(key);
  renderIndicators();
  scheduleBuild();
}

/* ---------------- 汇总表 ---------------- */

let buildTimer = null;
function scheduleBuild() {
  clearTimeout(buildTimer);
  buildTimer = setTimeout(rebuild, 220);
}

async function rebuild() {
  if (S.mode === "tables") { renderBlockGrid(); return; }
  if (!S.snap || !(S.snap.files || []).length) {
    renderTableEmpty("汇总表是空的");
    return;
  }
  const seq = ++S.buildSeq;
  S.building = true;
  try {
    const data = await apiPost("/api/build", payloadBase());
    if (seq !== S.buildSeq) return;
    renderTable(data);
  } catch (e) {
    renderTableEmpty("生成失败：" + e.message);
  } finally {
    if (seq === S.buildSeq) S.building = false;
  }
}

function payloadBase() {
  return {
    keys: Array.from(S.selected),
    yearRange: S.yearFrom && S.yearTo ? [S.yearFrom, S.yearTo] : null,
    overrides: S.overrides,
  };
}

function renderTableEmpty(msg) {
  $("tableWrap").innerHTML = `<div class="empty-hint big"><p>${esc(msg)}</p></div>`;
  $("tableStats").innerHTML = "";
  $("btnExport").disabled = true;
  $("tableSub").textContent = "勾选右侧指标后自动生成";
}

function renderTable(data) {
  const rows = data.rows || [];
  const years = data.years || [];
  S.table = data;
  $("btnExport").disabled = rows.length === 0;
  if (!rows.length) {
    renderTableEmpty("选中的指标里没有可填的数据");
    return;
  }

  const sum = data.summary || {};
  $("tableSub").textContent = (S.snap && S.snap.template)
    ? `按目标表「${S.snap.template.sheet}」结构生成`
    : "按勾选指标生成新表";
  $("tableStats").innerHTML =
    `<span>已填 <b>${sum.filled || 0}</b></span>` +
    `<span>原有 <b>${sum.kept || 0}</b></span>` +
    `<span>未找到 <b>${sum.missing || 0}</b></span>` +
    (sum.conflict ? `<span style="color:#c2410c">冲突 <b>${sum.conflict}</b></span>` : "") +
    (sum.manual ? `<span style="color:#1d4ed8">手工 <b>${sum.manual}</b></span>` : "") +
    `<span>未选 <b>${sum.skipped || 0}</b></span>`;

  const head = years.map((y) => `<th>${y}</th>`).join("");
  const body = rows.map((r) => {
    const tag = r.kind === "extra"
      ? '<span class="rowtag extra">附加</span>'
      : r.kind === "new" ? '<span class="rowtag new">新建</span>'
        : (r.score && r.score < 90 ? `<span class="rowtag low">${Math.round(r.score)}</span>` : "");
    const tds = years.map((y) => {
      const c = (r.cells || []).find((x) => x.year === y);
      if (!c) return `<td class="c-skipped"></td>`;
      const cls = "c-" + c.status;
      const val = c.value == null
        ? (c.status === "missing" ? "—" : (c.status === "conflict" || c.status === "manual_empty" ? "⚠" : ""))
        : `<b>${esc(fmt(c.value))}</b>` +
          (c.status === "conflict" ? '<span class="warnmark">⚠</span>' : "") +
          (c.manual ? '<span class="warnmark" style="color:#2563eb">✎</span>' : "");
      const tip = [c.note, c.score ? `匹配度 ${Math.round(c.score)}` : ""].filter(Boolean).join(" · ");
      return `<td class="num ${cls}" data-id="${esc(c.id)}" title="${esc(tip)}">${val}</td>`;
    }).join("");
    return `<tr><th title="${esc(r.label)}">${esc(r.label)}${tag}</th>${tds}</tr>`;
  }).join("");

  $("tableWrap").innerHTML =
    `<table class="sum"><thead><tr><th>指标</th>${head}</tr></thead><tbody>${body}</tbody></table>`;

  if (S.inspectId) refreshPop();
}

/* ---------------- 导出 ---------------- */

async function doExport() {
  if (S.mode === "tables") return exportTables();
  if (!S.selected.size) return toast("先勾选指标", true);
  $("btnExport").disabled = true;
  try {
    const r = await fetch("/api/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payloadBase()),
    });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      throw new Error(j.error || "导出失败");
    }
    const cd = r.headers.get("Content-Disposition") || "";
    const m = /filename\*=UTF-8''([^;]+)/.exec(cd);
    const name = m ? decodeURIComponent(m[1]) : "汇总表.xlsx";
    const blob = await r.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 0);
    toast("已导出：" + name);
  } catch (e) {
    toast(e.message, true);
  } finally {
    $("btnExport").disabled = false;
  }
}

/* ---------------- 还原表格（行=类目，列=指标） ---------------- */

function renderTableCards() {
  const box = $("indList");
  const snap = S.snap || {};
  const tables = snap.tables || [];
  if (!tables.length) {
    const notes = (snap.files || []).flatMap((f) => f.notes || []);
    box.innerHTML = `<div class="empty-hint big">
        <p>还没有还原出表格</p>
        <p class="dim">拖入年鉴 PDF 或表格图片后，会按原表结构列出（行=地级市等类目，列=那张表的指标）</p>
        ${notes.length ? `<div class="note-list">${notes.slice(0, 4).map((n) => `<p>· ${esc(n)}</p>`).join("")}</div>` : ""}
      </div>`;
    renderBlockGrid();
    return;
  }
  if (S.tableIdx == null || S.tableIdx >= tables.length) S.tableIdx = 0;

  // 按来源文件分组：两个数据源各自一块，不会混在一起
  const groups = new Map();
  tables.forEach((t, i) => {
    const key = t.source || "（未知来源）";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push({ t, i });
  });

  box.innerHTML = "";
  groups.forEach((items, source) => {
    const head = document.createElement("div");
    head.className = "src-group";
    head.innerHTML = `<span class="ico">▤</span><b>${esc(source)}</b>
      <span class="n">${items.length} 张表</span>`;
    box.appendChild(head);
    items.forEach(({ t, i }) => {
      const el = document.createElement("div");
      el.className = "ind tb" + (i === S.tableIdx ? " on" : "");
      el.innerHTML = `
        <div class="body">
          <div class="ttl">
          <span class="name">${esc(t.title)}</span>
          ${t.year ? `<span class="badge">${t.year} 年</span>` : ""}
          ${t.merged ? `<span class="badge merge" title="${esc((t.mergedFrom || []).map((x) => x.source).join("\n"))}">跨年合并</span>` : ""}
        </div>
        <div class="ylist">${t.page && !t.merged ? `第 ${t.page} 页　·　` : ""}${t.rows.length} 行 × ${t.columns.length} 列${t.merged ? `　·　${(t.mergedFrom || []).length} 个来源` : ""}</div>
          <div class="src">${esc(t.columns.map((c) => c.name).slice(0, 6).join("、"))}</div>
        </div>
        <div class="cov"><span class="n">${t.rows.length}</span><span class="u">行</span></div>`;
      el.onclick = () => {
        S.tableIdx = i;
        renderTableCards();
        renderBlockGrid();
      };
      box.appendChild(el);
    });
  });
  renderBlockGrid();
}

function ensureSel(t, idx) {
  const i = idx == null ? S.tableIdx : idx;
  let s = S.selByTable[i];
  if (!s) {
    s = {
      rows: new Set(t.rows.map((_, k) => k)),
      cols: new Set(t.columns.map((_, k) => k)),
      year: null,
    };
    S.selByTable[i] = s;
  }
  // 直接把引用交给当前渲染，勾选变化会同步写回这张表自己的记录
  S.rowSel = s.rows;
  S.colSel = s.cols;
  S.yearOnly = s.year;
}

/** 某张表当前的勾选：没调整过就返回 null（=全部） */
function selFor(idx) {
  const tables = (S.snap && S.snap.tables) || [];
  const t = tables[idx];
  const s = S.selByTable[idx];
  if (!t || !s) return { rows: null, cols: null };
  const rows = s.rows.size === t.rows.length ? null : Array.from(s.rows).sort((a, b) => a - b);
  const cols = s.cols.size === t.columns.length ? null : Array.from(s.cols).sort((a, b) => a - b);
  return { rows, cols };
}

function yearsOf(t) {
  const out = [];
  t.columns.forEach((c, i) => {
    const m = /(19|20)\d{2}/.exec(c.name || "");
    if (m && !out.some((x) => x.y === m[0])) out.push({ i, y: m[0] });
  });
  return out;
}

function renderBlockGrid() {
  const tables = (S.snap && S.snap.tables) || [];
  $("btnExport").disabled = tables.length === 0;
  $("btnExportSel").disabled = tables.length === 0;
  $("btnWrite").disabled = tables.length === 0;
  if (!tables.length) {
    renderTableEmpty("还没有还原出表格");
    $("tableSub").textContent = "按年鉴原表结构还原";
    return;
  }
  const t = tables[S.tableIdx] || tables[0];
  ensureSel(t, S.tableIdx);

  // 年份太多的表，只显示选中的那一年
  const yrs = yearsOf(t);
  const shown = t.columns.map((c, i) => ({ c, i }))
    .filter(({ i }) => !S.yearOnly || String(t.columns[i].name).includes(S.yearOnly));

  const nRow = S.rowSel.size, nCol = S.colSel.size;
  $("tableSub").textContent = `${t.year ? t.year + " 年 · " : ""}${t.title}（${t.rows.length} 行 × ${t.columns.length} 列）`;
  $("tableStats").innerHTML =
    `<span>共 <b>${tables.length}</b> 张表</span>` +
    `<span>已选 <b>${nRow}</b> 行 × <b>${nCol}</b> 列</span>`;

  const yearBar = yrs.length >= 2
    ? `<div class="yearbar"><span>年份</span>
        <button data-y="" class="${S.yearOnly ? "" : "on"}">全部</button>
        ${yrs.map((x) => `<button data-y="${x.y}" class="${S.yearOnly === x.y ? "on" : ""}">${x.y}</button>`).join("")}
      </div>`
    : "";

  const allOn = nRow === t.rows.length && nCol === t.columns.length;
  const head = `<th class="corner"><label><input type="checkbox" id="selAll"${allOn ? " checked" : ""}> 指标</label></th>` +
    shown.map(({ c, i }) => {
      const on = S.colSel.has(i);
      return `<th class="${on ? "" : "off"}"><label><input type="checkbox" data-col="${i}"${on ? " checked" : ""}> ${esc(c.name)}</label>${c.unit ? `<br><span class="u">${esc(c.unit)}</span>` : ""}</th>`;
    }).join("");

  const body = t.rows.map((r, ri) => {
    const on = S.rowSel.has(ri);
    const tds = shown.map(({ i: ci }) => {
      const v = r.values[ci];
      const cls = on ? (v == null ? "c-missing" : "c-filled") : "c-rowoff";
      return `<td class="num ${cls}">${v == null ? "—" : esc(fmt(v))}</td>`;
    }).join("");
    return `<tr class="${on ? "rowon" : ""}"><th><label><input type="checkbox" data-row="${ri}"${on ? " checked" : ""}> ${esc(r.label)}</label></th>${tds}</tr>`;
  }).join("");

  $("tableWrap").innerHTML = yearBar +
    `<table class="sum"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;

  const yb = $("tableWrap").querySelector(".yearbar");
  if (yb) {
    yb.onclick = (e) => {
      const b = e.target.closest("button[data-y]");
      if (!b) return;
      S.yearOnly = b.dataset.y || null;
      if (S.selByTable[S.tableIdx]) S.selByTable[S.tableIdx].year = S.yearOnly;
      renderBlockGrid();
    };
  }

  $("tableWrap").onclick = (e) => {
    const cb = e.target.closest("input[type=checkbox]");
    if (!cb) return;
    if (cb.id === "selAll") {
      if (cb.checked) {
        t.rows.forEach((_, k) => S.rowSel.add(k));
        t.columns.forEach((_, k) => S.colSel.add(k));
      } else {
        S.rowSel.clear();
        S.colSel.clear();
      }
    } else if (cb.dataset.col != null) {
      const i = Number(cb.dataset.col);
      cb.checked ? S.colSel.add(i) : S.colSel.delete(i);
    } else if (cb.dataset.row != null) {
      const i = Number(cb.dataset.row);
      cb.checked ? S.rowSel.add(i) : S.rowSel.delete(i);
    }
    renderBlockGrid();
  };
}

function filenameFrom(resp) {
  const cd = resp.headers.get("Content-Disposition") || "";
  const m = /filename\*=UTF-8''([^;]+)/.exec(cd);
  return m ? decodeURIComponent(m[1]) : "";
}

function downloadBlob(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 0);
}

function effectiveCols(t) {
  if (!S.yearOnly) return Array.from(S.colSel).sort((a, b) => a - b);
  return t.columns.map((c, i) => i).filter((i) => String(t.columns[i].name).includes(S.yearOnly));
}

async function exportSelected() {
  const tables = (S.snap && S.snap.tables) || [];
  if (!tables.length) return;
  if (!S.rowSel || !S.rowSel.size || !S.colSel.size) return toast("先勾选行和列", true);
  const t = tables[S.tableIdx] || tables[0];
  const cols = effectiveCols(t);
  $("btnExportSel").disabled = true;
  try {
    const r = await fetch("/api/export-tables", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        indices: [S.tableIdx],
        rows: Array.from(S.rowSel).sort((a, b) => a - b),
        cols,
      }),
    });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      throw new Error(j.error || "导出失败");
    }
    const name = filenameFrom(r) || "选中的数据.xlsx";
    downloadBlob(await r.blob(), name);
    toast("已导出：" + name);
  } catch (e) {
    toast(e.message, true);
  } finally {
    $("btnExportSel").disabled = false;
  }
}

/* ---------------- 查看目标表 ---------------- */

const VIEW = { kind: null, name: "", page: 1, pages: 1 };

async function openTemplate() {
  VIEW.kind = "template";
  $("viewerTitle").textContent = "目标表";
  $("viewerBody").innerHTML = '<div class="empty-hint">读取中…</div>';
  $("viewer").hidden = false;
  try {
    const j = await apiGet("/api/template-preview");
    if (!j.ok) throw new Error(j.error || "读取失败");
    VIEW.sheets = j.sheets;
    VIEW.sheet = j.active || (j.sheets[0] && j.sheets[0].name);
    $("viewerTitle").textContent = "目标表：" + j.file;
    renderTemplateSheet();
  } catch (e) {
    $("viewerBody").innerHTML = `<div class="empty-hint big"><p>${esc(e.message)}</p></div>`;
  }
}

function renderTemplateSheet() {
  const sheets = VIEW.sheets || [];
  const sheet = sheets.find((s) => s.name === VIEW.sheet) || sheets[0];
  if (!sheet) return;
  const tabs = sheets.map((s) =>
    `<button data-s="${esc(s.name)}" class="${s.name === sheet.name ? "on" : ""}">${esc(s.name)}</button>`).join("");
  const body = sheet.rows.map((row, ri) => {
    const cells = row.map((v) => {
      const isNum = typeof v === "number";
      // 年份不要变成 2,018
      const txt = isNum && Number.isInteger(v) && v >= 1900 && v <= 2100 ? String(v) : (isNum ? fmt(v) : v);
      return `<td class="${isNum ? "num" : ""}">${esc(txt)}</td>`;
    }).join("");
    return `<tr><th>${ri + 1}</th>${cells}</tr>`;
  }).join("");
  const head = `<tr><th></th>${sheet.rows[0].map((_, ci) =>
    `<th>${String.fromCharCode(65 + (ci % 26))}</th>`).join("")}</tr>`;

  $("viewerBody").innerHTML = `
    <div class="sheet-tabs">${tabs}<span style="margin-left:auto;color:#9aa1ac;font-size:11px">
      ${sheet.maxRow} 行 × ${sheet.maxCol} 列${sheet.truncated ? "（只显示前一部分）" : ""}</span></div>
    <div style="padding:10px"><table class="grid">${head}<tbody>${body}</tbody></table></div>`;
  $("viewerBody").querySelector(".sheet-tabs").onclick = (e) => {
    const b = e.target.closest("button[data-s]");
    if (!b) return;
    VIEW.sheet = b.dataset.s;
    renderTemplateSheet();
  };
}

function closeViewer() {
  $("viewer").hidden = true;
  $("viewerBody").innerHTML = "";
}

/* ---------------- 批量写入：多张表 → 一个工作簿 ---------------- */

/** 用工作表名猜源表的哪一列：'15_X9_老年抚养系数' ↔ 列名 '老年抚养系数' */
function guessColumn(t, sheetName) {
  const core = String(sheetName || "").replace(/[A-Za-z0-9_\s]/g, "");
  if (!core) return 0;
  let best = 0, bestScore = 0, bestHit = 0;
  (t.columns || []).forEach((c, i) => {
    const name = String(c.name || "").replace(/[0-9\s]/g, "");
    const chars = new Set(name);
    if (chars.size < 2) return;
    let hit = 0;
    for (const ch of chars) if (core.includes(ch)) hit++;
    const score = hit / chars.size;
    // 同分时取命中字数更多的（老年抚养系数 胜过 老年系数）
    if (score > bestScore + 1e-9 || (Math.abs(score - bestScore) < 1e-9 && hit > bestHit)) {
      best = i; bestScore = score; bestHit = hit;
    }
  });
  return bestScore >= 0.6 ? best : 0;
}

/** 源表自己的年份：从列名里抠，抠不到就用标题里的年份 */
function tableYears(t) {
  const ys = [];
  (t.columns || []).forEach((c) => {
    const m = /(19|20)\d{2}/.exec(String(c.name || ""));
    if (m && !ys.includes(Number(m[0]))) ys.push(Number(m[0]));
  });
  if (!ys.length && t.year) ys.push(Number(t.year));
  return ys.sort((a, b) => a - b);
}

function fmtYears(ys) {
  if (!ys.length) return "";
  if (ys.length <= 3) return ys.join("/");
  return `${ys[0]}–${ys[ys.length - 1]}`;
}

/** 目标工作簿里每张表有哪些年份（从预览里扫 4 位数字） */
let SHEET_YEARS = {};

function yearsFromPreview(preview) {
  const out = {};
  (preview.sheets || []).forEach((sh) => {
    const ys = new Set();
    (sh.rows || []).slice(0, 12).forEach((row) => {
      (row || []).forEach((v) => {
        const n = Number(v);
        if (Number.isInteger(n) && n >= 1900 && n <= 2100) ys.add(n);
        else {
          const m = /^(19|20)\d{2}$/.exec(String(v ?? "").trim());
          if (m) ys.add(Number(m[0]));
        }
      });
    });
    out[sh.name] = Array.from(ys).sort();
  });
  return out;
}

function yearOptions(sheetName, current, own) {
  const ys = SHEET_YEARS[sheetName] || [];
  const ownYears = own || [];
  const label = ownYears.length
    ? `按表内年份（${fmtYears(ownYears)}）`
    : "按表内年份";
  let out = `<option value="">${label}</option>`;
  const all = Array.from(new Set([...ys, ...ownYears])).sort((a, b) => a - b);
  out += all.map((y) => {
    const inSheet = ys.includes(y);
    const tag = inSheet ? "" : "（目标表无此年）";
    return `<option value="${y}"${String(current) === String(y) ? " selected" : ""}>${y}${tag}</option>`;
  }).join("");
  return out;
}

async function openBatch() {
  const tables = (S.snap && S.snap.tables) || [];
  if (!tables.length) return toast("还没有还原出表格", true);
  const tpl = (S.snap.files || []).find((f) => f.role === "template");
  if (!tpl) return toast("先把目标 Excel 拖进「② 目标表」", true);

  $("batchModal").hidden = false;
  $("batchList").innerHTML = '<div class="empty-hint">读取工作表…</div>';
  let names = [];
  try {
    const prev = await apiGet("/api/template-preview");
    if (!prev.ok) throw new Error(prev.error || "读取目标表失败");
    names = prev.sheets.map((s) => s.name);
    SHEET_YEARS = yearsFromPreview(prev);
    SHEETS_CACHE = { file: tpl.name, sheets: names };
  } catch (e) {
    $("batchList").innerHTML = `<div class="empty-hint">${esc(e.message)}</div>`;
    return;
  }

  $("batchList").innerHTML = "";
  tables.forEach((t, i) => {
    const guess = guessSheet(names, t.title);
    const sheet0 = guess || "";
    const gc = guessColumn(t, sheet0);
    const colOpts = t.columns
      .map((c, k) => `<option value="${k}"${k === gc ? " selected" : ""}>${esc(c.name)}${c.unit ? "（" + esc(c.unit) + "）" : ""}</option>`)
      .join("");
    const el = document.createElement("div");
    el.className = "batch-row";
    const opts = (guess ? "" : '<option value="">（未匹配，请选择）</option>') +
      names.map((n) => `<option value="${esc(n)}"${n === guess ? " selected" : ""}>${esc(n)}</option>`).join("");
    el.innerHTML = `
      <input type="checkbox" data-i="${i}" checked>
      <div class="bt">
        <b title="${esc(t.title)}">${esc(t.title)}</b>
        <span>${t.year ? t.year + " 年 · " : ""}${t.rows.length} 行 × ${t.columns.length} 列</span>
      </div>
      <div class="bpick">
        <select class="b-year" title="写进目标表的哪一年；默认＝按这张表自己的年份">${yearOptions(sheet0, t.year, tableYears(t))}</select>
        <select class="b-col" title="用这张表的哪一列"${t.columns.length > 1 ? "" : " hidden"}>${colOpts}</select>
        <select class="b-sheet" data-sheet="${i}">${opts}</select>
      </div>`;
    const cb = el.querySelector("input[type=checkbox]");
    cb.onchange = () => el.classList.toggle("off", !cb.checked);
    const sheetSel = el.querySelector(".b-sheet");
    const yearSel = el.querySelector(".b-year");
    const colSel2 = el.querySelector(".b-col");
    if (colSel2) colSel2.disabled = !yearSel.value;   // 没指定年份时“用哪一列”没意义
    yearSel.onchange = () => {
      if (colSel2) colSel2.disabled = !yearSel.value;
    };
    sheetSel.onchange = () => {
      yearSel.innerHTML = yearOptions(sheetSel.value, yearSel.value, tableYears(t));
      if (colSel2) {
        colSel2.disabled = !yearSel.value;
        colSel2.value = String(guessColumn(t, sheetSel.value));
      }
      updateBatchHint();
    };
    $("batchList").appendChild(el);
  });
  updateBatchHint();
}

function updateBatchHint() {
  const rows = Array.from($("batchList").querySelectorAll(".batch-row"));
  const on = rows.filter((r) => r.querySelector("input[type=checkbox]").checked);
  const sheets = on.map((r) => r.querySelector(".b-sheet").value).filter(Boolean);
  const missing = on.length - sheets.length;
  const dup = sheets.filter((s, i) => sheets.indexOf(s) !== i);
  let msg = "";
  if (missing) msg = `有 ${missing} 张表还没选工作表`;
  else if (dup.length) msg = `注意：多张表指向同一张工作表（${[...new Set(dup)].join("、")}）`;
  $("batchHint").textContent = msg;
  $("batchGo").disabled = on.length === 0;
}

function collectBatchItems() {
  const rows = Array.from($("batchList").querySelectorAll(".batch-row"));
  const items = [];
  let missing = 0;
  rows.forEach((r) => {
    const cb = r.querySelector("input[type=checkbox]");
    if (!cb.checked) return;
    const sel = r.querySelector(".b-sheet");
    if (!sel.value) { missing++; return; }
    const idx = Number(sel.dataset.sheet);
    const keep = selFor(idx);
    const yr = r.querySelector(".b-year").value;
    const cl = r.querySelector(".b-col");
    const item = { tableIdx: idx, sheet: sel.value, rows: keep.rows, cols: keep.cols, title: r.querySelector(".bt b").textContent };
    if (yr) {
      item.year = Number(yr);
      item.cols = null;
      item.col = cl ? Number(cl.value) : 0;
    }
    items.push(item);
  });
  return { items, missing };
}

async function previewBatch() {
  const { items, missing } = collectBatchItems();
  $("batchResult").hidden = false;
  if (missing) {
    $("batchResult").innerHTML =
      `<div class="br-head bad">还有 ${missing} 张表没选目标工作表 —— 选好之后再点「预演」</div>`;
    return;
  }
  if (!items.length) {
    $("batchResult").innerHTML = '<div class="br-head bad">没有勾选任何表</div>';
    return;
  }
  $("batchDry").disabled = true;
  $("batchResult").hidden = false;
  $("batchResult").innerHTML = '<div class="empty-hint">预演中…</div>';
  try {
    const j = await fetch("/api/write-batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items, overwrite: $("batchOverwrite").checked, dry: true }),
    }).then((r) => r.json());
    if (!j.ok) throw new Error(j.error || "预演失败");
    const rep = j.report;
    const rows = (rep.details || []).map((d) => {
      const bad = d.written === 0;
      const yrs = d.yearOverride
        ? `年份 ${d.yearOverride}`
        : (d.yearsUsed && d.yearsUsed.length
          ? `年份 ${d.yearsUsed.join("/")}`
          : (d.sourceYears && d.sourceYears.length ? `表内年份 ${d.sourceYears.join("/")}` : ""));
      return `<div class="br-row ${bad ? "bad" : ""}">
        <b>${esc(d.title)}</b>
        <span class="br-sheet">→ ${esc(d.sheet)}</span>
        <span class="br-num">写入 ${d.written} 格${d.kept ? ` · 已有 ${d.kept} 格` : ""}${yrs ? " · " + yrs : ""}</span>
        ${d.reason ? `<span class="br-why">${esc(d.reason)}</span>` : ""}
      </div>`;
    }).join("");
    const errs = (rep.errors || []).map((e) =>
      `<div class="br-row bad"><b>${esc(e.title)}</b><span class="br-why">${esc(e.error)}</span></div>`).join("");
    $("batchResult").innerHTML =
      `<div class="br-head">预演结果：共 ${rep.sheets} 张表，会写 ${rep.written} 格，已有 ${rep.kept} 格（不会动）</div>` +
      rows + errs;
  } catch (e) {
    $("batchResult").innerHTML = `<div class="empty-hint">${esc(e.message)}</div>`;
  } finally {
    $("batchDry").disabled = false;
  }
}

async function doBatchWrite() {
  const { items, missing } = collectBatchItems();
  if (missing) return toast(`有 ${missing} 张表还没选目标工作表`, true);
  if (!items.length) return toast("没有勾选任何表", true);

  $("batchGo").disabled = true;
  try {
    const r = await fetch("/api/write-batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items, overwrite: $("batchOverwrite").checked }),
    });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      throw new Error(j.error || "写入失败");
    }
    const name = filenameFrom(r) || "批量写入.xlsx";
    downloadBlob(await r.blob(), name);
    $("batchModal").hidden = true;
    let msg = `已写入 ${items.length} 张表并下载：${name}`;
    const rep = r.headers.get("X-Write-Report");
    if (rep) {
      try {
        const j = JSON.parse(decodeURIComponent(rep));
        msg = `写入 ${j.sheets} 张表（${j.written} 格，原有 ${j.kept} 格保留）→ ${name}`;
        if (j.errors && j.errors.length) msg += ` · ${j.errors.length} 张失败`;
      } catch (_e) { /* 忽略 */ }
    }
    toast(msg);
  } catch (e) {
    toast(e.message, true);
  } finally {
    $("batchGo").disabled = false;
  }
}

/* ---------------- 写入目标 Excel ---------------- */

let SHEETS_CACHE = { file: "", sheets: [] };

async function loadSheets() {
  const tpl = (S.snap.files || []).find((f) => f.role === "template");
  if (!tpl) return [];
  if (SHEETS_CACHE.file === tpl.name && SHEETS_CACHE.sheets.length) return SHEETS_CACHE.sheets;
  const j = await apiGet("/api/template-preview");
  if (!j.ok) throw new Error(j.error || "读取目标表失败");
  SHEETS_CACHE = { file: tpl.name, sheets: j.sheets.map((s) => s.name) };
  SHEET_YEARS = yearsFromPreview(j);   // 每张表有哪些年份
  return SHEETS_CACHE.sheets;
}

async function openWritePop() {
  const tables = (S.snap && S.snap.tables) || [];
  if (!tables.length) return toast("还没有还原出表格", true);
  const hasTpl = !!(S.snap.files || []).some((f) => f.role === "template");
  if (!hasTpl) return toast("先把要写入的 Excel 拖到左边（它会自动标成「目标表」）", true);
  if (!S.rowSel || !S.rowSel.size) return toast("先勾选要写入的数据", true);

  const t = tables[S.tableIdx] || tables[0];
  $("wpInfo").innerHTML = `将写入：<b>${esc(t.title)}</b><br>已选 ${S.rowSel.size} 行 × ${S.colSel.size} 列`;
  $("wpCell").value = "A1";
  $("writePop").hidden = false;

  const pop = $("writePop");
  const r = $("btnWrite").getBoundingClientRect();
  pop.style.left = Math.max(12, Math.min(r.left - 240, window.innerWidth - pop.offsetWidth - 12)) + "px";
  pop.style.top = Math.max(12, r.top - pop.offsetHeight - 10) + "px";

  const sel = $("wpSheetSel");
  sel.innerHTML = '<option>读取工作表…</option>';
  const colSel = $("wpCol");
  colSel.innerHTML = (t.columns || [])
    .map((c, k) => `<option value="${k}">${esc(c.name)}${c.unit ? "（" + esc(c.unit) + "）" : ""}</option>`)
    .join("");
  try {
    const names = await loadSheets();
    sel.innerHTML = names.map((n) => `<option>${esc(n)}</option>`).join("");
    const guess = guessSheet(names, t.title);
    if (S.lastSheet && names.includes(S.lastSheet)) sel.value = S.lastSheet;
    else if (guess) sel.value = guess;
    $("wpYear").innerHTML = yearOptions(sel.value, t.year, tableYears(t));
  } catch (e) {
    sel.innerHTML = `<option>${esc(e.message)}</option>`;
  }
  sel.onchange = () => {
    $("wpYear").innerHTML = yearOptions(sel.value, $("wpYear").value, tableYears(t));
  };
  $("wpYear").onchange = () => {
    // 指定了年份时，“用哪一列”才有意义
    $("wpCol").disabled = !$("wpYear").value;
  };
  $("wpCol").disabled = true;
}

/** 用表名猜该写哪张工作表：'05_R1_城镇居民收入' ←→ '8-16 各市城镇居民人均可支配收入' */
function guessSheet(names, title) {
  const t = String(title || "").replace(/[0-9\-\s\.]/g, "");
  let best = null, bestScore = 0, bestHit = 0;
  for (const n of names) {
    if (/^0[123]_/.test(n)) continue;             // 说明/清单/字段表不参与
    const core = n.replace(/[A-Za-z0-9_\s]/g, "");  // 去掉编号和字母
    const chars = new Set(core);
    if (chars.size < 3) continue;
    let hit = 0;
    for (const ch of chars) if (t.includes(ch)) hit++;
    const score = hit / chars.size;
    if (score > bestScore) { best = n; bestScore = score; bestHit = hit; }
  }
  return bestScore >= 0.6 && bestHit >= 3 ? best : null;
}

async function doWriteBlock() {
  const tables = (S.snap && S.snap.tables) || [];
  if (!tables.length) return;
  const smart = $("wpSmart").checked;
  const t0 = tables[S.tableIdx] || tables[0];
  const payload = {
    tableIdx: S.tableIdx,
    rows: Array.from(S.rowSel).sort((a, b) => a - b),
    cols: effectiveCols(t0),
    sheet: $("wpSheetSel").value,
    overwrite: $("wpOverwrite").checked,
  };
  if (!payload.sheet || payload.sheet.startsWith("读取")) return toast("先选工作表", true);
  if (!smart) {
    payload.cell = $("wpCell").value.trim() || "A1";
    payload.header = true;
  } else if ($("wpYear").value) {
    // 指定年份：整表往目标年份那一列写，用“用哪一列”选中的源列
    payload.year = Number($("wpYear").value);
    payload.col = Number($("wpCol").value || 0);
    payload.cols = null;
  }
  $("wpGo").disabled = true;
  try {
    const r = await fetch(smart ? "/api/write-smart" : "/api/write-block", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      throw new Error(j.error || "写入失败");
    }
    const name = filenameFrom(r) || "已写入.xlsx";
    downloadBlob(await r.blob(), name);
    S.lastSheet = payload.sheet;
    $("writePop").hidden = true;

    let msg = "已写入并下载：" + name;
    const rep = r.headers.get("X-Write-Report");
    if (rep) {
      try {
        const j = JSON.parse(decodeURIComponent(rep));
        const bits = [`写入 ${j.written} 格`];
        if (j.kept) bits.push(`原有 ${j.kept} 格保留`);
        if (j.yearsUsed && j.yearsUsed.length) bits.push("年份 " + j.yearsUsed.join("/"));
        if (j.yearsNotInTemplate && j.yearsNotInTemplate.length) {
          bits.push(`模板里没有这些年份：${j.yearsNotInTemplate.join("/")}`);
        }
        if (j.unmatched && j.unmatched.length) bits.push(`没对上：${j.unmatched.join("、")}`);
        msg = bits.join(" · ");
      } catch (_e) { /* 忽略 */ }
    }
    toast(msg);
  } catch (e) {
    toast(e.message, true);
  } finally {
    $("wpGo").disabled = false;
  }
}

/* ---------------- 检查器 ---------------- */

const STATUS_TEXT = {
  filled: "自动填入", converted: "自动填入（换过单位）", kept: "模板原有值",
  missing: "未找到", conflict: "来源冲突", skipped: "未勾选",
  extra: "附加（不在目标表里）", manual: "手工填写", manual_empty: "手工留空",
};

function findCell(id) {
  if (!S.table) return null;
  for (const r of S.table.rows || []) {
    for (const c of r.cells || []) {
      if (c.id === id) return { row: r, cell: c };
    }
  }
  return null;
}

function openPop(td) {
  const id = td.dataset.id;
  if (!id) return;
  S.inspectId = id;
  const pop = $("pop");
  pop.hidden = false;
  refreshPop();
  const rect = td.getBoundingClientRect();
  const w = pop.offsetWidth || 334;
  const h = pop.offsetHeight || 240;
  let left = Math.min(Math.max(12, rect.left), window.innerWidth - w - 12);
  let top = rect.bottom + 6;
  if (top + h > window.innerHeight - 12) top = Math.max(12, rect.top - h - 6);
  pop.style.left = left + "px";
  pop.style.top = top + "px";
}

function closePop() {
  S.inspectId = null;
  $("pop").hidden = true;
}

function refreshPop() {
  const found = findCell(S.inspectId);
  if (!found) return closePop();
  const { row, cell } = found;
  $("popTitle").textContent = `${row.label} · ${cell.year}`;
  $("popCur").innerHTML =
    `当前：<b>${cell.value == null ? "—" : esc(fmt(cell.value))}</b>${row.unit ? " " + esc(row.unit) : ""}` +
    ` · ${esc(STATUS_TEXT[cell.status] || cell.status)}` +
    (cell.note ? `<br><span style="color:#9aa1ac">${esc(cell.note)}</span>` : "");

  const cands = cell.candidates || [];
  $("popCands").innerHTML = cands.length
    ? cands.map((c, i) => {
      const same = cell.value != null && Math.abs((c.value || 0) - cell.value) < 1e-9;
      return `<div class="cand ${same ? "on" : ""}">
        <span class="v">${esc(fmt(c.value))}<small style="color:#9aa1ac"> ${esc(c.unit || "")}</small></span>
        <span class="s" title="${esc(c.label)}">${esc(c.source)}${c.page ? " p" + c.page : ""}${c.table ? " · " + esc(c.table) : ""}</span>
        <button class="btn tiny" data-use="${i}">采用</button>
      </div>`;
    }).join("")
    : '<div class="cand"><span class="s">年鉴里没有这一格的数据，可以手工补</span></div>';

  $("popCands").onclick = (e) => {
    const b = e.target.closest("button[data-use]");
    if (!b) return;
    setOverride(S.inspectId, cands[Number(b.dataset.use)].value);
  };
  $("popInput").value = cell.manual && cell.value != null ? String(cell.value) : "";
}

function setOverride(id, value) {
  S.overrides[id] = value === null ? null : Number(value);
  rebuild();
}


function syncModeSeg() {
  Array.from($("modeSeg").children).forEach((b) =>
    b.classList.toggle("on", b.dataset.m === S.mode));
}

async function exportTables() {
  $("btnExport").disabled = true;
  try {
    const r = await fetch("/api/export-tables", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      throw new Error(j.error || "导出失败");
    }
    const cd = r.headers.get("Content-Disposition") || "";
    const m = /filename\*=UTF-8''([^;]+)/.exec(cd);
    const name = m ? decodeURIComponent(m[1]) : "还原表格.xlsx";
    const blob = await r.blob();
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 0);
    toast("已导出：" + name);
  } catch (e) {
    toast(e.message, true);
  } finally {
    $("btnExport").disabled = false;
  }
}

/* ---------------- 事件绑定 ---------------- */

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function bindDropZone(zoneId, inputId, pickId, role) {
  const zone = $(zoneId);
  const input = $(inputId);
  $(pickId).onclick = (e) => { e.stopPropagation(); input.click(); };
  zone.onclick = () => input.click();
  input.onchange = () => { uploadFiles(input.files, role); input.value = ""; };
  ["dragenter", "dragover"].forEach((ev) =>
    zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) =>
    zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.remove("over"); }));
  zone.addEventListener("drop", (e) => {
    if (e.dataTransfer && e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files, role);
  });
}

function bind() {
  bindDropZone("dropSrc", "fileInputSrc", "btnPickSrc", "source");
  bindDropZone("dropTpl", "fileInputTpl", "btnPickTpl", "template");
  // 整页都可以拖，避免拖偏了浏览器直接打开 PDF
  ["dragover", "drop"].forEach((ev) =>
    window.addEventListener(ev, (e) => e.preventDefault()));

  $("modeSeg").onclick = (e) => {
    const b = e.target.closest("button[data-m]");
    if (!b) return;
    S.mode = b.dataset.m;
    syncModeSeg();
    renderIndicators();
    rebuild();
  };
  $("btnReanalyze").onclick = () => doAnalyze();
  $("btnClearSrc").onclick = async () => {
    const files = (S.snap && S.snap.files) || [];
    const n = files.filter((f) => f.role !== "template").length;
    if (!n) return;
    if (!confirm(`清空 ${n} 个数据源？\n\n· 目标表会保留\n· 文件只是从列表移除（进 work/_trash，可找回）`)) return;
    try {
      const j = await fetch("/api/clear", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role: "source" }),
      }).then((r) => r.json());
      if (!j.ok) throw new Error(j.error || "清空失败");
      S.snap = j;
      S.selByTable = {};
      S.tableIdx = 0;
      S.rowSel = S.colSel = null;
      S.yearOnly = null;
      renderHead();
      renderFiles();
      renderTemplate();
      renderIndicators();
      await rebuild();
      toast(`已清空 ${j.cleared ?? n} 个数据源，可以拖新的进来了`);
    } catch (e) {
      toast(e.message, true);
    }
  };
  $("chkMerge").onchange = async (e) => {
    const on = e.target.checked;
    try {
      const snap = await fetch("/api/toggle-merge", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ on }),
      }).then((r) => r.json());
      if (!snap.ok) throw new Error(snap.error || "切换失败");
      S.snap = snap;
      S.selByTable = {};
      S.tableIdx = 0;
      const mg = snap.merge || { groups: [] };
      $("mergeCount").textContent = (mg.groups || []).length;
      $("mergeCount").classList.toggle("zero", !(mg.groups || []).length);
      renderTableCards();
      renderFiles();
      toast(on ? `跨年合并已开启（${(mg.groups || []).length} 组）` : "跨年合并已关闭");
    } catch (err) {
      toast(err.message, true);
      e.target.checked = !on;
    }
  };
  $("btnExport").onclick = doExport;
  $("btnExportSel").onclick = exportSelected;
  $("btnWrite").onclick = () => openWritePop();
  $("btnBatch").onclick = openBatch;
  $("batchClose").onclick = () => { $("batchModal").hidden = true; };
  $("batchCancel").onclick = () => { $("batchModal").hidden = true; };
  $("batchGo").onclick = doBatchWrite;
  $("batchDry").onclick = previewBatch;
  $("batchList").addEventListener("change", updateBatchHint);
  $("wpClose").onclick = () => { $("writePop").hidden = true; };
  $("wpCancel").onclick = () => { $("writePop").hidden = true; };
  $("wpGo").onclick = doWriteBlock;
  $("wpSmart").onchange = () => {
    $("wpCellRow").style.display = $("wpSmart").checked ? "none" : "";
  };
  $("viewerClose").onclick = closeViewer;
  $("viewer").onclick = (e) => { if (e.target.id === "viewer") closeViewer(); };
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("viewer").hidden) closeViewer();
  });

  // 点表格里的格子 → 打开检查器
  $("tableWrap").addEventListener("click", (e) => {
    const td = e.target.closest("td[data-id]");
    if (td) openPop(td);
  });
  $("popClose").onclick = closePop;
  $("popApply").onclick = () => {
    const raw = ($("popInput").value || "").trim().replace(/,/g, "");
    if (!raw) return toast("先输入一个数值", true);
    const v = Number(raw);
    if (!isFinite(v)) return toast("这不是数字：" + raw, true);
    setOverride(S.inspectId, v);
  };
  $("popClear").onclick = () => setOverride(S.inspectId, null);
  $("popReset").onclick = () => {
    delete S.overrides[S.inspectId];
    rebuild();
  };
  $("popInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") $("popApply").click();
    if (e.key === "Escape") closePop();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && S.inspectId) closePop();
  });
  document.addEventListener("mousedown", (e) => {
    if (!S.inspectId) return;
    if (e.target.closest("#pop") || e.target.closest("td[data-id]")) return;
    closePop();
  });
  window.addEventListener("resize", () => { if (S.inspectId) closePop(); });
  $("btnClear").onclick = async () => {
    if (!confirm("清空所有文件并重新开始？")) return;
    await apiPost("/api/clear");
    S.selected = new Set();
    S.snap = null;
    await loadSnapshot(true);
  };

  $("search").oninput = (e) => { S.search = e.target.value; renderIndicators(); };
  $("filterSeg").onclick = (e) => {
    const b = e.target.closest("button[data-f]");
    if (!b) return;
    S.filter = b.dataset.f;
    Array.from($("filterSeg").children).forEach((x) => x.classList.toggle("on", x === b));
    renderIndicators();
  };
  $("btnSelMatched").onclick = () => {
    (S.snap.indicators || []).forEach((i) => { if (i.matchRow) S.selected.add(i.key); });
    renderIndicators();
    scheduleBuild();
  };
  $("btnSelNone").onclick = () => {
    S.selected.clear();
    S.userCleared = true;
    renderIndicators();
    scheduleBuild();
  };

  ["yearFrom", "yearTo"].forEach((id) => {
    $(id).onchange = () => {
      const a = parseInt($("yearFrom").value, 10);
      const b = parseInt($("yearTo").value, 10);
      S.yearFrom = isNaN(a) ? null : a;
      S.yearTo = isNaN(b) ? null : b;
      scheduleBuild();
    };
  });

  // 汇总表高度可拖动
  const split = $("splitter");
  let drag = false;
  split.addEventListener("mousedown", () => { drag = true; document.body.style.userSelect = "none"; });
  window.addEventListener("mousemove", (e) => {
    if (!drag) return;
    const h = Math.min(Math.max(window.innerHeight - e.clientY, 160), window.innerHeight - 260);
    document.getElementById("app").style.setProperty("--bottom", h + "px");
  });
  window.addEventListener("mouseup", () => { drag = false; document.body.style.userSelect = ""; });
}

bind();
loadSnapshot(false).catch(() => {});
