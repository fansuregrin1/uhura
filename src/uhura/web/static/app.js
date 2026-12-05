/* uhura Web UI 前端逻辑 */

const state = {
  jobs: new Map(),        // job_id -> job
  activeJobId: null,
  consoleJobId: null,
  consoleEpisode: null,
  consoleSeen: new Set(),
  browsePath: null,
  browseParent: null,
  browseTarget: "dir",    // 浏览结果写回哪个输入框
  browseMode: "dir",      // dir = 选目录；file = 选单个视频文件
  pickedFiles: [],        // 文件模式下选中的文件
  dirVideos: [],          // 当前目录里的视频（用于多选）
  options: null,          // /api/options 返回的候选项与默认值
};

// 选项字段：id → 选项键
const OPTION_FIELDS = {
  "opt-asr-backend": "asr_backend",
  "opt-asr-model": "asr_model",
  "opt-language": "language",
  "opt-glossary": "glossary",
  "opt-translator-backend": "translator_backend",
  "opt-translator-model": "translator_model",
  "opt-target": "target",
  "opt-batch-size": "batch_size",
  "opt-srt": "render_srt",
  "opt-ass": "render_ass",
  "opt-force": "force",
};

// ---------- 工具 ----------

const $ = (sel) => document.querySelector(sel);

function fmtTime(sec) {
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  const ms = Math.round((sec % 1) * 1000);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` +
         `.${String(ms).padStart(3, "0")}`;
}

function fmtSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(0)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(0)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}

const STAGE_LABEL = {
  idle: "等待",
  asr: "转写",
  fixes: "修正",
  translate: "翻译",
  render: "渲染",
  done: "完成",
  skip: "跳过",
  failed: "失败",
};

const STATUS_LABEL = {
  pending: "等待",
  running: "运行中",
  done: "完成",
  failed: "失败",
  cancelled: "已取消",
};

async function api(path, options = {}) {
  const res = await fetch(path, {
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || res.statusText);
  }
  return res.json();
}

// ---------- 渲染：任务列表 ----------

function renderJobList() {
  const ul = $("#job-list");
  ul.innerHTML = "";
  const jobs = [...state.jobs.values()]
    .sort((a, b) => (b.created_at || 0) - (a.created_at || 0));

  for (const job of jobs) {
    const li = document.createElement("li");
    li.className = "job-item" +
      (job.id === state.activeJobId ? " active" : "");
    const dirName = job.directory.split("/").filter(Boolean).pop() || "/";
    li.innerHTML = `
      <div class="job-item-name"></div>
      <div class="job-item-meta">${
        job.total > 0 ? `${job.done}/${job.total} · ` : ""
      }${STATUS_LABEL[job.status] || job.status}</div>
    `;
    li.querySelector(".job-item-name").textContent = dirName;
    li.onclick = () => selectJob(job.id);
    ul.appendChild(li);
  }

  $("#job-empty").classList.toggle("hidden", jobs.length > 0);
}

// ---------- 渲染：任务详情 ----------

function renderJobDetail() {
  const job = state.jobs.get(state.activeJobId);
  if (!job) {
    $("#job-detail").classList.add("hidden");
    return;
  }
  $("#job-detail").classList.remove("hidden");

  const dirName = job.directory.split("/").filter(Boolean).pop() || "/";
  $("#job-title").textContent = dirName;

  const stageCount = {};
  for (const ep of job.episodes) {
    stageCount[ep.status] = (stageCount[ep.status] || 0) + 1;
  }
  const parts = Object.entries(stageCount)
    .map(([k, v]) => `${STATUS_LABEL[k] || k} ${v}`)
    .join(" · ");
  $("#job-meta").textContent =
    `${job.directory} → ${job.out_dir} · ${parts}`;

  // 本任务实际使用的选项
  const opt = job.options || {};
  const bits = [];
  if (opt.asr_backend) bits.push(`ASR ${opt.asr_backend}`);
  if (opt.asr_model) bits.push(`模型 ${opt.asr_model}`);
  if (opt.language) bits.push(`语言 ${opt.language}`);
  if (opt.translator_backend) bits.push(`翻译 ${opt.translator_backend}`);
  if (opt.translator_model) bits.push(`翻译模型 ${opt.translator_model}`);
  if (opt.target) bits.push(`目标 ${opt.target}`);
  if (opt.glossary !== undefined) {
    bits.push(`术语表 ${opt.glossary || "不使用"}`);
  }
  if (opt.batch_size) bits.push(`批量 ${opt.batch_size}`);
  if (opt.render_srt === false) bits.push("不出 SRT");
  if (opt.render_ass === false) bits.push("不出 ASS");
  if (opt.force) bits.push("强制重做");
  $("#job-options").textContent = bits.length
    ? `选项：${bits.join(" · ")}`
    : "选项：沿用配置文件";

  const cancelBtn = $("#cancel-btn");
  cancelBtn.classList.toggle(
    "hidden",
    !["pending", "running"].includes(job.status),
  );

  const ul = $("#episode-list");
  ul.innerHTML = "";
  for (const ep of job.episodes) {
    const li = document.createElement("li");
    li.className = "episode";

    const pct = ep.percent || 0;
    const showBar = ep.status === "running";
    const stageText = showBar
      ? `${STAGE_LABEL[ep.stage] || ep.stage} ${pct}%`
      : (ep.error || "");

    li.innerHTML = `
      <span class="badge ${ep.status}"></span>
      <span class="episode-name"></span>
      ${showBar
        ? `<div class="progress"><div class="progress-bar" style="width:${pct}%"></div></div>`
        : ""}
      <span class="episode-stage"></span>
    `;
    li.querySelector(".badge").textContent =
      STATUS_LABEL[ep.status] || ep.status;
    const nameEl = li.querySelector(".episode-name");
    nameEl.textContent = ep.name;
    nameEl.title = ep.name;
    li.querySelector(".episode-stage").textContent = stageText;
    li.onclick = () => openConsole(job.id, ep.name);
    ul.appendChild(li);
  }
}

// ---------- 渲染：实时字幕 ----------

function openConsole(jobId, episode) {
  state.consoleJobId = jobId;
  state.consoleEpisode = episode;
  // 已渲染的字幕起点（按 start 去重，避免回放与实时重叠）
  state.consoleSeen = new Set();
  $("#console").classList.remove("hidden");
  $("#console-ep").textContent = episode;
  const body = $("#console-body");
  body.innerHTML = "";
  body.classList.add("loading");
  setConsoleStatus("加载中…");
  // 滚动到可见
  $("#console").scrollIntoView({ behavior: "smooth", block: "nearest" });
  loadSavedSegments(jobId, episode);
}

/** 打开一集时先回放数据库里已保存的字幕。 */
async function loadSavedSegments(jobId, episode) {
  try {
    const data = await api(
      `/api/jobs/${jobId}/episodes/${encodeURIComponent(episode)}/segments`,
    );
    // 用户可能已经切到别的一集
    if (state.consoleJobId !== jobId ||
        state.consoleEpisode !== episode) return;
    for (const s of data.segments) {
      appendSegment({ ...s, job_id: jobId, episode }, false);
    }
    const job = state.jobs.get(jobId);
    const ep = job && job.episodes.find((e) => e.name === episode);
    const running = ep && ep.status === "running";
    setConsoleStatus(
      data.segments.length === 0
        ? (running ? "等待字幕输出…" : "没有字幕记录")
        : (running ? "实时中" : "回放"),
    );
  } catch (err) {
    setConsoleStatus(`加载失败：${err.message}`);
  } finally {
    const body = $("#console-body");
    if (body) body.classList.remove("loading");
  }
}

function setConsoleStatus(text) {
  $("#console-status").textContent = text;
}

function appendSegment(data, animate = true) {
  if (data.job_id !== state.consoleJobId) return;
  if (data.episode !== state.consoleEpisode) return;

  const key = `${data.start}|${data.text}`;
  if (state.consoleSeen.has(key)) return;
  state.consoleSeen.add(key);

  const body = $("#console-body");
  body.classList.remove("loading");
  const line = document.createElement("div");
  line.className = animate ? "console-line new" : "console-line";
  line.innerHTML = `
    <span class="console-time">${fmtTime(data.start)}</span>
    <span class="console-text"></span>
  `;
  line.querySelector(".console-text").textContent = data.text;
  body.appendChild(line);

  // 自动滚到底
  const nearBottom =
    body.scrollHeight - body.scrollTop - body.clientHeight < 80;
  if (nearBottom) body.scrollTop = body.scrollHeight;
}

// ---------- 事件处理 ----------

function onEvent(type, data) {
  switch (type) {
    case "job":
      state.jobs.set(data.id, data);
      renderJobList();
      if (data.id === state.activeJobId) renderJobDetail();
      break;

    case "episode": {
      const job = state.jobs.get(data.job_id);
      if (!job) break;
      const idx = job.episodes.findIndex((e) => e.name === data.name);
      if (idx >= 0) job.episodes[idx] = data;
      renderJobList();
      if (data.job_id === state.activeJobId) renderJobDetail();
      break;
    }

    case "segment":
      appendSegment(data);
      break;
  }
}

// ---------- SSE ----------

let es = null;

function connectSSE() {
  if (es) es.close();
  es = new EventSource("/api/stream");

  es.onopen = () => {
    $("#conn-status").textContent = "已连接";
    $("#conn-status").className = "status online";
  };

  es.onerror = () => {
    $("#conn-status").textContent = "重连中…";
    $("#conn-status").className = "status offline";
  };

  es.onmessage = (e) => {
    try {
      const { type, data } = JSON.parse(e.data);
      onEvent(type, data);
    } catch (err) {
      console.error("解析事件失败", err);
    }
  };
}

// ---------- 选择任务 ----------

function selectJob(jobId) {
  state.activeJobId = jobId;
  renderJobList();
  renderJobDetail();
}

// ---------- 提交任务 ----------

async function submitJob() {
  const dir = $("#dir-input").value.trim();
  const out = $("#out-input").value.trim();
  const files = [...state.pickedFiles];

  if (!dir) {
    alert("请先选择视频目录或文件");
    return;
  }

  const btn = $("#submit-btn");
  const label = btn.querySelector(".btn-label");
  btn.disabled = true;
  label.textContent = "提交中…";
  try {
    // 选了具体文件时只处理这些；否则整个目录一起处理
    const payload = {
      directory: dir,
      out_dir: out,
      options: collectOptions(),
    };
    if (files.length > 0 && files[0].startsWith(dir)) {
      payload.files = files;
    }
    if (payload.options.force &&
        !confirm("强制重做会覆盖已生成的字幕，确定继续？")) {
      btn.disabled = false;
      label.textContent = "开始处理";
      return;
    }
    const job = await api("/api/jobs", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    if (files.length > 0) {
      state.pickedFiles = [];
      $("#dir-input").value = job.directory;
    }
    state.jobs.set(job.id, job);
    selectJob(job.id);
  } catch (err) {
    alert(`提交失败：${err.message}`);
  } finally {
    btn.disabled = false;
    label.textContent = "开始处理";
  }
}

// ---------- 取消任务 ----------

async function cancelJob() {
  const jobId = state.activeJobId;
  if (!jobId) return;
  if (!confirm("确定取消？当前集跑完后停止。")) return;
  try {
    await api(`/api/jobs/${jobId}/cancel`, { method: "POST" });
  } catch (err) {
    alert(`取消失败：${err.message}`);
  }
}

// ---------- 高级选项 ----------

/** 给 select 填选项；默认选中配置文件里的值。 */
function fillSelect(sel, values, fallback, current) {
  sel.innerHTML = "";
  const list = [...values];
  // 配置里的值不在候选里（比如自定义模型）也要能选中
  if (current && !list.includes(current)) list.unshift(current);
  for (const v of list) {
    const o = document.createElement("option");
    o.value = v;
    o.textContent = v;
    sel.appendChild(o);
  }
  sel.value = current || fallback || list[0] || "";
}

function fillDatalist(id, values) {
  const dl = $(`#${id}`);
  dl.innerHTML = "";
  for (const v of values) {
    const o = document.createElement("option");
    o.value = v;
    dl.appendChild(o);
  }
}

/** 用配置文件里的默认值填充高级选项表单。 */
function fillOptionsForm(opts) {
  const d = opts.defaults;
  fillSelect($("#opt-asr-backend"), opts.asr_backends,
    d.asr_backend, d.asr_backend);
  fillSelect($("#opt-translator-backend"), opts.translator_backends,
    d.translator_backend, d.translator_backend);
  // 术语表额外提供“不使用”这一项
  $("#opt-glossary").innerHTML = "";
  const none = document.createElement("option");
  none.value = "";
  none.textContent = "不使用术语表";
  $("#opt-glossary").appendChild(none);
  for (const g of opts.glossaries) {
    const o = document.createElement("option");
    o.value = g;
    o.textContent = g;
    $("#opt-glossary").appendChild(o);
  }
  $("#opt-glossary").value = d.glossary || "";

  $("#opt-asr-model").value = d.asr_model || "";
  $("#opt-language").value = d.language || "";
  $("#opt-translator-model").value = d.translator_model || "";
  $("#opt-target").value = d.target || "";
  $("#opt-batch-size").value = d.batch_size ?? "";
  $("#opt-srt").checked = !!d.render_srt;
  $("#opt-ass").checked = !!d.render_ass;
  $("#opt-force").checked = false;

  fillDatalist("dl-asr-models", opts.asr_models);
  fillDatalist("dl-languages", opts.languages);
  fillDatalist("dl-translator-models", opts.translator_models);
  fillDatalist("dl-targets", opts.targets);
  updateOptionSummary();
}

/** 读取表单，只返回与默认值不同的项。 */
function collectOptions() {
  if (!state.options) return {};
  const d = state.options.defaults;
  const out = {};
  const read = (id) => {
    const el = $(`#${id}`);
    return el.type === "checkbox" ? el.checked : el.value.trim();
  };
  for (const [id, key] of Object.entries(OPTION_FIELDS)) {
    const v = read(id);
    if (key === "batch_size") {
      const n = v === "" ? null : Number(v);
      if (n !== null && n !== d.batch_size) out.batch_size = n;
    } else if (key === "render_srt" || key === "render_ass") {
      if (v !== d[key]) out[key] = v;
    } else if (key === "force") {
      if (v) out.force = true;
    } else if (key === "glossary") {
      // 术语表空值有意义（不使用），需要显式传过去
      if (v !== (d.glossary || "")) out.glossary = v;
    } else if (v !== "" && v !== (d[key] || "")) {
      out[key] = v;
    }
  }
  return out;
}

/** 收起时显示一行当前配置概要。 */
function updateOptionSummary() {
  if (!state.options) return;
  const d = state.options.defaults;
  const v = (id, fallback) => {
    const el = $(`#${id}`);
    return el.value.trim() || fallback;
  };
  const parts = [
    `ASR ${v("opt-asr-model", d.asr_model)} / ${v("opt-language", d.language)}`,
    `翻译 ${v("opt-translator-model", d.translator_model)} → ` +
      `${v("opt-target", d.target)}`,
  ];
  const g = $("#opt-glossary").value;
  parts.push(`术语表 ${g || "不使用"}`);
  if (!$("#opt-ass").checked) parts.push("不出 ASS");
  if (!$("#opt-srt").checked) parts.push("不出 SRT");
  if ($("#opt-force").checked) parts.push("强制重做");
  $("#adv-summary").textContent = parts.join(" · ");
}

async function loadOptions() {
  try {
    state.options = await api("/api/options");
    fillOptionsForm(state.options);
  } catch (err) {
    $("#adv-summary").textContent = `选项加载失败：${err.message}`;
  }
}

// ---------- 目录浏览 ----------

/** 生成引用 sprite 的矢量图标。 */
function icon(id) {
  return `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">` +
         `<use href="#${id}"/></svg>`;
}

async function browse(path) {
  const dlg = $("#browse-dialog");
  if (!dlg.open) return;
  $("#browse-path").textContent = "加载中…";
  $("#browse-list").classList.add("loading");
  try {
    const data = await api(`/api/browse?path=${encodeURIComponent(path)}`);
    // 请求返回时对话框可能已关闭，避免无意义的重绘
    if (!dlg.open) return;
    state.browsePath = data.path;
    state.browseParent = data.parent;
    $("#browse-path").textContent = data.path;
    $("#browse-up").disabled = !data.parent;

    const ul = $("#browse-list");
    ul.classList.remove("loading");
    ul.innerHTML = "";

    if (data.parent) {
      const li = document.createElement("li");
      li.className = "browse-item parent";
      li.innerHTML = `${icon("i-up")}<span class="browse-item-name"></span>`;
      li.querySelector(".browse-item-name").textContent = "上一级";
      li.onclick = () => browse(data.parent);
      ul.appendChild(li);
    }

    for (const d of data.dirs) {
      const li = document.createElement("li");
      li.className = "browse-item dir";
      li.innerHTML =
        `${icon("i-folder")}<span class="browse-item-name"></span>`;
      li.querySelector(".browse-item-name").textContent = d.name;
      li.onclick = () => browse(d.path);
      ul.appendChild(li);
    }

    state.dirVideos = data.videos;
    for (const v of data.videos) {
      const li = document.createElement("li");
      li.className = "browse-item video";
      li.innerHTML = `
        ${icon("i-film")}
        <span class="browse-item-name"></span>
        <span class="browse-item-size">${fmtSize(v.size)}</span>
        <svg class="check" viewBox="0 0 24 24" aria-hidden="true"><use href="#i-check"/></svg>
      `;
      if (state.pickedFiles.includes(v.path)) li.classList.add("picked");
      li.dataset.name = v.name;
      li.querySelector(".browse-item-name").textContent = v.name;
      li.onclick = () => toggleVideo(v.path);
      ul.appendChild(li);
    }

    if (data.dirs.length === 0 && data.videos.length === 0) {
      const li = document.createElement("li");
      li.className = "browse-item empty";
      li.textContent = "（空目录）";
      ul.appendChild(li);
    }

    renderBrowseFooter();
    // 列表变化可能改变弹窗高度，重新校正位置
    adjustDialogBounds(dlg);
  } catch (err) {
    if (dlg.open) {
      $("#browse-list").classList.remove("loading");
      alert(`浏览失败：${err.message}`);
    }
  }
}

function toggleVideo(path) {
  const i = state.pickedFiles.indexOf(path);
  if (i >= 0) state.pickedFiles.splice(i, 1);
  else state.pickedFiles.push(path);
  // 只更新勾选状态，不重新请求目录
  document.querySelectorAll("#browse-list .browse-item.video")
    .forEach((li) => {
      const v = state.dirVideos.find(
        (x) => x.name === li.dataset.name
      );
      li.classList.toggle(
        "picked", !!v && state.pickedFiles.includes(v.path)
      );
    });
  renderBrowseFooter();
}

function renderBrowseFooter() {
  const sel = $("#browse-select");
  const info = $("#browse-selection");
  if (state.browseMode === "dir") {
    info.textContent = state.browsePath || "";
    sel.textContent = "选择此目录";
  } else {
    const n = state.pickedFiles.length;
    info.textContent = n === 0
      ? "点击视频文件选择（可多选）"
      : `已选 ${n} 个文件`;
    sel.textContent = n === 1 ? "处理此文件" : `处理选中的 ${n} 个文件`;
  }
  sel.disabled = state.browseMode === "dir" && !state.browsePath;
}

async function openBrowse(target = "dir", input = null) {
  const dlg = $("#browse-dialog");
  // 已经在浏览中，忽略重复打开
  if (dlg.open) return;
  state.browseTarget = target;
  state.browsePath = null;
  state.browseParent = null;
  state.dirVideos = [];
  state.pickedFiles = [];

  // 输出目录只能选目录；视频来源既可选目录也可选文件
  const allowFile = target !== "out";
  $("#browse-mode").classList.toggle("hidden", !allowFile);
  setBrowseMode("dir");

  $("#browse-path").textContent = "加载中…";
  $("#browse-up").disabled = true;
  const ul = $("#browse-list");
  ul.innerHTML = "";
  ul.classList.add("loading");
  dlg.showModal();
  restoreDialogPos(dlg);
  const start = input && input.value.trim() ? input.value.trim() : "~";
  browse(start);
}

function setBrowseMode(mode) {
  state.browseMode = mode;
  document.querySelectorAll("#browse-mode button").forEach((b) => {
    b.classList.toggle("active", b.dataset.mode === mode);
  });
  renderBrowseFooter();
}

function closeBrowse() {
  const dlg = $("#browse-dialog");
  if (dlg.open) dlg.close();
}

// ---------- 拖动对话框 ----------
//
// 弹窗默认居中（CSS 用 inset:0 + margin:auto 实现），拖动时改
// 用 left/top 绝对定位，并限制在可视区域内。

let dialogPos = null;

function clampDialogPos(x, y, pw, ph) {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  // 至少留 80px 在视口内，避免拖出去再也抓不回来
  return {
    x: Math.min(Math.max(x, 80 - pw), vw - 80),
    y: Math.min(Math.max(y, 0), vh - 48),
  };
}

function applyDialogPos(dlg, x, y) {
  const { x: cx, y: cy } = clampDialogPos(
    x, y, dlg.offsetWidth, dlg.offsetHeight
  );
  dlg.style.left = `${cx}px`;
  dlg.style.top = `${cy}px`;
  dlg.style.right = "auto";
  dlg.style.bottom = "auto";
  dlg.style.margin = "0";
  dialogPos = { x: cx, y: cy };
}

function restoreDialogPos(dlg) {
  if (!dialogPos) return;
  applyDialogPos(dlg, dialogPos.x, dialogPos.y);
}

/** 位置固定后，内容变化导致尺寸改变时重新校正到可视区内。 */
function adjustDialogBounds(dlg) {
  if (dialogPos && dlg.open) {
    applyDialogPos(dlg, dialogPos.x, dialogPos.y);
  }
}

function setupDialogDrag() {
  const dlg = $("#browse-dialog");
  const handle = $("#browse-drag-handle");
  if (!dlg || !handle) return;

  // 拖动标题栏时不误触按钮
  handle.querySelectorAll("button").forEach((btn) => {
    btn.addEventListener("pointerdown", (e) => e.stopPropagation());
  });

  let drag = null;

  handle.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    const rect = dlg.getBoundingClientRect();
    drag = {
      id: e.pointerId,
      dx: e.clientX - rect.left,
      dy: e.clientY - rect.top,
    };
    handle.setPointerCapture(e.pointerId);
    handle.classList.add("dragging");
    e.preventDefault();
  });

  handle.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    applyDialogPos(dlg, e.clientX - drag.dx, e.clientY - drag.dy);
  });

  const end = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    drag = null;
    handle.classList.remove("dragging");
  };

  handle.addEventListener("pointerup", end);
  handle.addEventListener("pointercancel", end);

  // 窗口尺寸变化后把弹窗拉回可视区
  window.addEventListener("resize", () => adjustDialogBounds(dlg));
}

// ---------- 初始化 ----------

function init() {
  $("#submit-btn").onclick = submitJob;
  $("#cancel-btn").onclick = cancelJob;

  $("#browse-btn").onclick = () => openBrowse("dir", $("#dir-input"));
  $("#browse-out-btn").onclick =
    () => openBrowse("out", $("#out-input"));

  // 点击关闭按钮 / 点遮罩 / Esc 均可关闭对话框
  $("#browse-close").onclick = closeBrowse;

  $("#browse-up").onclick = () => {
    if (state.browseParent) browse(state.browseParent);
  };

  $("#browse-dialog").addEventListener("click", (e) => {
    // dialog 本身（而非内部元素）被点到，即点在了遮罩上
    if (e.target === e.currentTarget) closeBrowse();
  });

  $("#browse-mode").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-mode]");
    if (!btn) return;
    setBrowseMode(btn.dataset.mode);
  });

  $("#browse-select").onclick = () => {
    const input = state.browseTarget === "out"
      ? $("#out-input")
      : $("#dir-input");

    if (state.browseMode === "file" && state.pickedFiles.length > 0) {
      // 选的是文件：输入框写所在目录，提交时只处理选中的文件
      const first = state.pickedFiles[0];
      const parent = first.substring(0, first.lastIndexOf("/"));
      input.value = parent;
      state.pickedFiles = [...state.pickedFiles];
    } else if (state.browsePath) {
      input.value = state.browsePath;
      state.pickedFiles = [];
    }
    closeBrowse();
  };

  setupDialogDrag();

  // 高级选项：任何改动都刷新概要
  $("#advanced").addEventListener("input", updateOptionSummary);
  $("#advanced").addEventListener("change", updateOptionSummary);
  $("#adv-reset").onclick = () => {
    if (!state.options) return;
    fillOptionsForm(state.options);
  };

  loadOptions();

  // 初始加载任务列表
  api("/api/jobs").then((jobs) => {
    for (const job of jobs) state.jobs.set(job.id, job);
    renderJobList();
    if (jobs.length > 0) selectJob(jobs[0].id);
  });

  connectSSE();
}

init();
