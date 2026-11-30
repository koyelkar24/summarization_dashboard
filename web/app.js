/* =============================================================================
   Clipsum — frontend application
   ============================================================================= */
"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

const state = {
  config: null,
  jobs: [],
  currentJob: null,
  currentJobId: null,
  pollTimer: null,
  lastStep: "source",
  starting: false,
  chatBusy: false,
  studyBusy: false,
  backend: "gemini",
  summaryMode: "medium",
  theme: "dark",
  sourceTab: "url",
  selectedFile: null,
  transcriptFilter: "",
  youtubeId: null,
  chat: {},
  study: {},
  studyActive: {},
  studyErrors: {},
  mcqAnswers: {},
};

const STEP_ORDER = ["source", "transcribe", "highlights", "chapters", "summary"];
const STEP_GROUP = {
  source: "source",
  captions: "source",
  download: "source",
  extract: "source",
  transcribe: "transcribe",
  highlights: "highlights",
  chapters: "chapters",
  summary: "summary",
  complete: "summary",
};

const STUDY_LABELS = {
  "exam-notes": "Exam notes",
  "viva-questions": "Viva questions",
  mcq: "MCQ practice",
  flashcards: "Flashcards",
};

/* =============================================================================
   Utilities
   ============================================================================= */
function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));
}

function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function formatDuration(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hours > 0) return `${hours}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  return `${minutes}:${String(secs).padStart(2, "0")}`;
}

function formatClock(seconds) {
  const total = Math.max(0, Math.round(Number(seconds) || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hours > 0) return `${hours}:${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  return `${String(minutes).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function formatDate(iso) {
  if (!iso) return "Today";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "Today";
  const now = new Date();
  const sameDay = date.toDateString() === now.toDateString();
  if (sameDay) {
    return `Today, ${date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
  }
  return date.toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });
}

function formatBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value < 1024 * 1024) return `${Math.max(1, Math.round(value / 1024))} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

function debounce(fn, wait = 150) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
}

function capitalize(value) {
  const text = String(value || "");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function icon(name, className = "icon") {
  return `<svg class="${className}"><use href="#i-${name}"></use></svg>`;
}

function youtubeIdFromUrl(url) {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    const host = parsed.hostname.replace(/^www\./, "").toLowerCase();
    if (host === "youtu.be") return parsed.pathname.replace(/^\//, "").split("/")[0] || null;
    if (host.endsWith("youtube.com") || host.endsWith("youtube-nocookie.com")) {
      const fromQuery = parsed.searchParams.get("v");
      if (fromQuery) return fromQuery;
      const match = parsed.pathname.match(/\/(?:embed|shorts|live)\/([\w-]{11})/);
      if (match) return match[1];
    }
  } catch {
    return null;
  }
  return null;
}

function isYouTubeUrl(value) {
  if (!value) return false;
  try {
    const parsed = new URL(value);
    const host = parsed.hostname.replace(/^www\./, "").toLowerCase();
    return host === "youtu.be" || host === "youtube.com" || host === "m.youtube.com" || host === "youtube-nocookie.com";
  } catch {
    return false;
  }
}

/* =============================================================================
   API
   ============================================================================= */
async function api(path, options = {}) {
  const request = { ...options };
  if (request.body && !(request.body instanceof FormData)) {
    request.headers = { "Content-Type": "application/json", ...(request.headers || {}) };
    request.body = JSON.stringify(request.body);
  }

  const response = await fetch(path, request);
  if (response.status === 401 && !path.startsWith("/api/login")) {
    window.location.replace("/login");
  }
  const contentType = response.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await response.json() : await response.text();

  if (!response.ok) {
    let detail = data;
    if (data && typeof data === "object" && data.detail) {
      detail = Array.isArray(data.detail) ? data.detail.map((item) => item.msg || item).join(", ") : data.detail;
    }
    const error = new Error(typeof detail === "string" && detail ? detail : `Request failed (${response.status}).`);
    error.status = response.status;
    throw error;
  }
  return data;
}

/* =============================================================================
   Toasts
   ============================================================================= */
function toast(message, type = "info", iconName = null) {
  const stack = $("#toastStack");
  if (!stack) return;
  const icons = { success: "check", error: "alert", warning: "alert", info: "sparkles" };
  const element = document.createElement("div");
  element.className = `toast ${type}`;
  element.innerHTML = `${icon(iconName || icons[type] || "sparkles")}<span></span>`;
  element.querySelector("span").textContent = message;
  stack.appendChild(element);
  setTimeout(() => {
    element.classList.add("leaving");
    setTimeout(() => element.remove(), 220);
  }, 4600);
}

/* =============================================================================
   Markdown
   ============================================================================= */
function inlineMarkdown(text) {
  let value = escapeHtml(text);
  value = value.replace(/`([^`]+)`/g, "<code>$1</code>");
  value = value.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  value = value.replace(/__([^_]+)__/g, "<strong>$1</strong>");
  value = value.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  value = value.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  return value;
}

function renderMarkdown(markdown) {
  const lines = String(markdown || "").replace(/\r\n/g, "\n").split("\n");
  let html = "";
  let listType = null;
  let paragraph = [];
  let inCode = false;
  let codeLines = [];

  const closeList = () => {
    if (listType) {
      html += `</${listType}>`;
      listType = null;
    }
  };
  const flushParagraph = () => {
    if (paragraph.length) {
      html += `<p>${inlineMarkdown(paragraph.join(" "))}</p>`;
      paragraph = [];
    }
  };
  const closeBlocks = () => {
    flushParagraph();
    closeList();
  };

  for (const rawLine of lines) {
    const line = rawLine.replace(/\s+$/, "");

    if (line.trim().startsWith("```")) {
      if (inCode) {
        html += `<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`;
        codeLines = [];
        inCode = false;
      } else {
        closeBlocks();
        inCode = true;
      }
      continue;
    }
    if (inCode) {
      codeLines.push(rawLine);
      continue;
    }
    if (!line.trim()) {
      closeBlocks();
      continue;
    }

    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      closeBlocks();
      const level = heading[1].length;
      html += `<h${level}>${inlineMarkdown(heading[2])}</h${level}>`;
      continue;
    }

    const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
    if (bullet) {
      flushParagraph();
      if (listType !== "ul") {
        closeList();
        html += "<ul>";
        listType = "ul";
      }
      html += `<li>${inlineMarkdown(bullet[1])}</li>`;
      continue;
    }

    const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
    if (numbered) {
      flushParagraph();
      if (listType !== "ol") {
        closeList();
        html += "<ol>";
        listType = "ol";
      }
      html += `<li>${inlineMarkdown(numbered[1])}</li>`;
      continue;
    }

    const quote = line.match(/^>\s?(.*)$/);
    if (quote) {
      closeBlocks();
      html += `<blockquote>${inlineMarkdown(quote[1])}</blockquote>`;
      continue;
    }

    if (/^(-{3,}|\*{3,}|_{3,})$/.test(line.trim())) {
      closeBlocks();
      html += "<hr>";
      continue;
    }

    closeList();
    paragraph.push(line.trim());
  }

  if (inCode) html += `<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`;
  closeBlocks();
  return html || "<p></p>";
}

/* =============================================================================
   Theme and preferences
   ============================================================================= */
function setTheme(theme, persist = true) {
  state.theme = theme === "light" ? "light" : "dark";
  document.documentElement.dataset.theme = state.theme;
  if (persist) {
    try { localStorage.setItem("clipsum-theme", state.theme); } catch { /* storage can be disabled */ }
  }
  const toggle = $("#themeToggle");
  if (toggle) {
    const iconUse = $("#themeIcon use");
    if (iconUse) iconUse.setAttribute("href", state.theme === "dark" ? "#i-moon" : "#i-sun");
    const label = $("#themeLabel");
    if (label) label.textContent = state.theme === "dark" ? "Dark mode" : "Light mode";
  }
  const topIcon = $("#themeIconTop use");
  if (topIcon) topIcon.setAttribute("href", state.theme === "dark" ? "#i-sun" : "#i-moon");
  const topToggle = $("#themeToggleTop");
  if (topToggle) {
    const nextLabel = state.theme === "dark" ? "Switch to light view" : "Switch to dark view";
    topToggle.setAttribute("aria-label", nextLabel);
    topToggle.setAttribute("title", nextLabel);
    topToggle.setAttribute("aria-pressed", String(state.theme === "light"));
  }
  $$(".appearance-btn").forEach((button) => {
    button.classList.toggle("active", button.dataset.themeChoice === state.theme);
  });
}

function setBackend(backend, persist = true) {
  state.backend = backend === "ollama" ? "ollama" : "gemini";
  if (persist) {
    try { localStorage.setItem("clipsum-backend", state.backend); } catch { /* ignore */ }
  }
  const sidebar = $("#backendSelect");
  const dialog = $("#settingsBackend");
  if (sidebar) sidebar.value = state.backend;
  if (dialog) dialog.value = state.backend;
  updateEngineUI();
}

function updateEngineUI() {
  const config = state.config || {};
  const gemini = state.backend === "gemini";
  const label = $("#engineLabel");
  const hint = $("#engineHint");
  const dot = $("#engineDot");
  const model = $("#settingsModel");

  if (label) label.textContent = gemini ? "Gemini Cloud" : "Ollama Local";
  if (hint) {
    if (gemini) {
      hint.textContent = config.gemini_configured
        ? `${config.gemini_model || "Gemini"} · cloud`
        : "Add GEMINI_API_KEY to .env";
    } else {
      hint.textContent = `${config.ollama_model || "llama3.1"} · local`;
    }
  }
  if (dot) {
    dot.className = "engine-dot";
    if (gemini && !config.gemini_configured) dot.classList.add("warn");
  }
  if (model) model.textContent = gemini ? (config.gemini_model || "Gemini") : (config.ollama_model || "Ollama");
}

function setSummaryMode(mode, persist = true) {
  state.summaryMode = ["short", "medium", "long"].includes(mode) ? mode : "medium";
  if (persist) {
    try { localStorage.setItem("clipsum-summary", state.summaryMode); } catch { /* ignore */ }
  }
  $$("#summaryModes [data-mode], #settingsModes [data-mode]").forEach((button) => {
    button.classList.toggle("active", button.dataset.mode === state.summaryMode);
  });
}

function applyConfig() {
  const config = state.config || {};
  const uploadHint = $("#uploadHint");
  if (uploadHint) {
    const extensions = (config.allowed_extensions || []).map((ext) => ext.toUpperCase()).join(", ");
    uploadHint.textContent = `${extensions || "MP4, MOV, WEBM"} · up to ${config.max_upload_mb || 500} MB`;
  }
  const upload = $("#settingsUpload");
  if (upload) upload.textContent = `${config.max_upload_mb || 500} MB`;
  const duration = $("#settingsDuration");
  if (duration) duration.textContent = `${config.max_video_minutes || 416} min`;
  updateEngineUI();
}

/* =============================================================================
   Views and navigation
   ============================================================================= */
function showView(name) {
  ["dashboardView", "processingView", "resultView"].forEach((id) => {
    const element = document.getElementById(id);
    if (element) element.hidden = id !== name;
  });
  const crumb = $("#crumbCurrent");
  if (crumb) crumb.textContent = name === "resultView" ? "Brief" : name === "processingView" ? "Analysis" : "Overview";
  closeSidebar();
}

function showDashboard(options = {}) {
  stopPolling();
  showView("dashboardView");
  document.title = "Clipsum — Video intelligence";
  try { history.replaceState(null, "", location.pathname + location.search); } catch { /* ignore */ }
  setActiveNav("workspace");
  if (options.library) {
    requestAnimationFrame(() => $("#library")?.scrollIntoView({ behavior: "smooth", block: "start" }));
  } else {
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
  loadJobs(true);
}

function showProcessing(job) {
  showView("processingView");
  setActiveNav("workspace");
  renderRecent();
  renderProcessing(job);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function showResult(job) {
  state.currentJob = job;
  state.currentJobId = job.id;
  showView("resultView");
  setActiveNav("workspace");
  document.title = `Clipsum — ${job.result?.title || job.title || "Brief"}`;
  try { history.replaceState(null, "", `#job=${job.id}`); } catch { /* ignore */ }
  renderResult(job);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function setActiveNav(name) {
  $$(".nav-item").forEach((item) => item.classList.toggle("active", item.dataset.nav === name));
}

function activateToolTab(tabName) {
  $$(".tool-tab").forEach((tab) => {
    const active = tab.dataset.tab === tabName;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-selected", active ? "true" : "false");
  });
  $$(".tool-pane").forEach((pane) => {
    pane.classList.toggle("active", pane.id === `${tabName}Pane`);
  });
  if (tabName === "ask" && state.currentJobId) renderChat(state.currentJobId);
  if (tabName === "study" && state.currentJobId) renderStudy(state.currentJobId);
}

function goNewAnalysis(focus = true) {
  showDashboard();
  selectSourceTab("url");
  if (focus) {
    setTimeout(() => $("#youtubeUrl")?.focus(), 250);
  }
}

function selectSourceTab(source) {
  state.sourceTab = source === "upload" ? "upload" : "url";
  $$(".source-tab").forEach((tab) => {
    const active = tab.dataset.source === state.sourceTab;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-selected", active ? "true" : "false");
  });
  const urlPane = $("#urlPane");
  const uploadPane = $("#uploadPane");
  if (urlPane) urlPane.hidden = state.sourceTab !== "url";
  if (uploadPane) uploadPane.hidden = state.sourceTab !== "upload";
}

function openSidebar() {
  $("#sidebar")?.classList.add("open");
  $("#sidebarBackdrop")?.classList.add("open");
}

function closeSidebar() {
  $("#sidebar")?.classList.remove("open");
  $("#sidebarBackdrop")?.classList.remove("open");
}

/* =============================================================================
   Jobs list, stats, library
   ============================================================================= */
async function loadJobs(silent = false) {
  try {
    const data = await api("/api/jobs");
    state.jobs = data.jobs || [];
    renderStats();
    renderRecent();
    renderLibrary();
    const navCount = $("#navCount");
    if (navCount) navCount.textContent = String(state.jobs.length);
  } catch (error) {
    if (!silent) toast(error.message, "error");
    setApiStatus(false);
  }
}

function setApiStatus(ok) {
  const pill = $("#apiStatus");
  if (!pill) return;
  pill.classList.toggle("error", !ok);
  const text = pill.querySelector("span:last-child");
  if (text) text.textContent = ok ? "Local API" : "API offline";
}

function renderStats() {
  const complete = state.jobs.filter((job) => job.status === "complete");
  const hours = complete.reduce((sum, job) => sum + (Number(job.duration_seconds) || 0), 0) / 3600;
  const moments = complete.reduce((sum, job) => sum + (Number(job.highlight_count) || 0), 0);
  const chapters = complete.reduce((sum, job) => sum + (Number(job.chapter_count) || 0), 0);

  const videos = $("#statVideos");
  const hoursEl = $("#statHours");
  const momentsEl = $("#statMoments");
  const chaptersEl = $("#statChapters");
  if (videos) videos.textContent = String(complete.length);
  if (hoursEl) hoursEl.textContent = hours.toFixed(1);
  if (momentsEl) momentsEl.textContent = String(moments);
  if (chaptersEl) chaptersEl.textContent = String(chapters);
}

function jobSubtitle(job) {
  if (job.status === "running" || job.status === "queued") {
    return `Processing · ${Number(job.progress) || 0}%`;
  }
  if (job.status === "error") return "Analysis failed";
  const parts = [];
  if (job.channel) parts.push(job.channel);
  if (job.duration_seconds) parts.push(formatDuration(job.duration_seconds));
  return parts.join(" · ") || "Ready to open";
}

function statusBadge(job) {
  if (job.status === "complete") return '<span class="library-badge"><span class="dot"></span>Ready</span>';
  if (job.status === "error") return '<span class="library-badge error"><span class="dot"></span>Failed</span>';
  return `<span class="library-badge running"><span class="dot"></span>${Number(job.progress) || 0}%</span>`;
}

function thumbnailMarkup(job, className) {
  if (job.thumbnail) {
    return `<span class="${className}"><img src="${escapeHtml(job.thumbnail)}" alt="" loading="lazy" onerror="this.style.display='none'"></span>`;
  }
  return `<span class="${className}">${icon("film")}</span>`;
}

function renderRecent() {
  const container = $("#recentList");
  if (!container) return;
  if (!state.jobs.length) {
    container.innerHTML = '<div class="recent-empty">No briefs yet. Start your first analysis.</div>';
    return;
  }

  container.innerHTML = state.jobs.map((job) => {
    const active = job.id === state.currentJobId ? " active" : "";
    return `
      <button class="recent-item${active}" type="button" data-job-id="${escapeHtml(job.id)}">
        ${thumbnailMarkup(job, "recent-thumb")}
        <span class="recent-copy">
          <strong>${escapeHtml(job.title || "Untitled video")}</strong>
          <span>${escapeHtml(jobSubtitle(job))}</span>
        </span>
        <span class="recent-status ${escapeHtml(job.status)}"></span>
      </button>`;
  }).join("");
}

function renderLibrary() {
  const container = $("#libraryList");
  if (!container) return;
  if (!state.jobs.length) {
    container.innerHTML = `
      <div class="library-empty">
        <span class="empty-mark">${icon("film")}</span>
        <strong>No briefs yet</strong>
        <p>Paste a YouTube link or upload a video to create your first brief.</p>
      </div>`;
    return;
  }

  container.innerHTML = state.jobs.map((job) => `
    <button class="library-item" type="button" data-job-id="${escapeHtml(job.id)}">
      ${thumbnailMarkup(job, "library-thumb")}
      <span class="library-copy">
        <strong>${escapeHtml(job.title || "Untitled video")}</strong>
        <span>${escapeHtml(jobSubtitle(job))} · ${escapeHtml(formatDate(job.created_at))}</span>
      </span>
      ${statusBadge(job)}
      <span class="library-delete" role="button" tabindex="0" data-delete-id="${escapeHtml(job.id)}" aria-label="Delete ${escapeHtml(job.title || "brief")}">
        ${icon("trash")}
      </span>
    </button>`).join("");
}

async function selectJob(jobId) {
  try {
    const job = await api(`/api/jobs/${jobId}`);
    if (job.status === "complete") {
      showResult(job);
    } else {
      state.currentJob = job;
      state.currentJobId = job.id;
      if (job.step && job.step !== "error") state.lastStep = STEP_GROUP[job.step] || "source";
      showProcessing(job);
      if (job.status !== "error") startPolling(job.id);
    }
  } catch (error) {
    toast(error.message, "error");
  }
}

async function deleteJob(jobId) {
  const job = state.jobs.find((item) => item.id === jobId);
  if (!job) return;
  if (job.status === "running" || job.status === "queued") {
    toast("Wait for this analysis to finish before deleting it.", "warning");
    return;
  }
  if (!window.confirm(`Delete "${job.title || "this brief"}"?`)) return;
  try {
    await api(`/api/jobs/${jobId}`, { method: "DELETE" });
    if (state.currentJobId === jobId) {
      state.currentJob = null;
      state.currentJobId = null;
      showDashboard();
    }
    toast("Brief deleted.", "success");
    await loadJobs(true);
  } catch (error) {
    toast(error.message, "error");
  }
}

/* =============================================================================
   Starting analyses
   ============================================================================= */
async function startUrlJob() {
  if (state.starting) return;
  const input = $("#youtubeUrl");
  const url = (input?.value || "").trim();
  if (!url) {
    toast("Paste a YouTube URL first.", "warning");
    input?.focus();
    return;
  }
  if (!isYouTubeUrl(url)) {
    toast("Enter a valid YouTube video URL.", "warning");
    input?.focus();
    return;
  }

  state.starting = true;
  const button = $("#analyzeUrlBtn");
  setButtonLoading(button, true);
  try {
    const response = await api("/api/jobs/url", {
      method: "POST",
      body: { url, summary_mode: state.summaryMode, backend: state.backend },
    });
    state.currentJobId = response.job_id;
    state.lastStep = "source";
    showProcessing({
      id: response.job_id,
      status: "running",
      step: "source",
      progress: 1,
      message: "Starting the pipeline…",
      title: "YouTube video",
    });
    startPolling(response.job_id);
    loadJobs(true);
  } catch (error) {
    toast(error.message, "error");
    setApiStatus(false);
  } finally {
    state.starting = false;
    setButtonLoading(button, false);
  }
}

async function startUploadJob() {
  if (state.starting || !state.selectedFile) return;
  const file = state.selectedFile;

  state.starting = true;
  const button = $("#analyzeUploadBtn");
  setButtonLoading(button, true);
  showProcessing({
    id: null,
    status: "running",
    step: "source",
    progress: 1,
    message: "Uploading your video…",
    title: file.name,
  });

  const form = new FormData();
  form.append("file", file);
  form.append("summary_mode", state.summaryMode);
  form.append("backend", state.backend);

  try {
    const response = await api("/api/jobs/upload", { method: "POST", body: form });
    state.currentJobId = response.job_id;
    state.lastStep = "source";
    startPolling(response.job_id);
    loadJobs(true);
  } catch (error) {
    toast(error.message, "error");
    showProcessing({
      id: null,
      status: "error",
      step: "error",
      progress: 100,
      message: "Upload failed",
      error: error.message,
      title: file.name,
    });
  } finally {
    state.starting = false;
    setButtonLoading(button, false);
  }
}

function setButtonLoading(button, loading) {
  if (!button) return;
  button.classList.toggle("is-loading", loading);
  button.disabled = loading;
}

/* =============================================================================
   Polling and processing
   ============================================================================= */
function stopPolling() {
  if (state.pollTimer) {
    clearTimeout(state.pollTimer);
    state.pollTimer = null;
  }
}

function startPolling(jobId) {
  stopPolling();
  let failures = 0;

  const tick = async () => {
    try {
      const job = await api(`/api/jobs/${jobId}`);
      failures = 0;
      if (state.currentJobId !== jobId) return;

      if (job.status === "complete") {
        stopPolling();
        state.currentJob = job;
        state.lastStep = "complete";
        renderResult(job);
        loadJobs(true);
        toast("Your brief is ready.", "success");
        return;
      }

      if (job.status === "error") {
        stopPolling();
        state.currentJob = job;
        renderProcessing(job);
        loadJobs(true);
        toast(job.error || "Analysis failed.", "error");
        return;
      }

      state.currentJob = job;
      if (job.step && job.step !== "error") {
        state.lastStep = STEP_GROUP[job.step] || state.lastStep;
      }
      renderProcessing(job);
      state.pollTimer = setTimeout(tick, 1500);
    } catch (error) {
      failures += 1;
      if (failures >= 4) {
        toast("Lost contact with the server. Retrying…", "warning");
        state.pollTimer = setTimeout(tick, 5000);
      } else {
        state.pollTimer = setTimeout(tick, 2000);
      }
    }
  };

  state.pollTimer = setTimeout(tick, 350);
}

function renderProcessing(job) {
  const title = $("#processingTitle");
  const message = $("#processingMessage");
  const percent = $("#processingPercent");
  const bar = $("#processingBar");
  const errorBox = $("#processingError");
  const errorText = $("#processingErrorText");
  const progress = Math.max(0, Math.min(100, Number(job.progress) || 0));

  if (title) title.textContent = job.title || "Preparing your video…";
  if (message) message.textContent = job.message || "Working…";
  if (percent) percent.textContent = `${progress}%`;
  if (bar) {
    bar.style.width = `${progress}%`;
    bar.classList.toggle("error", job.status === "error");
  }

  const activeGroup = job.status === "error"
    ? state.lastStep
    : job.step === "complete"
      ? "complete"
      : STEP_GROUP[job.step] || state.lastStep;
  const activeIndex = activeGroup === "complete" ? STEP_ORDER.length : STEP_ORDER.indexOf(activeGroup);

  $$("#processingSteps li").forEach((item) => {
    const index = STEP_ORDER.indexOf(item.dataset.step);
    item.classList.remove("active", "done");
    if (job.status === "complete" || index < activeIndex) item.classList.add("done");
    if (job.status !== "complete" && index === activeIndex) item.classList.add("active");
  });

  if (errorBox) errorBox.hidden = job.status !== "error";
  if (errorText) errorText.textContent = job.error || job.message || "The analysis could not be completed.";
}

/* =============================================================================
   Result rendering
   ============================================================================= */
function renderResult(job) {
  const result = job.result || {};
  const id = job.id;
  state.currentJob = job;
  state.currentJobId = id;
  renderRecent();

  const title = result.title || job.title || "Untitled video";
  const sourceLabel = result.source === "upload" ? "Upload" : "YouTube";
  const duration = result.duration_seconds ? formatDuration(result.duration_seconds) : "—";

  const resultTitle = $("#resultTitle");
  const resultSource = $("#resultSource");
  const resultChannel = $("#resultChannel");
  const resultDuration = $("#resultDuration");
  const resultDate = $("#resultDate");
  const videoTitle = $("#videoTitle");
  const videoMeta = $("#videoMeta");

  if (resultTitle) resultTitle.textContent = title;
  if (resultSource) resultSource.textContent = sourceLabel;
  if (resultChannel) resultChannel.textContent = result.channel || "Unknown channel";
  if (resultDuration) resultDuration.textContent = duration;
  if (resultDate) resultDate.textContent = formatDate(job.created_at);
  if (videoTitle) videoTitle.textContent = title;
  if (videoMeta) {
    videoMeta.textContent = [result.channel || "Unknown channel", duration, sourceLabel].join(" · ");
  }

  const mode = state.config?.summary_modes?.find((item) => item.key === result.summary_mode);
  const summaryModeLabel = $("#summaryModeLabel");
  if (summaryModeLabel) {
    summaryModeLabel.textContent = mode ? `${capitalize(result.summary_mode)} summary · ${mode.words} words` : "AI summary";
  }

  const summaryContent = $("#summaryContent");
  if (summaryContent) summaryContent.innerHTML = renderMarkdown(result.summary || "No summary was generated.");

  const exportPdf = $("#exportPdfBtn");
  const exportTxt = $("#exportTxtBtn");
  if (exportPdf) exportPdf.href = `/api/jobs/${id}/export/pdf`;
  if (exportTxt) exportTxt.href = `/api/jobs/${id}/export/txt`;

  renderVideo(job);
  renderHighlights(result.highlights || []);
  renderChapters(result.chapters || []);
  renderTranscript();
  renderChat(id);
  renderStudy(id);
  activateToolTab("transcript");
  showView("resultView");
  document.title = `Clipsum — ${title}`;
  try { history.replaceState(null, "", `#job=${id}`); } catch { /* ignore */ }
}

function renderVideo(job) {
  const frame = $("#videoFrame");
  if (!frame) return;
  const result = job.result || {};

  if (result.source === "upload" && result.file_path) {
    frame.innerHTML = `<video id="localVideo" controls playsinline preload="metadata" src="/api/jobs/${job.id}/media"></video>`;
    return;
  }

  const videoId = youtubeIdFromUrl(result.source_url || job.source_url);
  state.youtubeId = videoId;
  if (videoId) {
    frame.innerHTML = `<iframe id="youtubePlayer" src="https://www.youtube-nocookie.com/embed/${videoId}?rel=0&modestbranding=1" title="${escapeHtml(result.title || "Video")}" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" allowfullscreen></iframe>`;
    return;
  }

  frame.innerHTML = `<div class="video-fallback">${icon("film")} Preview unavailable for this video.</div>`;
}

function renderHighlights(highlights) {
  const container = $("#highlightsList");
  const badge = $("#momentsBadge");
  const count = $("#videoHighlightsCount");
  if (badge) badge.textContent = String(highlights.length);
  if (count) count.textContent = `${highlights.length} key moment${highlights.length === 1 ? "" : "s"}`;
  if (!container) return;

  if (!highlights.length) {
    container.innerHTML = '<div class="list-empty">No key moments were generated.</div>';
    return;
  }

  container.innerHTML = highlights.map((highlight) => `
    <button class="moment-item" type="button" data-seek="${Number(highlight.seconds) || 0}">
      <span class="moment-time">${escapeHtml(highlight.timestamp || formatClock(highlight.seconds))}</span>
      <span class="moment-text">${escapeHtml(highlight.text || "")}</span>
      <span class="moment-play">${icon("play")}</span>
    </button>`).join("");
}

function renderChapters(chapters) {
  const container = $("#chaptersList");
  const badge = $("#chaptersBadge");
  const count = $("#videoChaptersCount");
  if (badge) badge.textContent = String(chapters.length);
  if (count) count.textContent = `${chapters.length} chapter${chapters.length === 1 ? "" : "s"}`;
  if (!container) return;

  if (!chapters.length) {
    container.innerHTML = '<div class="list-empty">No chapters were generated.</div>';
    return;
  }

  container.innerHTML = chapters.map((chapter, index) => `
    <button class="chapter-item" type="button" data-seek="${Number(chapter.seconds) || 0}">
      <span class="chapter-index">${String(index + 1).padStart(2, "0")}</span>
      <span class="chapter-title">${escapeHtml(chapter.title || "")}</span>
      <span class="chapter-time">${escapeHtml(chapter.timestamp || formatClock(chapter.seconds))}</span>
    </button>`).join("");
}

function renderTranscript() {
  const container = $("#transcriptList");
  if (!container || !state.currentJob?.result) return;
  const segments = state.currentJob.result.segments || [];
  const query = state.transcriptFilter.trim();
  const filtered = query
    ? segments.filter((segment) => String(segment.text || "").toLowerCase().includes(query.toLowerCase()))
    : segments;

  if (!filtered.length) {
    container.innerHTML = `<div class="transcript-empty">${query ? "No transcript lines match your search." : "No transcript is available."}</div>`;
    return;
  }

  container.innerHTML = filtered.map((segment) => {
    const text = query ? highlightText(segment.text || "", query) : escapeHtml(segment.text || "");
    return `
      <button class="transcript-row" type="button" data-seek="${Number(segment.start) || 0}">
        <span class="transcript-time">${formatClock(segment.start)}</span>
        <span class="transcript-text">${text}</span>
      </button>`;
  }).join("");
}

function highlightText(text, query) {
  if (!query) return escapeHtml(text);
  const expression = new RegExp(`(${escapeRegExp(query)})`, "ig");
  return String(text).split(expression).map((part, index) => (
    index % 2 === 1 ? `<mark>${escapeHtml(part)}</mark>` : escapeHtml(part)
  )).join("");
}

function seekTo(seconds) {
  const target = Math.max(0, Number(seconds) || 0);
  const localVideo = $("#localVideo");
  if (localVideo) {
    localVideo.currentTime = target;
    localVideo.play().catch(() => {});
    return;
  }
  if (state.youtubeId) {
    const player = $("#youtubePlayer");
    if (player) {
      player.src = `https://www.youtube-nocookie.com/embed/${state.youtubeId}?rel=0&modestbranding=1&autoplay=1&start=${Math.floor(target)}`;
    }
  }
}

/* =============================================================================
   Chat
   ============================================================================= */
function renderChat(jobId) {
  if (state.currentJobId !== jobId) return;
  const thread = $("#chatThread");
  if (!thread) return;
  const history = state.chat[jobId] || [];

  if (!history.length && !state.chatBusy) {
    thread.innerHTML = `
      <div class="chat-empty">
        <span class="empty-mark">${icon("message")}</span>
        <strong>Ask anything about this video</strong>
        <p>Answers are grounded in the transcript, so you can check the source.</p>
      </div>`;
    return;
  }

  thread.innerHTML = history.map((turn) => {
    const isUser = turn.role === "user";
    const content = isUser
      ? escapeHtml(turn.content).replace(/\n/g, "<br>")
      : renderMarkdown(turn.content);
    return `
      <div class="chat-msg ${isUser ? "user" : "assistant"}">
        <span class="chat-avatar">${isUser ? "You" : "C"}</span>
        <div class="chat-bubble">${content}</div>
      </div>`;
  }).join("");

  if (state.chatBusy) {
    thread.innerHTML += `
      <div class="chat-msg assistant">
        <span class="chat-avatar">C</span>
        <div class="chat-bubble"><span class="chat-typing"><span></span><span></span><span></span></span></div>
      </div>`;
  }
  thread.scrollTop = thread.scrollHeight;
}

async function sendChat(question) {
  const job = state.currentJob;
  if (!job || state.chatBusy) return;
  const text = String(question || "").trim();
  if (!text) return;

  const jobId = job.id;
  const history = state.chat[jobId] || (state.chat[jobId] = []);
  history.push({ role: "user", content: text });
  state.chatBusy = true;
  renderChat(jobId);

  try {
    const data = await api(`/api/jobs/${jobId}/chat`, {
      method: "POST",
      body: {
        question: text,
        history: history.slice(0, -1),
        backend: state.backend,
      },
    });
    history.push({ role: "assistant", content: data.answer });
  } catch (error) {
    history.push({ role: "assistant", content: `I couldn't answer that. ${error.message}` });
    toast(error.message, "error");
  } finally {
    state.chatBusy = false;
    if (state.currentJobId === jobId) renderChat(jobId);
  }
}

/* =============================================================================
   Study tools
   ============================================================================= */
function renderStudy(jobId) {
  if (state.currentJobId !== jobId) return;
  const output = $("#studyOutput");
  if (!output) return;
  const active = state.studyActive[jobId];
  const data = active ? state.study[jobId]?.[active] : null;
  const error = active ? state.studyErrors[jobId]?.[active] : null;

  if (!active) {
    output.innerHTML = `
      <div class="study-empty">
        <span class="empty-mark">${icon("book")}</span>
        <strong>Choose a study tool</strong>
        <p>Clipsum will turn this video into revision material.</p>
      </div>`;
    return;
  }

  if (state.studyBusy) {
    output.innerHTML = `
      <div class="study-loading">${icon("loader")} Generating ${escapeHtml((STUDY_LABELS[active] || "study material").toLowerCase())}…</div>`;
    return;
  }

  if (error) {
    output.innerHTML = `
      <div class="processing-error" style="margin-top:0">
        ${icon("alert")}
        <div><strong>Could not generate ${escapeHtml(STUDY_LABELS[active] || "study material")}</strong><p>${escapeHtml(error)}</p></div>
      </div>`;
    return;
  }

  if (data === undefined || data === null) {
    output.innerHTML = `
      <div class="study-empty">
        <span class="empty-mark">${icon("book")}</span>
        <strong>${escapeHtml(STUDY_LABELS[active] || "Study material")}</strong>
        <p>Generate this study set to see it here.</p>
      </div>`;
    return;
  }

  output.innerHTML = `
    <div class="study-output-title">
      <h3>${escapeHtml(STUDY_LABELS[active] || "Study material")}</h3>
      <div class="study-actions">
        <button class="btn btn-ghost btn-sm" type="button" data-study-copy>Copy</button>
        <button class="btn btn-ghost btn-sm" type="button" data-study-txt>.txt</button>
        <button class="btn btn-ghost btn-sm" type="button" data-study-pdf>PDF</button>
        <button class="btn btn-ghost btn-sm" type="button" data-study-regenerate>
          ${icon("refresh")} Regenerate
        </button>
      </div>
    </div>
    ${renderStudyContent(active, data)}`;
}

function renderStudyContent(kind, data) {
  if (kind === "exam-notes") {
    let notes = String(data || "").trim();
    notes = notes.replace(/^#{1,3}\s*(exam notes|study notes|revision notes)\s*\n+/i, "");
    notes = notes.replace(/^\*\*(exam notes|study notes|revision notes)\*\*\s*\n+/i, "");
    if (!notes) return '<div class="list-empty">No notes were generated.</div>';
    return `<div class="prose">${renderMarkdown(notes)}</div>`;
  }

  if (kind === "viva-questions") {
    if (!Array.isArray(data) || !data.length) return '<div class="list-empty">No questions were generated.</div>';
    return `<div class="qa-list">${data.map((item, index) => `
      <div class="qa-card">
        <strong><span class="qa-number">Q${index + 1}</span>${escapeHtml(item.question || "")}</strong>
        <p>${escapeHtml(item.answer || "")}</p>
      </div>`).join("")}</div>`;
  }

  if (kind === "mcq") {
    if (!Array.isArray(data) || !data.length) return '<div class="list-empty">No questions were generated.</div>';
    const jobId = state.currentJobId;
    const answers = state.mcqAnswers[jobId] || {};
    return `<div class="mcq-list">${data.map((item, index) => {
      const selected = answers[index];
      const correctIndex = Number(item.correct_index);
      const options = (item.options || []).map((option, optionIndex) => {
        let className = "mcq-option";
        if (selected !== undefined) {
          if (optionIndex === correctIndex) className += " correct";
          else if (optionIndex === selected) className += " wrong";
        }
        return `
          <button class="${className}" type="button" data-mcq-q="${index}" data-mcq-opt="${optionIndex}">
            <span class="letter">${String.fromCharCode(65 + optionIndex)}</span>
            <span>${escapeHtml(option)}</span>
          </button>`;
      }).join("");
      const explanation = selected !== undefined && item.explanation
        ? `<p class="mcq-explanation">${escapeHtml(item.explanation)}</p>`
        : "";
      return `
        <div class="mcq-card">
          <div class="mcq-question"><span class="qa-number">Q${index + 1}</span><span>${escapeHtml(item.question || "")}</span></div>
          <div class="mcq-options">${options}</div>
          ${explanation}
        </div>`;
    }).join("")}</div>`;
  }

  if (kind === "flashcards") {
    if (!Array.isArray(data) || !data.length) return '<div class="list-empty">No flashcards were generated.</div>';
    return `<div class="flashcard-grid">${data.map((card) => `
      <button class="flashcard" type="button" aria-label="Flip flashcard">
        <span class="flashcard-inner">
          <span class="flashcard-face flashcard-front">
            <strong>${escapeHtml(card.front || "")}</strong>
            <span>Click to reveal</span>
          </span>
          <span class="flashcard-face flashcard-back">
            <small>${escapeHtml(card.back || "")}</small>
            <span>Answer</span>
          </span>
        </span>
      </button>`).join("")}</div>`;
  }

  return '<div class="list-empty">No study material is available.</div>';
}

function studyJobTitle() {
  const job = state.currentJob || {};
  return (job.result && job.result.title) || job.title || "Clipsum video";
}

function studyFileBase(kind) {
  const slug = studyJobTitle().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60);
  const label = (STUDY_LABELS[kind] || "study").toLowerCase().replace(/[^a-z0-9]+/g, "-");
  return `${slug || "clipsum"}-${label}`;
}

/** Turns the generated set into plain text for copying or saving. */
function studyAsText(kind, data) {
  const label = STUDY_LABELS[kind] || "Study material";
  const heading = `${label} — ${studyJobTitle()}`;
  const rule = "=".repeat(Math.min(heading.length, 72));

  if (kind === "exam-notes") {
    return `${heading}\n${rule}\n\n${String(data || "").trim()}\n`;
  }

  const lines = [heading, rule, ""];
  const items = Array.isArray(data) ? data : [];

  items.forEach((item, index) => {
    if (kind === "flashcards") {
      lines.push(`${index + 1}. ${String(item.front || "").trim()}`);
      lines.push(`   Back: ${String(item.back || "").trim()}`);
    } else {
      lines.push(`${index + 1}. ${String(item.question || "").trim()}`);
      if (kind === "viva-questions") {
        lines.push(`   Answer: ${String(item.answer || "").trim()}`);
      } else {
        (item.options || []).forEach((option, optionIndex) => {
          lines.push(`   ${String.fromCharCode(65 + optionIndex)}) ${String(option)}`);
        });
        const correct = Number(item.correct_index);
        const options = Array.isArray(item.options) ? item.options : [];
        const letter = Number.isInteger(correct) && options[correct] !== undefined
          ? String.fromCharCode(65 + correct)
          : "see explanation";
        lines.push(`   Answer: ${letter}`);
        if (item.explanation) lines.push(`   Why: ${String(item.explanation).trim()}`);
      }
    }
    lines.push("");
  });

  return lines.join("\n");
}

function saveBlob(filename, blob) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function downloadStudyText(kind) {
  const jobId = state.currentJobId;
  const data = state.study[jobId]?.[kind];
  if (data === undefined || data === null) {
    toast("Generate this study set first.", "warning");
    return;
  }
  saveBlob(`${studyFileBase(kind)}.txt`, new Blob([studyAsText(kind, data)], { type: "text/plain;charset=utf-8" }));
  toast(`${STUDY_LABELS[kind] || "Study material"} saved as .txt.`, "success", "check");
}

async function downloadStudyPdf(kind) {
  const jobId = state.currentJobId;
  const data = state.study[jobId]?.[kind];
  if (data === undefined || data === null) {
    toast("Generate this study set first.", "warning");
    return;
  }

  try {
    const response = await fetch(`/api/jobs/${jobId}/study/export/pdf`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, text: studyAsText(kind, data) }),
    });
    if (!response.ok) {
      const detail = await response.json().catch(() => ({}));
      throw new Error(detail.detail || `Could not build the PDF (${response.status}).`);
    }
    saveBlob(`${studyFileBase(kind)}.pdf`, await response.blob());
    toast(`${STUDY_LABELS[kind] || "Study material"} saved as PDF.`, "success", "check");
  } catch (error) {
    toast(error.message || "Could not build the PDF.", "error");
  }
}

async function generateStudy(kind, force = false) {
  const job = state.currentJob;
  if (!job || state.studyBusy) return;
  const jobId = job.id;

  if (!force && state.study[jobId]?.[kind] !== undefined) {
    state.studyActive[jobId] = kind;
    renderStudy(jobId);
    return;
  }

  state.studyBusy = true;
  state.studyActive[jobId] = kind;
  state.studyErrors[jobId] = state.studyErrors[jobId] || {};
  delete state.studyErrors[jobId][kind];
  if (kind === "mcq") state.mcqAnswers[jobId] = {};

  const card = $(`.study-card[data-study="${kind}"]`);
  card?.classList.add("is-loading");
  renderStudy(jobId);

  try {
    const response = await api(`/api/jobs/${jobId}/study`, {
      method: "POST",
      body: { kind, backend: state.backend },
    });
    state.study[jobId] = state.study[jobId] || {};
    state.study[jobId][kind] = response.data;
    state.studyActive[jobId] = kind;
    toast(`${STUDY_LABELS[kind] || "Study material"} ready.`, "success");
  } catch (error) {
    state.studyErrors[jobId][kind] = error.message;
    toast(error.message, "error");
  } finally {
    state.studyBusy = false;
    card?.classList.remove("is-loading");
    if (state.currentJobId === jobId) renderStudy(jobId);
  }
}

/* =============================================================================
   Copy helpers
   ============================================================================= */
async function copyText(text, message) {
  const value = String(text || "");
  if (!value) {
    toast("There is nothing to copy yet.", "warning");
    return;
  }
  try {
    await navigator.clipboard.writeText(value);
    toast(message, "success", "check");
  } catch {
    const textarea = document.createElement("textarea");
    textarea.value = value;
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    try {
      document.execCommand("copy");
      toast(message, "success", "check");
    } catch {
      toast("Could not copy to the clipboard.", "error");
    } finally {
      textarea.remove();
    }
  }
}

/* =============================================================================
   Settings dialog
   ============================================================================= */
function openSettings() {
  const dialog = $("#settingsDialog");
  if (!dialog) return;
  setBackend(state.backend, false);
  setSummaryMode(state.summaryMode, false);
  setTheme(state.theme, false);
  if (typeof dialog.showModal === "function") dialog.showModal();
  else dialog.setAttribute("open", "");
}

function closeSettings() {
  const dialog = $("#settingsDialog");
  if (!dialog) return;
  if (typeof dialog.close === "function") dialog.close();
  else dialog.removeAttribute("open");
}

async function signOut() {
  try {
    await api("/api/logout", { method: "POST" });
  } catch {
    /* the session may already be gone */
  }
  window.location.replace("/login");
}

/* =============================================================================
   File selection
   ============================================================================= */
function setSelectedFile(file) {
  if (!file) return;
  const extension = file.name.includes(".") ? file.name.split(".").pop().toLowerCase() : "";
  const allowed = state.config?.allowed_extensions || ["mp4", "mov", "webm", "mkv", "avi"];
  if (!allowed.includes(extension)) {
    toast(`Unsupported file type. Use: ${allowed.join(", ").toUpperCase()}.`, "error");
    return;
  }
  const maxBytes = (state.config?.max_upload_mb || 500) * 1024 * 1024;
  if (file.size > maxBytes) {
    toast(`File is too large. Limit: ${state.config?.max_upload_mb || 500} MB.`, "error");
    return;
  }

  state.selectedFile = file;
  const selected = $("#selectedFile");
  const name = $("#selectedFileName");
  const meta = $("#selectedFileMeta");
  const button = $("#analyzeUploadBtn");
  if (selected) selected.hidden = false;
  if (name) name.textContent = file.name;
  if (meta) meta.textContent = `${formatBytes(file.size)} · ready to analyze`;
  if (button) button.disabled = false;
}

function clearSelectedFile() {
  state.selectedFile = null;
  const input = $("#fileInput");
  if (input) input.value = "";
  const selected = $("#selectedFile");
  if (selected) selected.hidden = true;
  const button = $("#analyzeUploadBtn");
  if (button) button.disabled = true;
}

/* =============================================================================
   Event bindings
   ============================================================================= */
function bindEvents() {
  $("#brandHome")?.addEventListener("click", (event) => {
    event.preventDefault();
    showDashboard();
  });
  $("#newAnalysisBtn")?.addEventListener("click", () => goNewAnalysis());
  $("#focusNew")?.addEventListener("click", () => goNewAnalysis());
  $("#scrollLibrary")?.addEventListener("click", () => showDashboard({ library: true }));
  $("#refreshLibrary")?.addEventListener("click", () => loadJobs());
  $("#refreshJobs")?.addEventListener("click", () => loadJobs());
  $("#backToDashboard")?.addEventListener("click", () => showDashboard());
  $("#retryBtn")?.addEventListener("click", () => goNewAnalysis());

  $$(".nav-item").forEach((item) => {
    item.addEventListener("click", (event) => {
      event.preventDefault();
      const target = item.dataset.nav;
      if (target === "library") {
        showDashboard({ library: true });
        setActiveNav("library");
      } else if (target === "study") {
        if (state.currentJob?.status === "complete") {
          showResult(state.currentJob);
          activateToolTab("study");
          setActiveNav("study");
        } else {
          toast("Analyze a video first to unlock study tools.", "warning");
          goNewAnalysis();
        }
      } else {
        showDashboard();
      }
    });
  });

  $("#mobileMenu")?.addEventListener("click", openSidebar);
  $("#sidebarClose")?.addEventListener("click", closeSidebar);
  $("#sidebarBackdrop")?.addEventListener("click", closeSidebar);

  $$(".source-tab").forEach((tab) => {
    tab.addEventListener("click", () => selectSourceTab(tab.dataset.source));
  });
  $$("[data-sample]").forEach((button) => {
    button.addEventListener("click", () => {
      const input = $("#youtubeUrl");
      if (input) {
        input.value = button.dataset.sample;
        input.focus();
      }
    });
  });
  $("#analyzeUrlBtn")?.addEventListener("click", startUrlJob);
  $("#youtubeUrl")?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") startUrlJob();
  });

  const dropzone = $("#dropzone");
  const fileInput = $("#fileInput");
  dropzone?.addEventListener("click", () => fileInput?.click());
  dropzone?.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      fileInput?.click();
    }
  });
  ["dragenter", "dragover"].forEach((name) => {
    dropzone?.addEventListener(name, (event) => {
      event.preventDefault();
      dropzone.classList.add("dragging");
    });
  });
  ["dragleave", "drop"].forEach((name) => {
    dropzone?.addEventListener(name, (event) => {
      event.preventDefault();
      dropzone.classList.remove("dragging");
    });
  });
  dropzone?.addEventListener("drop", (event) => {
    const file = event.dataTransfer?.files?.[0];
    if (file) setSelectedFile(file);
  });
  fileInput?.addEventListener("change", () => {
    const file = fileInput.files?.[0];
    if (file) setSelectedFile(file);
  });
  $("#clearFileBtn")?.addEventListener("click", clearSelectedFile);
  $("#analyzeUploadBtn")?.addEventListener("click", startUploadJob);

  $$("#summaryModes [data-mode], #settingsModes [data-mode]").forEach((button) => {
    button.addEventListener("click", () => setSummaryMode(button.dataset.mode));
  });

  $("#backendSelect")?.addEventListener("change", (event) => setBackend(event.target.value));
  $("#settingsBackend")?.addEventListener("change", (event) => setBackend(event.target.value));
  $("#themeToggle")?.addEventListener("click", () => setTheme(state.theme === "dark" ? "light" : "dark"));
  $("#themeToggleTop")?.addEventListener("click", () => setTheme(state.theme === "dark" ? "light" : "dark"));
  $$(".appearance-btn").forEach((button) => {
    button.addEventListener("click", () => setTheme(button.dataset.themeChoice));
  });

  $("#settingsBtn")?.addEventListener("click", openSettings);
  $("#engineSettings")?.addEventListener("click", openSettings);
  $("#avatarBtn")?.addEventListener("click", openSettings);
  $("#closeSettings")?.addEventListener("click", closeSettings);
  $("#doneSettings")?.addEventListener("click", closeSettings);
  $("#logoutBtn")?.addEventListener("click", signOut);
  $("#settingsDialog")?.addEventListener("click", (event) => {
    if (event.target === $("#settingsDialog")) closeSettings();
  });

  $("#recentList")?.addEventListener("click", (event) => {
    const item = event.target.closest("[data-job-id]");
    if (item) selectJob(item.dataset.jobId);
  });
  $("#libraryList")?.addEventListener("click", (event) => {
    const deleteButton = event.target.closest("[data-delete-id]");
    if (deleteButton) {
      event.stopPropagation();
      deleteJob(deleteButton.dataset.deleteId);
      return;
    }
    const item = event.target.closest("[data-job-id]");
    if (item) selectJob(item.dataset.jobId);
  });
  $("#libraryList")?.addEventListener("keydown", (event) => {
    const deleteButton = event.target.closest("[data-delete-id]");
    if (deleteButton && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      deleteJob(deleteButton.dataset.deleteId);
    }
  });

  $$(".tool-tab").forEach((tab) => {
    tab.addEventListener("click", () => activateToolTab(tab.dataset.tab));
  });

  $("#transcriptSearch")?.addEventListener("input", debounce((event) => {
    state.transcriptFilter = event.target.value;
    renderTranscript();
  }, 120));

  $("#copySummaryBtn")?.addEventListener("click", () => {
    copyText(state.currentJob?.result?.summary, "Summary copied to the clipboard.");
  });
  $("#copyTranscriptBtn")?.addEventListener("click", () => {
    copyText(state.currentJob?.result?.transcript, "Transcript copied to the clipboard.");
  });

  $("#chatForm")?.addEventListener("submit", (event) => {
    event.preventDefault();
    const input = $("#chatInput");
    const question = input?.value || "";
    if (input) input.value = "";
    sendChat(question);
  });
  $("#chatSuggestions")?.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    const input = $("#chatInput");
    if (input) input.value = "";
    sendChat(button.textContent.trim());
  });

  $$(".study-card").forEach((card) => {
    card.addEventListener("click", () => generateStudy(card.dataset.study));
  });
  $("#studyOutput")?.addEventListener("click", (event) => {
    const jobId = state.currentJobId;
    if (!jobId) return;

    const copyStudy = event.target.closest("[data-study-copy]");
    if (copyStudy) {
      const active = state.studyActive[jobId];
      const data = active ? state.study[jobId]?.[active] : null;
      if (active && data !== undefined && data !== null) {
        copyText(studyAsText(active, data), "Study material copied.");
      }
      return;
    }

    const txtStudy = event.target.closest("[data-study-txt]");
    if (txtStudy) {
      const active = state.studyActive[jobId];
      if (active) downloadStudyText(active);
      return;
    }

    const pdfStudy = event.target.closest("[data-study-pdf]");
    if (pdfStudy) {
      const active = state.studyActive[jobId];
      if (active) downloadStudyPdf(active);
      return;
    }

    const regenerate = event.target.closest("[data-study-regenerate]");
    if (regenerate) {
      const active = state.studyActive[jobId];
      if (active) generateStudy(active, true);
      return;
    }

    const option = event.target.closest(".mcq-option");
    if (option) {
      const questionIndex = Number(option.dataset.mcqQ);
      const optionIndex = Number(option.dataset.mcqOpt);
      state.mcqAnswers[jobId] = state.mcqAnswers[jobId] || {};
      state.mcqAnswers[jobId][questionIndex] = optionIndex;
      renderStudy(jobId);
      return;
    }

    const flashcard = event.target.closest(".flashcard");
    if (flashcard) {
      flashcard.classList.toggle("flipped");
    }
  });

  document.addEventListener("click", (event) => {
    const seek = event.target.closest("[data-seek]");
    if (seek) {
      event.preventDefault();
      seekTo(Number(seek.dataset.seek) || 0);
    }
  });

  document.addEventListener("keydown", (event) => {
    const target = event.target;
    const typing = target instanceof HTMLElement && (
      target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.tagName === "SELECT" || target.isContentEditable
    );
    if (event.key === "Escape") {
      closeSidebar();
    }
    if (!typing && (event.key === "n" || event.key === "N") && !event.metaKey && !event.ctrlKey && !event.altKey) {
      event.preventDefault();
      goNewAnalysis();
    }
  });

  window.addEventListener("hashchange", () => {
    const jobId = new URLSearchParams(location.hash.slice(1)).get("job");
    if (jobId && jobId !== state.currentJobId) selectJob(jobId);
    else if (!jobId && !$("#dashboardView")?.hidden) showDashboard();
  });
}

/* =============================================================================
   Boot
   ============================================================================= */
async function init() {
  let savedTheme = "dark";
  try { savedTheme = localStorage.getItem("clipsum-theme") || "dark"; } catch { /* ignore */ }
  setTheme(savedTheme, false);
  bindEvents();

  try {
    const [config, jobsData] = await Promise.all([api("/api/config"), api("/api/jobs")]);
    state.config = config;
    state.jobs = jobsData.jobs || [];

    const displayName = config.user || "Clipsum";
    const avatar = $("#avatarBtn");
    if (avatar) avatar.textContent = displayName.charAt(0).toUpperCase();
    const sessionUser = $("#sessionUser");
    if (sessionUser) sessionUser.textContent = displayName;

    let savedBackend = null;
    let savedMode = null;
    try {
      savedBackend = localStorage.getItem("clipsum-backend");
      savedMode = localStorage.getItem("clipsum-summary");
    } catch { /* ignore */ }

    setBackend(savedBackend || config.default_backend || "gemini", false);
    setSummaryMode(savedMode || config.default_summary_mode || "medium", false);
    applyConfig();
    renderStats();
    renderRecent();
    renderLibrary();
    const navCount = $("#navCount");
    if (navCount) navCount.textContent = String(state.jobs.length);
    setApiStatus(true);

    const jobId = new URLSearchParams(location.hash.slice(1)).get("job");
    if (jobId) selectJob(jobId);
  } catch (error) {
    setApiStatus(false);
    toast("Could not reach the Clipsum API. Start the server with python app.py.", "error");
  }
}

document.addEventListener("DOMContentLoaded", init);
