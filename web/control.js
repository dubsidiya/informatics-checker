const els = {
  student: document.getElementById("student"),
  start: document.getElementById("start"),
  status: document.getElementById("status"),
  clock: document.getElementById("clock"),
  paper: document.getElementById("paper"),
  switcher: document.getElementById("task-switch"),
  taskView: document.getElementById("task-view"),
  stdin: document.getElementById("stdin"),
  fileNote: document.getElementById("file-note"),
  output: document.getElementById("output"),
  run: document.getElementById("run"),
  timer: document.getElementById("timer"),
  prev: document.getElementById("prev"),
  next: document.getElementById("next"),
  result: document.getElementById("result"),
};

const TOKEN_KEY = "control-token";
const PY_WORDS = ["False", "None", "True", "and", "as", "assert", "break", "class", "continue", "def", "elif", "else", "except", "finally", "for", "from", "global", "if", "import", "in", "is", "lambda", "not", "or", "pass", "raise", "return", "try", "while", "with", "yield", "abs", "all", "any", "bin", "bool", "dict", "enumerate", "filter", "float", "input", "int", "len", "list", "map", "max", "min", "open", "ord", "pow", "print", "range", "reversed", "round", "set", "sorted", "str", "sum", "tuple", "zip"];

let csrf = "";
let token = "";
let tasks = [];
let current = 0;
let answers = {};
let drafts = {};
let marks = {};
let editor = null;
let silent = false;
let locked = false;
let finished = false;
let deadline = 0;
let clockOffset = 0;
let clockHandle = null;
let finishing = false;
const fileCache = new Map();

function readCookie(name) {
  const parts = document.cookie.split(";").map((item) => item.trim());
  for (const part of parts) {
    if (part.startsWith(`${name}=`)) return decodeURIComponent(part.slice(name.length + 1));
  }
  return "";
}

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function headers() {
  const extra = { "Content-Type": "application/json" };
  const key = csrf || readCookie("student_csrf");
  if (key) extra["X-CSRF-Token"] = key;
  return extra;
}

function setStatus(text) {
  els.status.textContent = text || "";
}

function draftStorageKey() {
  return `control-code:${token}`;
}

function answerStorageKey() {
  return `control-answers:${token}`;
}

function progressStorageKey() {
  return `control-progress:${token}`;
}

function loadDrafts() {
  try {
    const stored = JSON.parse(localStorage.getItem(draftStorageKey()) || "{}");
    return stored && typeof stored === "object" ? stored : {};
  } catch (error) {
    return {};
  }
}

function saveDrafts() {
  if (!token) return;
  localStorage.setItem(draftStorageKey(), JSON.stringify(drafts));
}

function loadAnswers() {
  try {
    const stored = JSON.parse(localStorage.getItem(answerStorageKey()) || "{}");
    return stored && typeof stored === "object" ? stored : {};
  } catch (error) {
    return {};
  }
}

function saveAnswers() {
  if (!token) return;
  localStorage.setItem(answerStorageKey(), JSON.stringify(answers));
}

let progressTimer = null;

function loadProgressBlob() {
  try {
    const stored = JSON.parse(localStorage.getItem(progressStorageKey()) || "null");
    if (stored && typeof stored === "object") return stored;
  } catch (error) {
    /* keep the empty draft */
  }
  return { answers: loadAnswers(), drafts: loadDrafts(), current: 0, savedAt: 0 };
}

function readAnswerFields() {
  if (!els.taskView || locked) return;
  const fields = [...els.taskView.querySelectorAll("input[name]")];
  if (!fields.length) return;
  if (fields.some((field) => field.dataset.part)) {
    const bag = {};
    fields.forEach((field) => {
      if (field.dataset.part) bag[field.dataset.part] = field.value;
    });
    answers[fields[0].name] = bag;
    return;
  }
  answers[fields[0].name] = fields[0].value;
}

function snapshotProgress() {
  readAnswerFields();
  if (editor && tasks[current] && !silent) {
    drafts[tasks[current].id] = { code: editor.getValue(), stdin: els.stdin.value };
  }
  return {
    answers,
    drafts,
    current,
    savedAt: Date.now(),
  };
}

function sendProgress(progress, keepalive) {
  if (!token) return;
  localStorage.setItem(progressStorageKey(), JSON.stringify(progress));
  saveAnswers();
  saveDrafts();
  fetch("/api/control/progress", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify(Object.assign({ token }, progress)),
    keepalive: Boolean(keepalive),
  }).catch(() => {});
}

function persistProgress() {
  if (!token || locked || finished) return;
  const progress = snapshotProgress();
  clearTimeout(progressTimer);
  progressTimer = setTimeout(() => sendProgress(progress, false), 300);
}

function flushProgress() {
  if (!token || locked || finished) return;
  clearTimeout(progressTimer);
  sendProgress(snapshotProgress(), true);
}

function pickProgress(remote) {
  const local = loadProgressBlob();
  const remoteAt = remote && Number(remote.savedAt) || 0;
  const localAt = Number(local.savedAt) || 0;
  return localAt > remoteAt ? local : (remote || local);
}

function formatLeft(ms) {
  const total = Math.max(0, Math.ceil(ms / 1000));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  return [hours, minutes, seconds].map((part) => String(part).padStart(2, "0")).join(":");
}

function remainingMs() {
  return deadline - (Date.now() + clockOffset);
}

function stopClock() {
  clearInterval(clockHandle);
  clockHandle = null;
}

function renderClock() {
  if (!els.clock) return;
  if (finished) {
    els.clock.textContent = "Сдано";
    els.clock.classList.remove("is-late");
    return;
  }
  const left = remainingMs();
  els.clock.textContent = formatLeft(left);
  els.clock.classList.toggle("is-late", left <= 10 * 60 * 1000);
  if (left <= 0) finishByTimer();
}

function armTimer(data) {
  clockOffset = Number(data.now || Date.now()) - Date.now();
  deadline = Number(data.deadline || Date.now());
  stopClock();
  renderClock();
  if (!finished) clockHandle = setInterval(renderClock, 250);
}

function editorTheme() {
  const explicit = document.documentElement.getAttribute("data-theme");
  const dark = explicit === "dark" || (!explicit && window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
  return dark ? "material" : "default";
}

function pythonHint(cm) {
  const cursor = cm.getCursor();
  const tokenAt = cm.getTokenAt(cursor);
  const prefix = (tokenAt.string || "").slice(0, cursor.ch - tokenAt.start);
  if (!/^[A-Za-z_]\w*$/.test(prefix)) return null;
  const list = PY_WORDS.filter((word) => word.startsWith(prefix) && word !== prefix);
  return { list, from: CodeMirror.Pos(cursor.line, tokenAt.start), to: cursor };
}

function ensureEditor() {
  if (editor) {
    editor.setOption("theme", editorTheme());
    editor.refresh();
    return;
  }
  editor = CodeMirror.fromTextArea(document.getElementById("code"), {
    mode: { name: "python", version: 3 },
    theme: editorTheme(),
    lineNumbers: true,
    indentUnit: 4,
    tabSize: 4,
    indentWithTabs: false,
    lineWrapping: true,
    matchBrackets: true,
    autoCloseBrackets: { pairs: "()[]{}''\"\"", explode: "[]{}" },
    styleActiveLine: true,
    foldGutter: true,
    gutters: ["CodeMirror-linenumbers", "CodeMirror-foldgutter"],
    extraKeys: {
      "Ctrl-Space": "autocomplete",
      "Alt-Space": "autocomplete",
      "Ctrl-/": "toggleComment",
      "Cmd-/": "toggleComment",
      "Ctrl-Enter": () => runCode(),
      "Cmd-Enter": () => runCode(),
      Tab(cm) {
        if (cm.somethingSelected()) return cm.execCommand("indentMore");
        cm.execCommand("insertSoftTab");
      },
    },
  });
  editor.on("change", () => {
    if (silent || !tasks[current]) return;
    rememberDraft();
    persistProgress();
  });
  editor.on("inputRead", (cm, change) => {
    if (cm.state.completionActive) return;
    const typed = change.text[0] || "";
    if (!/[A-Za-z_]/.test(typed)) return;
    const tokenAt = cm.getTokenAt(cm.getCursor());
    if ((tokenAt.string || "").length >= 2 && tokenAt.type !== "comment" && tokenAt.type !== "string") {
      cm.showHint({ completeSingle: false, hint: pythonHint });
    }
  });
}

function starter(task) {
  if (task.file) {
    return `# Черновик. На оценку не влияет.\n# Файл задачи уже лежит рядом и открывается по имени.\nnums = [int(x) for x in open("${task.file}").read().split()]\nprint(len(nums))\n`;
  }
  return "# Черновик. На оценку не влияет.\n\n";
}

function rememberDraft() {
  const task = tasks[current];
  if (!task || !editor) return;
  drafts[task.id] = { code: editor.getValue(), stdin: els.stdin.value };
  saveDrafts();
}

function applyDraft(task) {
  const saved = drafts[task.id] || {};
  silent = true;
  editor.setValue(typeof saved.code === "string" ? saved.code : starter(task));
  silent = false;
  els.stdin.value = typeof saved.stdin === "string" ? saved.stdin : "";
  els.output.textContent = "Здесь появится вывод программы.";
  els.timer.textContent = "Время: —";
  els.fileNote.textContent = task.file
    ? `При запуске файл задачи доступен как open("${task.file}").`
    : "К этой задаче файла нет. Можно читать данные через input().";
}

function renderTabs() {
  els.switcher.innerHTML = tasks.map((task, index) => {
    const mark = marks[task.id];
    const state = mark && mark.ok === true ? "is-right" : mark && mark.ok === false ? "is-wrong" : "";
    return `<button type="button" class="control-tab ${state}" data-index="${index}" aria-pressed="${index === current}" aria-label="Задача ${index + 1}. ${escapeHtml(task.title)}">${index + 1}</button>`;
  }).join("");
  els.prev.disabled = current === 0;
  els.next.disabled = current === tasks.length - 1;
  if (els.run) els.run.disabled = locked;
  if (editor) editor.setOption("readOnly", locked);
  const submit = els.paper.querySelector("button[type=submit]");
  if (submit) submit.disabled = locked;
}

function renderTask() {
  const task = tasks[current];
  const mark = marks[task.id];
  const taskOk = mark && mark.ok === true;
  const taskBad = mark && mark.ok === false;
  const file = task.file
    ? `<p><a href="/api/control/file/${encodeURIComponent(task.file)}">Скачать файл к задаче</a></p>`
    : "";
  const saved = answers[task.id];
  const fields = Array.isArray(task.parts) && task.parts.length
    ? task.parts.map((part, index) => {
      const partOk = mark && Array.isArray(mark.parts) ? mark.parts[index] : null;
      const state = partOk === true ? " is-right" : partOk === false ? " is-wrong" : "";
      const value = saved && typeof saved === "object" ? saved[part.key] || "" : "";
      const partMark = partOk === true ? "Верно" : partOk === false ? "Неверно" : "";
      return `<label class="control-field${state}">
        <span>${escapeHtml(part.label)}. ${escapeHtml(part.hint)}</span>
        <div class="control-prompt">${escapeHtml(part.prompt)}</div>
        <input name="${escapeHtml(task.id)}" data-part="${escapeHtml(part.key)}" type="text" inputmode="text" autocomplete="off" spellcheck="false" value="${escapeHtml(value)}"${locked ? " disabled" : ""}>
        <p class="control-mark"${partMark ? "" : " hidden"}>${partMark}</p>
      </label>`;
    }).join("")
    : `<label class="control-field${taskOk ? " is-right" : ""}${taskBad ? " is-wrong" : ""}">
        <span>${escapeHtml(task.hint)}. Это поле идёт в зачёт</span>
        <input name="${escapeHtml(task.id)}" type="text" inputmode="text" autocomplete="off" spellcheck="false" value="${escapeHtml(typeof saved === "string" ? saved : "")}"${locked ? " disabled" : ""}>
        <p class="control-mark"${mark ? "" : " hidden"}>${taskOk ? "Верно" : "Неверно"}</p>
      </label>`;
  els.taskView.className = `panel control-task${taskOk ? " is-right" : ""}${taskBad ? " is-wrong" : ""}`;
  els.taskView.innerHTML = `
    <p class="eyebrow">${escapeHtml(task.topic)} · задача ${current + 1} из ${tasks.length}</p>
    <h2>${escapeHtml(task.title)}</h2>
    <div class="control-statement">${escapeHtml(task.statement)}</div>
    ${file}
    ${fields}`;
  applyDraft(task);
  renderTabs();
  editor.refresh();
}

function showTask(index) {
  if (!tasks.length) return;
  rememberDraft();
  readAnswerFields();
  current = Math.max(0, Math.min(tasks.length - 1, index));
  renderTask();
  persistProgress();
}

async function ensureSession() {
  const name = els.student.value.trim();
  if (!name) {
    setStatus("Сначала напиши имя.");
    els.student.focus();
    return false;
  }
  const response = await fetch("/api/student/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ student: name }),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    setStatus(data.detail || "Не удалось записать имя.");
    return false;
  }
  csrf = data.csrf || readCookie("student_csrf");
  localStorage.setItem("student", name);
  return true;
}

function showScore(data) {
  const verdict = data.passed ? "Сдал" : "Не сдал";
  els.result.className = `panel result ${data.passed ? "is-pass" : "is-fail"}`;
  els.result.innerHTML = `
      <p class="verdict">${verdict}</p>
      <div class="control-score">
        <p><span>Балл</span><strong>${data.score} из ${data.total}</strong></p>
        <p><span>Верных задач</span><strong>${data.percent}%</strong></p>
      </div>
      <p class="muted">${data.expired ? "Время вышло, работа проверена." : "Зачёт ставится от 80%. Код в редакторе в балл не входит."}</p>`;
}

function showVariant(data) {
  const same = token && token === data.token;
  token = data.token;
  tasks = data.tasks || [];
  if (!same) {
    const progress = pickProgress(data.progress);
    answers = progress.answers && typeof progress.answers === "object" ? progress.answers : {};
    drafts = progress.drafts && typeof progress.drafts === "object" ? progress.drafts : {};
    current = Math.max(0, Math.min(Math.max(tasks.length - 1, 0), Number(progress.current) || 0));
    marks = {};
    finished = false;
    locked = false;
  }
  localStorage.setItem(TOKEN_KEY, token);
  els.paper.classList.remove("hidden");
  ensureEditor();
  if (data.finished && Array.isArray(data.results)) {
    finished = true;
    locked = true;
    marks = {};
    data.results.forEach((item) => {
      marks[item.id] = item.ok;
    });
    renderTask();
    showScore(data);
    stopClock();
    renderClock();
    setStatus("Контрольная уже сдана.");
    return;
  }
  renderTask();
  armTimer(data);
  setStatus("4 часа с запуска. Код можно запускать сколько угодно, в зачёт идёт поле ответа.");
  if (data.expired || remainingMs() <= 0) finishByTimer();
}

async function loadVariant(fresh, restart) {
  if (!(await ensureSession())) return;
  els.start.disabled = true;
  setStatus(fresh ? "Собираю вариант…" : "Открываю вариант…");
  const path = fresh ? "/api/control/start" : "/api/control/resume";
  const body = fresh ? { restart: Boolean(restart) } : { token: localStorage.getItem(TOKEN_KEY) || "" };
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: headers(),
      body: JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (!fresh) localStorage.removeItem(TOKEN_KEY);
      setStatus(data.detail || "Не удалось собрать вариант.");
      return;
    }
    showVariant(data);
  } catch (error) {
    setStatus("Нет связи с проверяльщиком.");
  } finally {
    els.start.disabled = false;
  }
}

function paint(results) {
  marks = {};
  results.forEach((item) => {
    marks[item.id] = item;
  });
  renderTask();
}

function collectAnswers() {
  readAnswerFields();
  const payload = {};
  tasks.forEach((task) => {
    payload[task.id] = answers[task.id] || (task.parts ? {} : "");
  });
  return payload;
}

els.paper.addEventListener("input", (event) => {
  if (locked || !event.target.name) return;
  readAnswerFields();
  persistProgress();
});
els.stdin.addEventListener("input", () => {
  if (!locked) persistProgress();
});

els.switcher.addEventListener("click", (event) => {
  const button = event.target.closest("[data-index]");
  if (!button) return;
  showTask(Number(button.dataset.index));
});
els.prev.addEventListener("click", () => showTask(current - 1));
els.next.addEventListener("click", () => showTask(current + 1));

async function submitGrade() {
  if (!token || finishing) return false;
  if (finished) return true;
  finishing = true;
  locked = true;
  finished = true;
  stopClock();
  renderClock();
  renderTask();
  const button = els.paper.querySelector("button[type=submit]");
  if (button) button.disabled = true;
  setStatus("Проверяю ответы…");
  try {
    if (!(await ensureSession())) {
      finished = false;
      locked = false;
      renderTask();
      if (remainingMs() > 0) armTimer({ now: Date.now() + clockOffset, deadline });
      return false;
    }
    const response = await fetch("/api/control/grade", {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({ token, answers: collectAnswers() }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      finished = false;
      locked = false;
      setStatus(data.detail || "Не удалось проверить.");
      renderTask();
      return false;
    }
    paint(data.results || []);
    showScore(data);
    setStatus(data.expired ? "Время вышло." : "");
    els.result.scrollIntoView({ behavior: "smooth", block: "nearest" });
    return true;
  } catch (error) {
    finished = false;
    locked = false;
    setStatus("Нет связи с проверяльщиком.");
    renderTask();
    return false;
  } finally {
    finishing = false;
    if (button && finished) button.disabled = true;
  }
}

function finishByTimer() {
  if (finished || finishing) return;
  setStatus("Время вышло. Проверяю ответы.");
  submitGrade();
}

els.paper.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!finished) submitGrade();
});

async function taskFile(task) {
  if (!task.file) return { filename: "", file: "" };
  if (fileCache.has(task.file)) return fileCache.get(task.file);
  const response = await fetch(`/api/control/file/${encodeURIComponent(task.file)}`);
  if (!response.ok) throw new Error("Не удалось подставить файл задачи.");
  const packed = { filename: task.file, file: await response.text() };
  fileCache.set(task.file, packed);
  return packed;
}

let timerHandle = null;
function startTimer() {
  const started = performance.now();
  els.timer.textContent = "Время: 0.0 с";
  timerHandle = setInterval(() => {
    els.timer.textContent = `Время: ${((performance.now() - started) / 1000).toFixed(1)} с`;
  }, 100);
}
function stopTimer(elapsedMs) {
  clearInterval(timerHandle);
  timerHandle = null;
  els.timer.textContent = Number.isFinite(elapsedMs) ? `Время: ${(elapsedMs / 1000).toFixed(3)} с` : "Время: —";
}

async function runCode() {
  const task = tasks[current];
  if (!task || !editor || locked || els.run.disabled) return;
  rememberDraft();
  els.run.disabled = true;
  startTimer();
  els.output.textContent = "Запускаю…";
  try {
    const uploaded = await taskFile(task);
    const response = await fetch("/api/playground", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        code: editor.getValue(),
        stdin: els.stdin.value,
        filename: uploaded.filename,
        file: uploaded.file,
      }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data.ok === false) {
      els.output.textContent = data.detail || "Не удалось запустить программу.";
      return;
    }
    const parts = [];
    if (data.stdout) parts.push(data.stdout);
    if (data.stderr) parts.push(data.stderr);
    if (data.detail) parts.push(data.detail);
    if (data.translation) parts.push(data.translation);
    els.output.textContent = parts.join("\n") || "Программа завершилась без вывода.";
    stopTimer(data.elapsed_ms);
  } catch (error) {
    els.output.textContent = error.message || "Не удалось связаться с сервером.";
  } finally {
    if (timerHandle) stopTimer();
    els.run.disabled = false;
  }
}

els.run.addEventListener("click", runCode);
els.start.addEventListener("click", () => loadVariant(true, finished));
document.getElementById("theme-toggle").addEventListener("click", () => {
  if (editor) setTimeout(() => editor.setOption("theme", editorTheme()), 0);
});

const leaveDialog = document.getElementById("leave");
const leaveStay = document.getElementById("leave-stay");
const leaveFinish = document.getElementById("leave-finish");
let pendingLeave = "";
let allowLeave = false;

function examLive() {
  return Boolean(token) && !finished && tasks.length > 0;
}

function askLeave(href) {
  pendingLeave = href || "";
  leaveDialog.classList.remove("hidden");
  leaveStay.focus();
}

function hideLeave() {
  pendingLeave = "";
  leaveDialog.classList.add("hidden");
}

leaveStay.addEventListener("click", hideLeave);
leaveFinish.addEventListener("click", async () => {
  leaveFinish.disabled = true;
  const href = pendingLeave;
  const ok = await submitGrade();
  leaveFinish.disabled = false;
  if (!ok) return;
  hideLeave();
  if (href) {
    allowLeave = true;
    location.href = href;
  }
});
document.addEventListener("click", (event) => {
  const link = event.target.closest("a[href]");
  if (!link || !examLive() || allowLeave) return;
  if (link.target === "_blank" || link.hasAttribute("download")) return;
  const url = new URL(link.href, location.href);
  if (url.origin === location.origin && (url.pathname === "/control" || url.pathname.startsWith("/api/control/file/"))) return;
  event.preventDefault();
  askLeave(url.href);
});
window.addEventListener("beforeunload", (event) => {
  if (!examLive() || allowLeave) return;
  flushProgress();
  event.preventDefault();
  event.returnValue = "";
});

els.student.value = localStorage.getItem("student") || "";
csrf = readCookie("student_csrf");
window.addEventListener("pagehide", flushProgress);
if (els.student.value && localStorage.getItem(TOKEN_KEY)) {
  loadVariant(false, false);
}
