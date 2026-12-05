/* uhura Web UI 前端逻辑 */

const state = {
  jobs: new Map(),        // job_id -> job
  activeJobId: null,
  consoleJobId: null,
  consoleEpisode: null,
  browsePath: null,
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

async function api(path, options = {}) {
  const res = await fetch(path, {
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
    .sort((a, b) => b.id.localeCompare(a.id));

  for (const job of jobs) {
    const li = document.createElement("li");
    li.className = "job-item" +
      (job.id === state.activeJobId ? " active" : "");
    const dirName = job.directory.split("/").filter(Boolean).pop() || "/";
    li.innerHTML = `
      <div class="job-item-name">${dirName}</div>
      <div class="job-item-meta">${job.done}/${job.total} · ${job.status}</div>
    `;
    li.onclick = () => selectJob(job.id);
    ul.appendChild(li);
  }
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
    .map(([k, v]) => `${k}: ${v}`)
    .join(" · ");
  $("#job-meta").textContent =
    `${job.directory} → ${job.out_dir} · ${parts}`;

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

    li.innerHTML = `
      <span class="badge ${ep.status}">${ep.status}</span>
      <span class="episode-name" title="${ep.name}">${ep.name}</span>
      ${showBar
        ? `<div class="progress"><div class="progress-bar" style="width:${pct}%"></div></div>`
        : ""}
      <span class="episode-stage">${
        showBar
          ? `${STAGE_LABEL[ep.stage] || ep.stage} ${pct}%`
          : (ep.error || "")
      }</span>
    `;
    li.onclick = () => openConsole(job.id, ep.name);
    ul.appendChild(li);
  }
}

// ---------- 渲染：实时字幕 ----------

function openConsole(jobId, episode) {
  state.consoleJobId = jobId;
  state.consoleEpisode = episode;
  $("#console").classList.remove("hidden");
  $("#console-ep").textContent = episode;
  $("#console-body").innerHTML = "";
  // 滚动到可见
  $("#console").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function appendSegment(data) {
  if (data.job_id !== state.consoleJobId) return;
  if (data.episode !== state.consoleEpisode) return;

  const body = $("#console-body");
  const line = document.createElement("div");
  line.className = "console-line new";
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
  const out = $("#out-input").value.trim() || "out";

  if (!dir) {
    alert("请先选择视频目录");
    return;
  }

  const btn = $("#submit-btn");
  btn.disabled = true;
  btn.textContent = "提交中…";
  try {
    const job = await api("/api/jobs", {
      method: "POST",
      body: JSON.stringify({ directory: dir, out_dir: out }),
    });
    state.jobs.set(job.id, job);
    selectJob(job.id);
  } catch (err) {
    alert(`提交失败：${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "开始处理";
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

// ---------- 目录浏览 ----------

async function browse(path) {
  try {
    const data = await api(`/api/browse?path=${encodeURIComponent(path)}`);
    state.browsePath = data.path;
    $("#browse-path").textContent = data.path;

    const ul = $("#browse-list");
    ul.innerHTML = "";

    if (data.parent) {
      const li = document.createElement("li");
      li.className = "browse-item parent";
      li.textContent = "上一级";
      li.onclick = () => browse(data.parent);
      ul.appendChild(li);
    }

    for (const d of data.dirs) {
      const li = document.createElement("li");
      li.className = "browse-item dir";
      li.textContent = d.name;
      li.onclick = () => browse(d.path);
      ul.appendChild(li);
    }

    for (const v of data.videos) {
      const li = document.createElement("li");
      li.className = "browse-item video";
      li.innerHTML = `
        <span>${v.name}</span>
        <span class="browse-item-size">${fmtSize(v.size)}</span>
      `;
      li.onclick = () => {
        // 选中视频时，取其所在目录
        const parent = v.path.substring(0, v.path.lastIndexOf("/"));
        browse(parent);
      };
      ul.appendChild(li);
    }
  } catch (err) {
    alert(`浏览失败：${err.message}`);
  }
}

function openBrowse() {
  const dlg = $("#browse-dialog");
  dlg.showModal();
  browse(state.browsePath || "~");
}

// ---------- 初始化 ----------

function init() {
  $("#submit-btn").onclick = submitJob;
  $("#cancel-btn").onclick = cancelJob;

  $("#browse-btn").onclick = () => {
    state.browsePath = $("#dir-input").value.trim() || null;
    openBrowse();
  };

  $("#browse-close").onclick = () => $("#browse-dialog").close();

  $("#browse-select").onclick = () => {
    if (state.browsePath) {
      $("#dir-input").value = state.browsePath;
    }
    $("#browse-dialog").close();
  };

  // 初始加载任务列表
  api("/api/jobs").then((jobs) => {
    for (const job of jobs) state.jobs.set(job.id, job);
    renderJobList();
    if (jobs.length > 0) selectJob(jobs[0].id);
  });

  connectSSE();
}

init();
