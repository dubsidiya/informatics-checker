const els = {
  list: document.getElementById("task-list"),
  count: document.getElementById("task-count"),
  topics: document.getElementById("topic-filters"),
  levels: document.getElementById("level-filters"),
  level: document.getElementById("level"),
  title: document.getElementById("title"),
  statement: document.getElementById("statement"),
  input: document.getElementById("input-format"),
  output: document.getElementById("output-format"),
  examples: document.getElementById("examples"),
  fileBox: document.getElementById("file-box"),
  mistakeGuide: document.getElementById("mistake-guide"),
  readHelp: document.getElementById("read-help"),
  code: document.getElementById("code"),
  run: document.getElementById("run"),
  showResult: document.getElementById("show-result"),
  result: document.getElementById("result"),
  student: document.getElementById("student"),
  full: document.getElementById("editor-full"),
  cursor: document.getElementById("editor-cursor"),
  sig: document.getElementById("editor-sig"),
  keys: document.getElementById("editor-keys"),
  search: document.getElementById("task-search"),
  hideSolved: document.getElementById("hide-solved"),
  reset: document.getElementById("code-reset"),
  copy: document.getElementById("code-copy"),
  next: document.getElementById("next-task"),
  progress: document.getElementById("topic-progress"),
  progressLabel: document.getElementById("topic-progress-label"),
  progressBar: document.getElementById("topic-progress-bar"),
  examBar: document.getElementById("exam-bar"),
  examHeading: document.getElementById("exam-heading"),
  examStatus: document.getElementById("exam-status"),
  examExit: document.getElementById("exam-exit"),
  examSkip: document.getElementById("exam-skip"),
  startExam: document.getElementById("start-exam"),
  repeatErrors: document.getElementById("repeat-errors"),
  onboard: document.getElementById("onboard"),
  onboardOk: document.getElementById("onboard-ok"),
  coach: document.getElementById("coach"),
  coachTitle: document.getElementById("coach-title"),
  coachWhat: document.getElementById("coach-what"),
  coachSteps: document.getElementById("coach-steps"),
  coachWatch: document.getElementById("coach-watch"),
  tutor: document.getElementById("tutor"),
  tutorBody: document.getElementById("tutor-body"),
  tutorToggle: document.getElementById("tutor-toggle"),
  tutorOpen: document.getElementById("tutor-open"),
  tutorSees: document.getElementById("tutor-sees"),
  tutorDepth: document.getElementById("tutor-depth"),
  tutorNote: document.getElementById("tutor-note"),
  tutorChips: document.getElementById("tutor-chips"),
  tutorHistory: document.getElementById("tutor-history"),
  tutorLoading: document.getElementById("tutor-loading"),
  tutorSelection: document.getElementById("tutor-selection"),
  ideaSteps: document.getElementById("idea-steps"),
  ideaCover: document.getElementById("idea-cover"),
  ideaReveal: document.getElementById("idea-reveal"),
  ideaList: document.getElementById("idea-list"),
  ideaNext: document.getElementById("idea-next"),
  progressCard: document.getElementById("progress-card"),
  progressHeading: document.getElementById("progress-heading"),
  progressSummary: document.getElementById("progress-summary"),
  progressRecommendations: document.getElementById("progress-recommendations"),
  exportProgress: document.getElementById("export-progress"),
};

const LEVELS = ["все", "старт", "средне", "сложно"];
const PATH_TOPICS = [
  "ввод-вывод",
  "условия",
  "циклы",
  "числа",
  "строки",
  "списки",
  "поиск",
  "на пути к ЕГЭ",
];
let problems = [];
let topicCards = [];
let currentId = null;
let currentProblem = null;
let topicFilter = "все";
let levelFilter = "все";
let searchQuery = "";
let hideSolved = false;
let repeatErrorsMode = false;
let editor = null;
let openGen = 0;
let studentId = "";
let examId = null;
let examSolved = new Set();
const aliases = new Map();
let examMode = false;
let examTopic = "";
let examIds = [];
let examSkip = new Set();
let problemStats = {};
let solutionViewsByProblem = {};
let studentCsrf = "";
let solvedIds = new Set();
let sessionName = "";
let checkController = null;
let checkGeneration = 0;
let lastCheck = null;
let tutorBusy = false;
let tutorReviewReady = false;
let tutorChipKey = "";
let tutorChipPointer = false;
let tutorActiveAction = "";
let ideaStepsCache = [];
let ideaShown = 0;

const IS_MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
const PYTHON_WORDS = [
  "False", "None", "True", "and", "as", "assert", "break", "class", "continue",
  "def", "del", "elif", "else", "except", "finally", "for", "from", "global",
  "if", "import", "in", "is", "lambda", "not", "or", "pass", "raise", "return",
  "try", "while", "with", "yield",
  "abs", "all", "any", "bin", "bool", "chr", "dict", "enumerate", "filter",
  "float", "format", "hex", "input", "int", "isinstance", "len", "list", "map",
  "max", "min", "open", "ord", "pow", "print", "range", "reversed", "round",
  "set", "sorted", "str", "sum", "tuple", "zip",
  "itertools", "product", "permutations", "combinations",
  "functools", "lru_cache", "ipaddress", "ip_address", "ip_network",
  "collections", "Counter", "defaultdict", "string", "ascii_uppercase", "math",
];
const KEYWORDS = new Set([
  "False", "None", "True", "and", "as", "assert", "break", "class", "continue",
  "def", "del", "elif", "else", "except", "finally", "for", "from", "global",
  "if", "import", "in", "is", "lambda", "not", "or", "pass", "raise", "return",
  "try", "while", "with", "yield",
]);
const LIST_METHODS = ["append", "clear", "copy", "count", "extend", "index", "insert", "pop", "remove", "reverse", "sort"];
const STR_METHODS = [
  "count", "endswith", "find", "format", "index", "isalnum", "isalpha", "isdigit",
  "join", "lower", "lstrip", "replace", "rfind", "rjust", "rstrip", "split",
  "startswith", "strip", "upper", "zfill",
];
const DICT_METHODS = ["get", "items", "keys", "pop", "setdefault", "update", "values"];
const SET_METHODS = ["add", "discard", "intersection", "remove", "union", "update"];
const FILE_METHODS = ["close", "read", "readline", "readlines"];
const ALL_METHODS = [...new Set([...LIST_METHODS, ...STR_METHODS, ...DICT_METHODS, ...SET_METHODS, ...FILE_METHODS])];
const SNIPPETS = [
  { label: "for", snippet: "for i in range(|):\n    " },
  { label: "for-enum", snippet: "for i, x in enumerate(|):\n    " },
  { label: "while", snippet: "while |:\n    " },
  { label: "if", snippet: "if |:\n    " },
  { label: "elif", snippet: "elif |:\n    " },
  { label: "else", snippet: "else:\n    |" },
  { label: "def", snippet: "def |():\n    " },
  { label: "try", snippet: "try:\n    |\nexcept Exception:\n    " },
  { label: "with", snippet: "with open(|) as f:\n    " },
  { label: "print", snippet: "print(|)" },
  { label: "input", snippet: "input()" },
  { label: "int-input", snippet: "int(input())" },
  { label: "map-input", snippet: "list(map(int, input().split()))" },
  { label: "open", snippet: "open(|)" },
  { label: "lru", snippet: "@lru_cache(None)\ndef f(|):\n    " },
];
const SIGNATURES = {
  print: "print(*values, sep=' ', end='\\n')",
  input: "input(prompt='')",
  range: "range(stop)  или  range(start, stop, step=1)",
  open: "open(file, mode='r')",
  int: "int(x, base=10)",
  enumerate: "enumerate(iterable, start=0)",
  round: "round(number, ndigits=None)",
  sorted: "sorted(iterable, reverse=False)",
  map: "map(function, iterable)",
  zip: "zip(*iterables)",
  max: "max(iterable)  или  max(a, b, ...)",
  min: "min(iterable)  или  min(a, b, ...)",
  sum: "sum(iterable, start=0)",
  len: "len(obj)",
  abs: "abs(x)",
  pow: "pow(base, exp, mod=None)",
  lru_cache: "lru_cache(maxsize=None)",
  product: "product(*iterables, repeat=1)",
  permutations: "permutations(iterable, r=None)",
  combinations: "combinations(iterable, r)",
  split: "str.split(sep=None)",
  replace: "str.replace(old, new)",
  append: "list.append(x)",
  ip_network: "ip_network(address, strict=True)",
  ip_address: "ip_address(address)",
};

function readCookie(name) {
  const parts = document.cookie.split(";").map((item) => item.trim());
  for (const part of parts) {
    if (part.startsWith(`${name}=`)) {
      return decodeURIComponent(part.slice(name.length + 1));
    }
  }
  return "";
}

function csrfHeaders(extra) {
  const headers = Object.assign({ "Content-Type": "application/json" }, extra || {});
  const token = studentCsrf || readCookie("student_csrf");
  if (token) headers["X-CSRF-Token"] = token;
  return headers;
}

function solvedSet() {
  return examMode ? examSolved : solvedIds;
}

const guestDrafts = new Map();

function workspaceKey(owner = studentId) {
  return `student:${owner}:${examMode ? "exam:" + examId : "practice"}`;
}

function codeKey(id, owner = studentId) {
  return `${workspaceKey(owner)}:draft:${id}`;
}

function loadSavedCode(id) {
  return studentId ? localStorage.getItem(codeKey(id)) : guestDrafts.get(id);
}

function getCode() {
  return editor ? editor.getValue() : els.code.value;
}

function setCode(value) {
  if (editor) {
    editor.setValue(value);
    editor.clearHistory();
    editor.refresh();
  } else {
    els.code.value = value;
  }
}

function persistCode() {
  if (currentProblem?.id !== currentId || !currentId) return;
  const code = getCode();
  const reset = code === starterFor(currentProblem);
  if (!studentId) {
    if (reset) guestDrafts.delete(currentId);
    else guestDrafts.set(currentId, code);
  } else if (reset) localStorage.removeItem(codeKey(currentId));
  else localStorage.setItem(codeKey(currentId), code);
}

// Only the tab where the student signed in can offer to keep guest edits.
window.addEventListener("studentlogin", ({ detail: owner }) => {
  if (studentId || !owner || examMode) return;
  persistCode();
  if (!guestDrafts.size || !confirm("Сохранить черновики из этой вкладки в твоём профиле на этом компьютере?")) return;
  for (const [id, code] of guestDrafts) {
    const key = codeKey(id, owner);
    const old = localStorage.getItem(key);
    if (!old || old === code || confirm(`Заменить сохранённое решение задачи «${id}» новым черновиком?`)) {
      localStorage.setItem(key, code);
    }
  }
});

function starterFor(problem) {
  if (examMode) {
    return `# ${problem.title}\n# Напиши решение с нуля, как на экзамене.\n\n`;
  }
  const tags = problem.tags || [];
  const dataFiles = (problem.files || []).filter((file) => !/\.(png|jpe?g|gif|webp|svg)$/i.test(file.name));
  const name = dataFiles[0] ? dataFiles[0].name : "";
  if (tags.includes("ege3") && name) {
    return `# ${problem.title}\nfor line in open('${name}'):\n    fields = line.strip().split(';')\n\n`;
  }
  if (tags.includes("ege10") && name) {
    return `# ${problem.title}\ntext = open('${name}').read()\n\n`;
  }
  if (tags.includes("ege9") && name) {
    if (name.endsWith(".txt")) {
      return `# ${problem.title}\nfor line in open('${name}'):\n    a = [int(x) for x in line.split()]\n\n`;
    }
    return `# ${problem.title}\nfor line in open('${name}'):\n    a = [int(x) for x in line.replace(',', ';').split(';') if x.strip()]\n\n`;
  }
  if (name) {
    return `# ${problem.title}\ndata = [int(x) for x in open('${name}')]\n\n`;
  }
  if (tags.includes("ege8")) {
    return `# ${problem.title}\nfrom itertools import product\n\n`;
  }
  if (tags.includes("ege13")) {
    return `# ${problem.title}\nfrom ipaddress import ip_address, ip_network\n\n`;
  }
  if (tags.includes("ege16") || tags.includes("ege23")) {
    return `# ${problem.title}\nfrom functools import lru_cache\n\n`;
  }
  return `# ${problem.title}\n# прочитай ввод и выведи только ответ\n\n`;
}

function resultKey(id) {
  return `${workspaceKey()}:result:${id}`;
}

function codeStamp(text) {
  let hash = 0;
  const value = String(text || "");
  for (let i = 0; i < value.length; i += 1) {
    hash = (hash * 33 + value.charCodeAt(i)) >>> 0;
  }
  return String(hash);
}

function resultMatchesCode(saved) {
  return Boolean(saved && saved.codeStamp && saved.codeStamp === codeStamp(getCode()));
}

function setResultOpen(open) {
  if (!els.result) return;
  els.result.classList.toggle("hidden", !open);
  if (els.showResult) els.showResult.classList.toggle("hidden", !open);
}

function forgetStaleResult() {
  if (!currentId || currentProblem?.id !== currentId) return;
  const saved = loadResult(currentId);
  if (!saved || resultMatchesCode(saved)) return;
  localStorage.removeItem(resultKey(currentId));
  if (els.result && !els.result.classList.contains("hidden")) {
    setResultOpen(false);
    els.result.innerHTML = "";
  }
}

function saveResult(id, data) {
  try {
    // Keep the last check after a reload, but only for the code that was graded.
    const payload = Object.assign({}, data, { codeStamp: codeStamp(getCode()) });
    localStorage.setItem(resultKey(id), JSON.stringify(payload));
  } catch {
    /* quota */
  }
}

function loadResult(id) {
  if (!studentId) return null;
  try {
    return JSON.parse(localStorage.getItem(resultKey(id)) || "null");
  } catch {
    return null;
  }
}

function renderProgress() {
  if (!els.progress || !els.progressLabel || !els.progressBar) return;
  const topicNow = examMode ? examTopic : topicFilter;
  if (!examMode && topicNow === "все") {
    els.progress.classList.add("hidden");
    els.progress.setAttribute("aria-hidden", "true");
    renderExamBar();
    return;
  }
  const pool = examMode
    ? examProblems()
    : problems.filter((item) => item.topic === topicNow);
  if (!pool.length) {
    els.progress.classList.add("hidden");
    els.progress.setAttribute("aria-hidden", "true");
    return;
  }
  const solved = solvedSet();
  const done = pool.filter((item) => solved.has(item.id)).length;
  els.progress.classList.remove("hidden");
  els.progress.setAttribute("aria-hidden", "false");
  els.progressLabel.textContent = examMode
    ? `Зачёт: сдано ${done} из ${pool.length}`
    : `Сдано ${done} из ${pool.length}`;
  const pct = Math.round((done / pool.length) * 100);
  els.progressBar.style.width = `${pct}%`;
  const meter = document.getElementById("topic-progress-meter");
  if (meter) meter.setAttribute("aria-valuenow", String(pct));
  renderExamBar();
}

async function ensureSession() {
  await window.studentAccount.ready;
  return Boolean(studentId && window.studentAccount.loggedIn());
}

function applyProgress(data) {
  solvedIds = new Set(data.solved || []);
  problemStats = data.problems || {};
  solutionViewsByProblem = data.solution_views || {};
  renderLearningProgress();
}

function exportMyProgress() {
  if (!studentId || examMode) return;
  const name = sessionName;
  const drafts = {};
  for (const { id } of problems) {
    const code = loadSavedCode(id);
    if (code?.trim()) drafts[id] = code;
  }
  const payload = {
    format: "informatics-checker-progress",
    exported_at: new Date().toISOString(),
    student: name,
    solved: [...solvedIds].sort(),
    attempts: Object.values(problemStats).reduce((sum, item) => sum + item.attempts, 0),
    problems: problemStats,
    drafts,
  };
  const body = JSON.stringify(payload, null, 2);
  const blob = new Blob([body], { type: "application/json; charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const safe = name.replace(/[^\p{L}\p{N}]+/gu, "_").slice(0, 40) || "student";
  const link = document.createElement("a");
  link.href = url;
  link.download = `progress-${safe}.json`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function renderLearningProgress() {
  if (!els.progressCard) return;
  els.progressCard.classList.toggle("hidden", !studentId || examMode);
  if (!studentId || examMode) return;
  const attempted = Object.keys(problemStats).length;
  const stuck = problems
    .filter((item) => !solvedIds.has(item.id) && (problemStats[item.id]?.fails || 0) >= 3)
    .sort((a, b) => (problemStats[b.id]?.fails || 0) - (problemStats[a.id]?.fails || 0));
  const topic = currentProblem?.topic || (topicFilter !== "все" ? topicFilter : "");
  const recommendations = problems
    .filter((item) => !solvedIds.has(item.id) && item.id !== currentId)
    .sort((a, b) => {
      const score = (item) => (item.topic === topic ? 100 : 0) + (item.level === currentProblem?.level ? 20 : 0)
        + Math.min(30, (problemStats[item.id]?.fails || 0) * 5);
      return score(b) - score(a);
    })
    .slice(0, 3);
  els.progressHeading.textContent = stuck.length ? "Разберём то, где было сложно" : "Продолжим обучение?";
  els.progressSummary.textContent = `Решено ${solvedIds.size} из ${problems.length} · начато ${attempted}`;
  const items = [...stuck.slice(0, 1), ...recommendations]
    .filter((item, index, all) => all.findIndex((other) => other.id === item.id) === index)
    .slice(0, 3);
  els.progressRecommendations.innerHTML = items.length
    ? items.map((item) => `<button type="button" class="progress-task" data-progress-task="${escapeAttr(item.id)}">
        <strong>${escapeHtml(item.title)}</strong><small>${escapeHtml(item.topic)} · ${escapeHtml(item.level)}${problemStats[item.id]?.fails ? ` · ${ruPlural(problemStats[item.id].fails, "ошибка", "ошибки", "ошибок")}` : ""}</small>
      </button>`).join("")
    : `<span class="muted">Все доступные задачи решены — отличный результат.</span>`;
}

let examCache = null;
let examCacheKey = "";

function examProblems() {
  // Memoize: examIds/examTopic/problems change rarely, but this is called 13+ times per render.
  const key = `${examIds.length}:${examTopic}:${problems.length}`;
  if (examCache && examCacheKey === key) return examCache;
  examCacheKey = key;
  examCache = examIds.length
    ? examIds.map((id) => {
        const item = problems.find((p) => p.id === (aliases.get(id) || id));
        return item && { ...item, id };
      }).filter(Boolean)
    : problems.filter((item) => item.topic === examTopic);
  return examCache;
}

function examCounts() {
  const items = examProblems();
  const solved = solvedSet();
  const done = items.filter((item) => solved.has(item.id)).length;
  return { items, done, skipped: examSkip.size };
}

function renderCoach(topic) {
  if (!els.coach) return;
  const name = topic && topic !== "все" ? topic : (currentProblem && currentProblem.topic);
  const card = topicCards.find((item) => item.topic === name);
  if (!card) {
    els.coach.classList.add("hidden");
    return;
  }
  els.coach.classList.remove("hidden");
  if (els.coachTitle) els.coachTitle.textContent = card.title;
  if (els.coachWhat) els.coachWhat.textContent = card.what;
  if (els.coachSteps) {
    els.coachSteps.innerHTML = (card.steps || []).map((step) => `<li>${escapeHtml(step)}</li>`).join("");
  }
  if (els.coachWatch) els.coachWatch.textContent = card.watch || "";
  els.coach.open = false;
}

function renderOnboard() {
  if (!els.onboard) return;
  const seen = localStorage.getItem("onboard") === "1";
  els.onboard.classList.toggle("hidden", seen || examMode || Boolean(studentId));
}

function applyExam(exam) {
  if (!exam || exam.status !== "live") return false;
  examMode = true;
  examId = exam.id;
  examSolved = new Set(exam.solved_ids || []);
  examTopic = exam.topic;
  topicFilter = exam.topic;
  examIds = Array.isArray(exam.problem_ids) ? exam.problem_ids : [];
  examSkip = new Set(Array.isArray(exam.skipped_ids) ? exam.skipped_ids : []);
  examCache = null;
  renderLearningProgress();
  return true;
}

async function pingExam(action, extra) {
  if (!studentCsrf && !readCookie("student_csrf")) return null;
  try {
    const response = await fetch("/api/exam", {
      method: "POST",
      headers: csrfHeaders(),
      body: JSON.stringify(Object.assign({ action, topic: examTopic, exam_id: examId }, extra || {})),
    });
    if (!response.ok) return null;
    return await response.json();
  } catch {
    return null;
  }
}

function examComplete() {
  return examMode && examIds.length > 0 && examIds.every((id) => examSolved.has(id));
}

function renderExamBar() {
  if (!els.examBar) return;
  if (!examMode) {
    els.examBar.classList.add("hidden");
    document.body.classList.remove("exam-on");
    return;
  }
  els.examBar.classList.remove("hidden");
  document.body.classList.add("exam-on");
  const { items, done } = examCounts();
  const idx = items.findIndex((item) => item.id === currentId);
  if (els.startExam) els.startExam.textContent = examComplete() ? "Зачёт сдан" : "Идёт зачёт";
  if (els.examHeading) els.examHeading.textContent = examTopic;
  els.examSkip.disabled = examSolved.has(currentId) || done === items.length;
  els.examExit.textContent = done === items.length ? "К тренировкам" : "Выйти из зачёта";
  if (els.examStatus) {
    els.examStatus.textContent = items.length && done === items.length
      ? `Зачёт закрыт: сдано ${done} из ${items.length}`
      : `Задача ${idx >= 0 ? idx + 1 : "—"} из ${items.length} · сдано ${done} · пропущено ${examSkip.size}`;
  }
}

async function startExam() {
  try {
    if (!await ensureSession()) {
      markNameState();
      if (window.studentAccount) window.studentAccount.focus();
      return;
    }
  } catch (error) {
    setResultOpen(true);
    els.result.innerHTML = `<div class="banner warn">${escapeHtml(error.message)}</div>`;
    return;
  }
  const selected = searchQuery.trim() ? filteredProblems()[0] : null;
  const topic = topicFilter !== "все" ? topicFilter : selected?.topic || currentProblem?.topic;
  if (!topic || topic === "все") {
    setResultOpen(true);
    els.result.innerHTML = `<div class="banner warn">Сначала выбери тему слева сверху. Экзамен — 8 задач одной темы, как зачёт.</div>`;
    return;
  }
  persistCode();
  const exam = await pingExam("start", { topic });
  if (!exam || !applyExam(exam)) {
    setResultOpen(true);
    els.result.innerHTML = `<div class="banner warn">Не удалось начать зачёт. Обнови страницу.</div>`;
    return;
  }
  currentId = null;
  catalogToggle.setAttribute("aria-expanded", "false");
  renderCoach(topic);
  renderChips();
  renderList();
  const solved = solvedSet();
  const items = examProblems();
  const next = items.find((item) => !solved.has(item.id) && !examSkip.has(item.id)) || items[0];
  if (next) openProblem(next.id, true);
  renderExamBar();
  renderOnboard();
  syncAssistVisibility();
}

async function stopExam() {
  if (!examMode) return;
  const { items, done } = examCounts();
  if (done !== items.length && !await pingExam("leave")) {
    els.examStatus.textContent = "Не удалось выйти из зачёта. Обнови страницу.";
    return;
  }
  persistCode();
  const nextId = aliases.get(currentId) || currentId;
  currentId = null;
  examMode = false;
  examId = null;
  examTopic = "";
  examIds = [];
  examSolved.clear();
  examSkip.clear();
  examCache = null;
  renderChips();
  renderLearningProgress();
  renderOnboard();
  if (nextId) await openProblem(nextId, true);
  syncAssistVisibility();
}

async function skipExamTask() {
  if (!examMode || !currentId || examSolved.has(currentId)) return;
  const previous = currentId;
  const updated = await pingExam("skip", { problem_id: previous });
  if (!examMode || previous !== currentId) return;
  if (!updated || updated.id !== examId) {
    els.examStatus.textContent = "Не удалось пропустить задачу. Попробуй ещё раз.";
    return;
  }
  examSkip = new Set(updated.skipped_ids);
  const solved = solvedSet();
  const items = examProblems();
  const later = items.slice(items.findIndex((item) => item.id === currentId) + 1);
  const next = later.find((item) => !solved.has(item.id) && !examSkip.has(item.id))
    || items.find((item) => !solved.has(item.id) && !examSkip.has(item.id) && item.id !== currentId)
    || later[0];
  if (next) openProblem(next.id, true);
  renderList();
  renderExamBar();
}


function matchesSearch(item, query) {
  if (!query) return true;
  const number = query.match(/^(?:егэ\s*|№\s*)?(\d{1,2})(?:[.\-](\d+))?$/);
  if (number) {
    const n = Number(number[1]);
    const topic = n >= 19 && n <= 21 ? "ЕГЭ 19–21" : "ЕГЭ " + n;
    if (item.topic !== topic) return false;
    return !number[2] || item.id === `ege${n}-${number[2]}`
      || item.title.includes(`${n}.${number[2]} `);
  }
  return item.title.toLowerCase().includes(query) || item.id.includes(query)
    || item.topic.toLowerCase().includes(query) || aliases.get(query) === item.id;
}

function filteredProblems() {
  const q = searchQuery.trim().toLowerCase();
  const solved = solvedSet();
  if (examMode) return examProblems();
  return problems.filter((item) => {
    const topicOk = topicFilter === "все" || item.topic === topicFilter;
    const levelOk = levelFilter === "все" || item.level === levelFilter;
    const searchOk = matchesSearch(item, q);
    const solvedOk = !hideSolved || !solved.has(item.id);
    const errorsOk = !repeatErrorsMode || ((problemStats[item.id]?.fails || 0) > 0 && !solved.has(item.id));
    return topicOk && levelOk && searchOk && solvedOk && errorsOk;
  });
}

function renderChips() {
  const counts = new Map();
  for (const { topic } of problems) counts.set(topic, (counts.get(topic) || 0) + 1);
  const basic = PATH_TOPICS.filter((topic) => counts.has(topic));
  const ege = [...counts.keys()].filter((topic) => !basic.includes(topic))
    .sort((a, b) => a.localeCompare(b, "ru", { numeric: true }));
  els.topics.replaceChildren(new Option(`Все темы · ${problems.length}`, "все"));
  for (const [label, topics] of [["Основы Python", basic], ["Подготовка к ЕГЭ", ege]]) {
    const group = document.createElement("optgroup");
    group.label = label;
    for (const topic of topics) group.append(new Option(`${topic} · ${counts.get(topic)}`, topic));
    els.topics.append(group);
  }
  els.topics.value = topicFilter;
  if (els.levels) {
    els.levels.innerHTML = LEVELS.map((level) => `
      <button type="button" data-level="${escapeAttr(level)}" aria-pressed="${level === levelFilter}" class="${level === levelFilter ? "active" : ""}">${escapeHtml(level)}</button>
    `).join("");
  }
  if (els.startExam) {
    els.startExam.textContent = examMode ? "Идёт зачёт" : "Начать зачёт · 8 задач";
    els.startExam.disabled = examMode;
    els.startExam.setAttribute("aria-pressed", String(examMode));
  }
}

const catalogToggle = document.getElementById("catalog-toggle");
const filterToggle = document.getElementById("filter-toggle");
const moreFilters = document.getElementById("more-filters");

catalogToggle.addEventListener("click", () => {
  catalogToggle.setAttribute("aria-expanded", String(catalogToggle.getAttribute("aria-expanded") !== "true"));
});
filterToggle.addEventListener("click", () => {
  moreFilters.hidden = !moreFilters.hidden;
  filterToggle.setAttribute("aria-expanded", String(!moreFilters.hidden));
});

function renderList() {
  const items = filteredProblems();
  const solved = solvedSet();
  const passed = items.filter((item) => solved.has(item.id)).length;
  els.count.textContent = passed ? passed + " / " + items.length : String(items.length);
  els.count.title = "Сдано " + passed + " из " + items.length;
  filterToggle.classList.toggle("active", hideSolved || repeatErrorsMode);
  renderProgress();
  const pageSize = 40;
  const active = items.findIndex((item) => item.id === currentId);
  let page = Math.max(0, Math.floor(active / pageSize));
  function displayPage() {
    els.list.replaceChildren();
    const start = page * pageSize;
    for (const [offset, item] of items.slice(start, start + pageSize).entries()) {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.id = item.id;
      button.setAttribute("aria-pressed", String(item.id === currentId));
      if (item.id === currentId) button.setAttribute("aria-current", "true");
      button.className = [
        item.id === currentId ? "active" : "",
        examSkip.has(item.id) ? "skipped" : "",
        !examMode && !solved.has(item.id) && (problemStats[item.id]?.fails || 0) >= 3 ? "stuck" : "",
      ].filter(Boolean).join(" ");
      const fails = examMode ? 0 : problemStats[item.id]?.fails || 0;
      const mark = solved.has(item.id) ? "✓" : examSkip.has(item.id) ? "–" : String(start + offset + 1).padStart(2, "0");
      if (solved.has(item.id)) button.classList.add("solved");
      const authorMark = item.author_created && item.topic.startsWith("ЕГЭ") ? " · тренировка" : "";
      const extra = `${authorMark}${fails && !solved.has(item.id) ? ` · ${ruPlural(fails, "попытка", "попытки", "попыток")}` : ""}`;
      button.innerHTML = `
        <span class="task-index">${mark}</span><span class="task-title">${escapeHtml(item.title)}</span>
        <small>${escapeHtml(item.topic)} · ${escapeHtml(item.level)}${extra}</small>
      `;
      button.addEventListener("click", () => {
        if (catalogToggle.getAttribute("aria-expanded") === "true") {
          catalogToggle.setAttribute("aria-expanded", "false");
          els.title.focus({ preventScroll: true });
        }
        openProblem(item.id, true);
      });
      els.list.appendChild(button);
    }
    const selected = els.list.querySelector(".active");
    if (selected) {
      const row = selected.getBoundingClientRect();
      const list = els.list.getBoundingClientRect();
      if (row.bottom > list.bottom || row.top < list.top) els.list.scrollTop += row.top - list.top - 12;
    } else {
      els.list.scrollTop = 0;
    }
    const pager = document.getElementById("task-pages");
    const pages = Math.ceil(items.length / pageSize);
    pager.hidden = pages <= 1;
    pager.querySelector("span").textContent = (page + 1) + " / " + pages;
    for (const btn of pager.querySelectorAll("button")) {
      const target = page + Number(btn.dataset.step);
      btn.disabled = target < 0 || target >= pages;
      btn.onclick = () => {
        page = target;
        displayPage();
        els.list.querySelector("button")?.focus({ preventScroll: true });
      };
    }
  }
  displayPage();
  if (!items.length) {
    els.list.innerHTML = `<p class="muted">Нет задач в этом фильтре.</p>`;
  }
}

async function boot() {
  studentCsrf = readCookie("student_csrf");
  setupEditor();
  try {
    const [problemRes, topicRes] = await Promise.all([
      fetch("/api/problems"),
      fetch("/api/topics"),
    ]);
    if (!problemRes.ok) throw new Error("bad");
    problems = await problemRes.json();
    for (const item of problems) {
      for (const alias of item.aliases || []) aliases.set(alias, item.id);
    }
    if (topicRes.ok) topicCards = await topicRes.json();
  } catch {
    els.title.textContent = "Не удалось загрузить задачи";
    els.statement.textContent = "Обнови страницу. Если снова ошибка — сервер проверяльщика недоступен.";
    return;
  }
  let me = null;
  try {
    if (window.studentAccount) me = await window.studentAccount.ready;
  } catch {
    me = null;
  }
  if (me && me.ok) {
    sessionName = me.student || "";
    els.student.value = sessionName;
    studentId = me.student_id || "";
    studentCsrf = (window.studentAccount && window.studentAccount.csrf()) || studentCsrf || readCookie("student_csrf");
    applyProgress(me.progress || {});
    applyExam(me.exam);
  }
  markNameState();
  renderOnboard();
  if (!examMode) {
    const savedTopic = studentId && localStorage.getItem(workspaceKey() + ":topic");
    if (savedTopic === "все" || problems.some((item) => item.topic === savedTopic)) {
      topicFilter = savedTopic;
    }
  }
  renderChips();
  renderProgress();
  renderCoach(examMode ? examTopic : topicFilter);
  const hash = decodeURIComponent(location.hash.slice(1));
  const fromHash = examMode ? hash : aliases.get(hash) || hash;
  const savedTask = studentId && localStorage.getItem(workspaceKey() + ":task") || "";
  let start = problems.some((item) => item.id === fromHash)
    ? fromHash
    : (!examMode && problems.some((item) => item.id === savedTask) ? savedTask : problems[0]?.id);
  if (examMode) {
    const solved = solvedSet();
    const items = examProblems();
    const hashOk = fromHash && items.some((item) => item.id === fromHash);
    start = hashOk
      ? fromHash
      : (items.find((item) => !solved.has(item.id)) || items[0] || {}).id || start;
  }
  if (start) {
    await openProblem(start, false);
  } else {
    renderList();
  }
}

function pickCompletion(cm) {
  const active = cm.state.completionActive;
  if (active && active.widget && typeof active.widget.pick === "function") {
    active.widget.pick();
    return true;
  }
  return false;
}

function lineIndent(line) {
  return (line.match(/^[ \t]*/) || [""])[0];
}

function growIndent(pad) {
  const unit = pad.includes("\t") && !pad.includes(" ") ? "\t" : "    ";
  return pad + unit;
}

function shrinkIndent(pad) {
  if (pad.endsWith("\t")) return pad.slice(0, -1);
  if (pad.endsWith("    ")) return pad.slice(0, -4);
  return pad.replace(/[ \t]+$/, "");
}

function scanPythonPrefix(left) {
  let quote = "";
  let code = "";
  const stack = [];
  const pairs = { ")": "(", "]": "[", "}": "{" };
  for (let i = 0; i < left.length; i += 1) {
    const ch = left[i];
    if (quote) {
      if (ch === "\\" && quote.length === 1) {
        i += 1;
        continue;
      }
      if (left.startsWith(quote, i)) {
        i += quote.length - 1;
        quote = "";
      }
      continue;
    }
    if (ch === "#") break;
    if (ch === "'" || ch === '"') {
      quote = left.startsWith(ch.repeat(3), i) ? ch.repeat(3) : ch;
      i += quote.length - 1;
      continue;
    }
    code += ch;
    if ("([{".includes(ch)) stack.push(ch);
    else if (pairs[ch] && stack[stack.length - 1] === pairs[ch]) stack.pop();
  }
  return { code: code.trimEnd(), open: stack.length > 0 };
}

function indentForEnter(line, ch) {
  const pad = lineIndent(line);
  if (ch < pad.length) return null;
  const scanned = scanPythonPrefix(line.slice(0, ch));
  if (scanned.open || /:\s*$/.test(scanned.code)) return growIndent(pad);
  const atEnd = ch >= line.trimEnd().length;
  if (atEnd && /^(return|break|continue|pass|raise)\b/.test(scanned.code.trim())) return shrinkIndent(pad);
  return pad;
}

function indentFromPrevious(cm, lineNo) {
  let prev = lineNo - 1;
  while (prev >= 0 && /^[ \t]*$/.test(cm.getLine(prev))) prev -= 1;
  if (prev < 0) return "";
  const text = cm.getLine(prev);
  const pad = indentForEnter(text, text.length);
  return pad == null ? lineIndent(text) : pad;
}

function insertSnippet(cm, data, completion) {
  const from = completion.from || data.from;
  const to = completion.to || data.to;
  const pad = lineIndent(cm.getLine(from.line));
  const raw = (completion.snippet || "").split("\n").map((part, index) => (index === 0 ? part : pad + part)).join("\n");
  const mark = raw.indexOf("|");
  const text = raw.replace("|", "");
  cm.replaceRange(text, from, to);
  const pos = cm.posFromIndex(cm.indexFromPos(from) + (mark < 0 ? text.length : mark));
  cm.setCursor(pos);
}

function hintItem(text, className, extra) {
  return Object.assign({ text, displayText: text, className }, extra || {});
}

function pythonHint(cm, options) {
  const auto = !!(options && options.pythonAuto);
  const cursor = cm.getCursor();
  const token = cm.getTokenAt(cursor);
  const line = cm.getLine(cursor.line).slice(0, cursor.ch);
  const afterDot = /\.\s*[\w]*$/.test(line) && !/open\(\s*['"][^'"]*$/.test(line);
  let start = token.start;
  let prefix = token.string || "";
  if (afterDot) {
    const match = line.match(/\.(\w*)$/);
    prefix = match ? match[1] : "";
    start = cursor.ch - prefix.length;
  } else if (!/^[\w.]+$/.test(prefix)) {
    prefix = "";
    start = cursor.ch;
  } else {
    prefix = prefix.slice(0, cursor.ch - token.start);
  }

  const lower = prefix.toLowerCase();
  const from = CodeMirror.Pos(cursor.line, start);
  const list = [];
  const seen = new Set();

  function add(text, className, extra) {
    if (!text || seen.has(text) || (lower && !text.toLowerCase().startsWith(lower)) || text === prefix) return;
    seen.add(text);
    list.push(hintItem(text, className, extra));
  }

  if (/open\(\s*['"][^'"]*$/.test(line)) {
    const names = (currentProblem && currentProblem.files || []).map((file) => file.name);
    prefix = line.split(/['"]/).pop() || "";
    start = cursor.ch - prefix.length;
    const extras = [];
    const alias = fileAlias(currentProblem);
    if (alias) extras.push(alias);
    for (const name of names.concat(extras)) add(name, "hint-file");
    if (!list.length) return;
    return { list, from: CodeMirror.Pos(cursor.line, start), to: cursor };
  }

  if (afterDot) {
    const owner = (line.match(/([\w.\]]+)\.\w*$/) || ["", ""])[1];
    let methods = ALL_METHODS;
    if (/^(a|arr|nums|data|row|line_vals)$/.test(owner) || /\[:?-?1?\]$/.test(owner)) methods = LIST_METHODS;
    else if (/^(s|t|line|word|text|name)$/.test(owner)) methods = STR_METHODS;
    else if (/^(d|mp)$/.test(owner)) methods = DICT_METHODS;
    else if (/^(st|seen)$/.test(owner)) methods = SET_METHODS;
    else if (/^(f|fin|file)$/.test(owner) || /open\(/.test(owner)) methods = FILE_METHODS;
    for (const method of methods) add(method, "hint-method");
    if (!list.length) return;
    return { list, from, to: cursor };
  }

  if (/from\s+itertools\s+import\s+[\w,\s]*$/.test(line)) {
    for (const name of ["product", "permutations", "combinations", "combinations_with_replacement"]) add(name);
  } else if (/from\s+functools\s+import\s+[\w,\s]*$/.test(line)) {
    add("lru_cache");
  } else if (/from\s+ipaddress\s+import\s+[\w,\s]*$/.test(line)) {
    for (const name of ["ip_address", "ip_network", "ip_interface"]) add(name);
  } else if (/from\s+collections\s+import\s+[\w,\s]*$/.test(line)) {
    for (const name of ["Counter", "defaultdict"]) add(name);
  } else if (/^\s*import\s+[\w.]*$/.test(line)) {
    for (const name of ["itertools", "functools", "ipaddress", "collections", "string", "math"]) add(name);
  } else if (token.type !== "string" && token.type !== "comment") {
    if (auto && prefix.length < 3) {
      if (!list.length) return;
      return { list, from, to: cursor };
    }
    if (!auto) {
      for (const item of SNIPPETS) {
        if (lower && !item.label.toLowerCase().startsWith(lower) && !item.snippet.toLowerCase().startsWith(lower)) continue;
        list.push({
          text: item.snippet.replace("|", ""),
          displayText: item.label,
          className: "hint-snippet",
          snippet: item.snippet,
          hint: insertSnippet,
        });
        seen.add(item.label);
      }
    }
    for (const word of PYTHON_WORDS) add(word, KEYWORDS.has(word) ? "hint-keyword" : "");
    const words = cm.getValue().match(/[A-Za-z_][A-Za-z0-9_]*/g) || [];
    for (const word of words) {
      if (word.length > 1) add(word);
    }
  }

  if (!list.length) return;
  return { list, from, to: cursor };
}

function smartTab(cm) {
  if (pickCompletion(cm)) return;
  if (cm.somethingSelected()) {
    cm.indentSelection("add");
    return;
  }
  const cursor = cm.getCursor();
  const left = cm.getLine(cursor.line).slice(0, cursor.ch).trim();
  if (left) {
    const hit = SNIPPETS.find((item) => item.label === left);
    if (hit) {
      insertSnippet(cm, { from: { line: cursor.line, ch: cursor.ch - left.length }, to: cursor }, hit);
      return;
    }
  }
  cm.replaceSelection(" ".repeat(4 - (cursor.ch % 4) || 4), "end");
}

function smartBackspace(cm) {
  if (cm.somethingSelected()) return CodeMirror.Pass;
  const cursor = cm.getCursor();
  if (cursor.ch === 0) return CodeMirror.Pass;
  const before = cm.getLine(cursor.line).slice(0, cursor.ch);
  if (!/^ +$/.test(before) || before.length < 4) return CodeMirror.Pass;
  const n = before.length % 4 === 0 ? 4 : before.length % 4;
  cm.replaceRange("", { line: cursor.line, ch: cursor.ch - n }, cursor);
}

function pythonEnter(cm) {
  if (pickCompletion(cm)) return;
  const primary = cm.getCursor();
  const ranges = cm.listSelections().map((range) => ({
    anchor: range.anchor,
    head: range.head,
    from: range.from(),
    to: range.to(),
  }));
  ranges.sort((a, b) => CodeMirror.cmpPos(b.from, a.from));
  const marks = [];
  cm.operation(() => {
    for (const range of ranges) {
      const from = range.from;
      const to = range.to;
      const line = cm.getLine(from.line);
      const sameLine = from.line === to.line;
      const empty = sameLine && from.ch === to.ch;
      const left = line.slice(0, from.ch);
      const right = sameLine ? line.slice(to.ch) : "";
      const closers = { "(": ")", "[": "]", "{": "}" };
      const open = left.slice(-1);
      let cursor = null;
      if (empty && closers[open] && right.startsWith(closers[open])) {
        const pad = lineIndent(line);
        const inner = growIndent(pad);
        cm.replaceRange(`\n${inner}\n${pad}`, from, to, "+input");
        cursor = CodeMirror.Pos(from.line + 1, inner.length);
      } else {
        let pad = indentForEnter(line, from.ch);
        if (pad == null) {
          cm.replaceRange("\n", from, to, "+input");
          cursor = CodeMirror.Pos(from.line, from.ch);
        } else {
          const restBlank = sameLine && /^[ \t]*$/.test(line.slice(to.ch));
          if (!pad && restBlank && /^[ \t]*$/.test(left)) pad = indentFromPrevious(cm, from.line);
          cm.replaceRange(`\n${pad}`, from, to, "+input");
          cursor = CodeMirror.Pos(from.line + 1, pad.length);
        }
      }
      marks.push({
        mark: cm.setBookmark(cursor),
        primary: CodeMirror.cmpPos(range.head, primary) === 0,
      });
    }
    const placed = marks.map((item) => ({ pos: item.mark.find(), primary: item.primary }));
    marks.forEach((item) => item.mark.clear());
    const ordered = placed.filter((item) => item.pos).sort((a, b) => CodeMirror.cmpPos(a.pos, b.pos));
    if (!ordered.length) return;
    const prim = Math.max(0, ordered.findIndex((item) => item.primary));
    cm.setSelections(ordered.map((item) => ({ anchor: item.pos, head: item.pos })), prim);
  });
}

function bindEnterGuard(cm) {
  const wrap = cm.getWrapperElement();
  wrap.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.isComposing) return;
    const field = cm.getInputField();
    if (!field || (event.target !== field && !field.contains(event.target))) return;
    if (event.target === field) return;
    if (event.altKey) return;
    event.preventDefault();
    if (event.ctrlKey || event.metaKey) {
      check();
      return;
    }
    if (event.shiftKey) insertLineAfter(cm);
    else pythonEnter(cm);
  }, true);
  // The browser's own Enter in contenteditable inserts a newline at column 0
  // and wipes the indent. Cancel that break; Enter is handled in pythonEnter.
  wrap.addEventListener("beforeinput", (event) => {
    if (event.inputType !== "insertParagraph" && event.inputType !== "insertLineBreak") return;
    const field = cm.getInputField();
    if (!field || (event.target !== field && !field.contains(event.target))) return;
    event.preventDefault();
  }, true);
}

function duplicateLine(cm) {
  cm.operation(() => {
    if (cm.somethingSelected()) {
      const selected = cm.getSelection();
      cm.replaceSelection(selected + selected, "around");
      return;
    }
    const cursor = cm.getCursor();
    const line = cm.getLine(cursor.line);
    cm.replaceRange(`\n${line}`, { line: cursor.line, ch: line.length });
    cm.setCursor({ line: cursor.line + 1, ch: cursor.ch });
  });
}

function moveLines(cm, dir) {
  const selections = cm.listSelections();
  const from = Math.min(...selections.map((item) => Math.min(item.anchor.line, item.head.line)));
  const to = Math.max(...selections.map((item) => Math.max(item.anchor.line, item.head.line)));
  if (from + dir < 0 || to + dir >= cm.lineCount()) return;
  const block = [];
  for (let line = from; line <= to; line += 1) block.push(cm.getLine(line));
  cm.operation(() => {
    if (dir > 0) {
      const next = cm.getLine(to + 1);
      cm.replaceRange(`${next}\n${block.join("\n")}`, { line: from, ch: 0 }, { line: to + 1, ch: next.length });
    } else {
      const prev = cm.getLine(from - 1);
      cm.replaceRange(`${block.join("\n")}\n${prev}`, { line: from - 1, ch: 0 }, { line: to, ch: cm.getLine(to).length });
    }
    const head = selections[0].head;
    const anchor = selections[0].anchor;
    cm.setSelection(
      { line: anchor.line + dir, ch: anchor.ch },
      { line: head.line + dir, ch: head.ch },
    );
  });
}

function insertLineAfter(cm) {
  const cursor = cm.getCursor();
  const line = cm.getLine(cursor.line);
  const indent = (line.match(/^\s*/) || [""])[0];
  cm.replaceRange(`\n${indent}`, { line: cursor.line, ch: line.length });
  cm.setCursor({ line: cursor.line + 1, ch: indent.length });
}

function selectNextOccurrence(cm) {
  const selected = cm.getSelection();
  if (!selected) {
    const word = cm.findWordAt(cm.getCursor());
    cm.setSelection(word.anchor, word.head);
    return;
  }
  let cursor = cm.getSearchCursor(selected, cm.getCursor("to"));
  if (!cursor.findNext()) {
    cursor = cm.getSearchCursor(selected, { line: 0, ch: 0 });
    if (!cursor.findNext()) return;
  }
  cm.addSelection(cursor.from(), cursor.to());
}

let lintMarks = [];
let lintTimer = 0;

function lintBrackets(cm) {
  lintMarks.forEach((mark) => mark.clear());
  lintMarks = [];
  const stack = [];
  const closers = { ")": "(", "]": "[", "}": "{" };
  for (let line = 0; line < cm.lineCount(); line += 1) {
    for (const tok of cm.getLineTokens(line)) {
      if (tok.type && /string|comment/.test(tok.type)) continue;
      for (let i = 0; i < tok.string.length; i += 1) {
        const ch = tok.string[i];
        const pos = { line, ch: tok.start + i };
        if ("([{".includes(ch)) stack.push({ ch, pos });
        else if (closers[ch]) {
          if (!stack.length || stack[stack.length - 1].ch !== closers[ch]) {
            lintMarks.push(cm.markText(pos, { line, ch: pos.ch + 1 }, { className: "cm-python-error", title: "Лишняя скобка" }));
          } else {
            stack.pop();
          }
        }
      }
    }
  }
  for (const item of stack) {
    lintMarks.push(cm.markText(item.pos, { line: item.pos.line, ch: item.pos.ch + 1 }, { className: "cm-python-error", title: "Скобка не закрыта" }));
  }
}

function callNameAtCursor(cm) {
  const cursor = cm.getCursor();
  const left = cm.getLine(cursor.line).slice(0, cursor.ch);
  const depth = [];
  for (let i = left.length - 1; i >= 0; i -= 1) {
    const ch = left[i];
    if (ch === ")") depth.push(ch);
    else if (ch === "(") {
      if (depth.length) depth.pop();
      else {
        const name = left.slice(0, i).match(/([A-Za-z_][\w]*)\s*$/);
        return name ? name[1] : "";
      }
    }
  }
  return "";
}

function updateStatus(cm) {
  const cur = cm.getCursor();
  if (els.cursor) els.cursor.textContent = `стр. ${cur.line + 1}, кол. ${cur.ch + 1}`;
  if (els.sig) els.sig.textContent = SIGNATURES[callNameAtCursor(cm)] || "";
}

function toggleEditorFull() {
  document.body.classList.toggle("editor-full");
  if (els.full) {
    const full = document.body.classList.contains("editor-full");
    els.full.title = full ? "Свернуть" : "На весь экран";
    els.full.setAttribute("aria-label", els.full.title);
    els.full.querySelector("use").setAttribute("href", "/static/icons.svg#" + (full ? "shrink" : "expand"));
  }
  setTimeout(() => editor && editor.refresh(), 40);
}

function fillShortcutHelp() {
  if (!els.keys) return;
  const list = els.keys.querySelector("ul");
  if (!list) return;
  const mod = IS_MAC ? "⌘" : "Ctrl";
  const rows = [
    [IS_MAC ? "Ctrl + Space / Alt + Space" : "Ctrl + Space", "подсказки"],
    ["Enter", "новая строка с тем же отступом"],
    ["Tab / Shift+Tab", "принять шаблон или отступ"],
    [`${mod} + /`, "комментарий"],
    [`${mod} + D`, "дублировать"],
    [IS_MAC ? "⌘ + Shift + K" : "Ctrl + Y", "удалить строку"],
    ["Alt + ↑ / ↓", "сдвинуть строку"],
    [`${mod} + F`, "поиск"],
    [IS_MAC ? "⌥⌘F" : "Ctrl + H", "замена"],
    [`${mod} + L`, "перейти к строке"],
    ["Alt + J", "выделить следующее такое же"],
    ["Alt + клик", "несколько курсоров"],
    [`${mod} + Enter`, "проверить"],
  ];
  list.innerHTML = rows.map(([keys, label]) => `<li><kbd>${keys}</kbd> — ${label}</li>`).join("");
}

function setupEditor() {
  fillShortcutHelp();
  if (!window.CodeMirror || !els.code) {
    if (els.code) els.code.addEventListener("input", persistCode);
    return;
  }
  if (window.CodeMirror.registerHelper) {
    window.CodeMirror.registerHelper("hint", "python", pythonHint);
  }
  try {
  editor = window.CodeMirror.fromTextArea(els.code, {
    mode: { name: "python", version: 3 },
    theme: "material",
    screenReaderLabel: "Редактор Python",
    inputStyle: "contenteditable",
    spellcheck: false,
    autocorrect: false,
    autocapitalize: false,
    lineNumbers: true,
    indentUnit: 4,
    tabSize: 4,
    indentWithTabs: false,
    lineWrapping: true,
    matchBrackets: true,
    autoCloseBrackets: { pairs: "()[]{}''\"\"", triples: "'\"", explode: "" },
    styleActiveLine: true,
    foldGutter: true,
    scrollPastEnd: true,
    gutters: ["CodeMirror-linenumbers", "CodeMirror-foldgutter"],
    highlightSelectionMatches: { minChars: 2 },
    hintOptions: { hint: pythonHint, completeSingle: false, alignWithWord: true, extraKeys: { Tab: pickCompletion, Enter: pickCompletion } },
    extraKeys: {
      Tab: smartTab,
      "Shift-Tab": "indentLess",
      Backspace: smartBackspace,
      Enter: pythonEnter,
      "Ctrl-Space": "autocomplete",
      "Alt-Space": "autocomplete",
      "Ctrl-/": "toggleComment",
      "Cmd-/": "toggleComment",
      "Ctrl-D": duplicateLine,
      "Cmd-D": duplicateLine,
      "Ctrl-Y": "deleteLine",
      "Cmd-Shift-K": "deleteLine",
      "Alt-Up": (cm) => moveLines(cm, -1),
      "Alt-Down": (cm) => moveLines(cm, 1),
      "Shift-Enter": insertLineAfter,
      "Ctrl-F": "findPersistent",
      "Cmd-F": "findPersistent",
      "Ctrl-H": "replace",
      "Cmd-Alt-F": "replace",
      "Ctrl-L": "jumpToLine",
      "Cmd-L": "jumpToLine",
      "Alt-J": selectNextOccurrence,
      "Ctrl-Enter": check,
      "Cmd-Enter": check,
      F11: toggleEditorFull,
    },
    configureMouse(_cm, _repeat, event) {
      return event.altKey ? { addNew: true } : {};
    },
  });
  const wrap = editor.getWrapperElement();
  wrap.style.clipPath = "none";
  wrap.addEventListener("mousedown", () => editor.focus());
  bindEnterGuard(editor);
  editor.setOption("readOnly", false);
  editor.on("change", (cm) => {
    persistCode();
    forgetStaleResult();
    clearTimeout(lintTimer);
    lintTimer = setTimeout(() => lintBrackets(cm), 280);
    updateStatus(cm);
  });
  editor.on("cursorActivity", updateStatus);
  editor.on("inputRead", (cm, change) => {
    if (cm.state.completionActive) return;
    const typed = change.text[0] || "";
    if (typed !== "." && !/[A-Za-z_]/.test(typed)) return;
    const token = cm.getTokenAt(cm.getCursor());
    if (token.type === "comment") return;
    if (typed !== "." && (token.string || "").length < 3 && token.type !== "string") return;
    cm.showHint({ completeSingle: false, pythonAuto: true, hint: pythonHint });
  });
  if (els.full) els.full.addEventListener("click", toggleEditorFull);
  window.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && document.body.classList.contains("editor-full")) {
      toggleEditorFull();
    }
  });
  setTimeout(() => {
    editor.refresh();
    updateStatus(editor);
  }, 40);
  } catch (err) {
    console.error(err);
    editor = null;
    els.code.style.display = "block";
    els.code.addEventListener("input", () => {
      persistCode();
      forgetStaleResult();
    });
    const note = document.createElement("p");
    note.className = "muted";
    note.textContent = "Редактор с подсветкой не загрузился — можно писать в этом поле.";
    els.code.insertAdjacentElement("beforebegin", note);
  }
}

async function openProblem(id, updateHash) {
  if (examMode && !examIds.includes(id)) return;
  if (currentId && currentId !== id) {
    persistCode();
  }
  if (checkController) {
    checkController.abort();
    checkController = null;
  }
  checkGeneration += 1;
  const gen = ++openGen;
  currentId = id;
  currentProblem = null;
  els.run.disabled = true;
  els.run.textContent = "Проверить";
  setCode("");
  if (studentId && !examMode && id) localStorage.setItem(workspaceKey() + ":task", id);
  lastCheck = null;
  tutorReviewReady = false;
  if (updateHash) {
    history.replaceState(null, "", `#${id}`);
  }
  renderList();
  els.title.textContent = "Загрузка…";
  els.statement.textContent = "";
  setResultOpen(false);
  els.result.innerHTML = "";
  try {
    const response = await fetch(`/api/problems/${encodeURIComponent(id)}`);
    if (!response.ok) throw new Error("missing");
    const problem = await response.json();
    if (gen !== openGen) return;
    currentProblem = problem;
    els.level.innerHTML = `<span class="difficulty" data-level="${escapeAttr(problem.level)}">${escapeHtml(problem.level)}</span><span>${escapeHtml(problem.topic)}</span>`;
    renderCoach(problem.topic);
    els.title.textContent = problem.title;
    revealStatement();
    els.statement.textContent = problem.statement;
    const oldProvenance = document.querySelector(".problem-provenance");
    if (oldProvenance) oldProvenance.remove();
    const guide = readingGuide(problem);
    if (els.readHelp) {
      const noInput = (problem.input_format || "").toLowerCase().includes("ввода нет");
      const tags = new Set(problem.tags || []);
      if (noInput && !tags.has("ip_restore")) {
        els.readHelp.classList.add("hidden");
        els.readHelp.innerHTML = "";
      } else {
        els.readHelp.classList.remove("hidden");
        els.readHelp.open = false;
        els.readHelp.innerHTML = `
          <summary>${escapeHtml(guide.title)}</summary>
          <p>${escapeHtml(guide.text)}</p>
          <pre>${escapeHtml(guide.code)}</pre>
        `;
      }
    }
    if (problem.files && problem.files.length) {
      els.fileBox.classList.remove("hidden");
      const images = problem.files.filter((file) => /\.(png|jpe?g|gif|webp|svg)$/i.test(file.name));
      const dataFiles = problem.files.filter((file) => !/\.(png|jpe?g|gif|webp|svg)$/i.test(file.name));
      const parts = [];
      if (images.length) {
        parts.push(`<div class="file-images">${images.map((file) => {
          const href = `/api/problems/${encodeURIComponent(problem.id)}/file/${encodeURIComponent(file.name)}`;
          return `<a href="${href}" target="_blank" rel="noopener"><img src="${href}" alt="Рисунок к задаче"></a>`;
        }).join("")}</div>`);
      }
      if (dataFiles.length) {
        const links = dataFiles.map((file) => {
          const href = `/api/problems/${encodeURIComponent(problem.id)}/file/${encodeURIComponent(file.name)}`;
          return `<a href="${href}">${escapeHtml(file.name)}</a>`;
        }).join(", ");
        const opens = dataFiles.map((file) => `<code>open('${escapeHtml(file.name)}')</code>`).join(dataFiles.length > 1 ? " и " : "");
        const word = dataFiles.length > 1 ? "приложены файлы" : "приложен файл";
        parts.push(`К задаче ${word} ${links}. Открой ${opens}.`);
      } else if (images.length) {
        parts.push("Рисунок к задаче открывается по клику.");
      }
      els.fileBox.innerHTML = parts.join("");
    } else if (els.fileBox) {
      els.fileBox.classList.add("hidden");
      els.fileBox.innerHTML = "";
    }
    els.input.textContent = problem.input_format;
    els.output.textContent = problem.output_format;
    els.examples.innerHTML = (problem.examples || []).map((example, index) => `
      <div class="example">
        <div>
          <div class="example-tools"><strong>Вход</strong><button type="button" class="icon-btn" aria-label="Скопировать вход" title="Скопировать вход" data-copy-sample="${index}" data-part="stdin"><svg class="ui-icon" aria-hidden="true"><use href="/static/icons.svg#copy"/></svg></button></div>
          <code>${escapeHtml(example.stdin)}</code>
        </div>
        <div>
          <div class="example-tools"><strong>Выход</strong><button type="button" class="icon-btn" aria-label="Скопировать выход" title="Скопировать выход" data-copy-sample="${index}" data-part="stdout"><svg class="ui-icon" aria-hidden="true"><use href="/static/icons.svg#copy"/></svg></button></div>
          <code>${escapeHtml(example.stdout)}</code>
        </div>
      </div>
    `).join("") || `<p class="muted">Для этой задачи отдельный пример ввода не показан — смотри условие.</p>`;
    if (problem.fast_path && els.coach) {
      const fast = document.createElement("p");
      fast.className = "coach-fast-path";
      fast.innerHTML = `<strong>Быстрый путь:</strong> ${escapeHtml(problem.fast_path)}`;
      const oldFast = els.coach.querySelector(".coach-fast-path");
      if (oldFast) oldFast.remove();
      els.coach.appendChild(fast);
    }
    if (els.mistakeGuide) {
      const items = (problem.mistake_hints || []).slice(0, 3);
      els.mistakeGuide.open = false;
      els.mistakeGuide.hidden = !items.length;
      els.mistakeGuide.innerHTML = items.length
        ? `<summary>Типичные ошибки</summary><ul>${items.map((item) => `<li><b>${escapeHtml(item.title || "Ошибка")}</b><span>${escapeHtml(item.detail || "Сверь шаги решения с условием.")}</span></li>`).join("")}</ul>`
        : "";
    }
    const saved = loadSavedCode(id);
    setCode(saved && saved.trim() ? saved : starterFor(problem));
    els.run.disabled = examComplete();
    const previous = loadResult(id);
    if (previous && !resultMatchesCode(previous)) {
      localStorage.removeItem(resultKey(id));
    } else if (previous) {
      if (previous.status === "solution_viewed" && previous.solution) {
        renderSolution(previous.solution, { scroll: false });
      } else {
        if (!examMode && previous.status !== "ok" && (problemStats[id]?.fails || 0) >= 10) {
          previous.solution_available = true;
        }
        renderResult(previous);
      }
    } else if (!examMode && (problemStats[id]?.fails || 0) >= 10) {
      const priorViews = Number(solutionViewsByProblem[id] || 0);
      setResultOpen(true);
      els.result.innerHTML = `
        <div class="banner warn">По этой задаче уже ${ruPlural(problemStats[id].fails, "неудачная попытка", "неудачные попытки", "неудачных попыток")}.${priorViews ? " Разбор уже открывали ранее." : ""}</div>
        <button type="button" class="solution-button" data-view-solution="1">Посмотреть подробное решение</button>
      `;
    } else {
      setResultOpen(false);
    }
    if (editor) {
      editor.getWrapperElement().classList.remove("syntax-mark");
    } else {
      els.code.classList.remove("syntax-mark");
    }
    lastCheck = previous && resultMatchesCode(previous) && previous.status !== "solution_viewed" ? previous : null;
    tutorReviewReady = false;
    loadIdeaSteps(id);
    refreshTutorChrome();
  } catch {
    if (gen !== openGen) return;
    els.title.textContent = "Не удалось открыть задачу";
    els.statement.textContent = "Обнови страницу или выбери другую задачу из списка.";
  }
}

async function check() {
  if (!currentId || currentProblem?.id !== currentId || els.run.disabled) return;
  const requestGeneration = ++checkGeneration;
  // Capture before any session/focus work.  Focusing the name field or
  // replacing the result must not choose a new page position in another
  // browser engine.
  const checkPagePosition = capturePagePosition();
  persistCode();
  try {
    if (!await ensureSession()) {
      markNameState();
      if (window.studentAccount) window.studentAccount.focus();
      return;
    }
  } catch (error) {
    setResultOpen(true);
    els.result.innerHTML = `<div class="banner warn">${escapeHtml(error.message)}</div>`;
    return;
  }
  if (requestGeneration !== checkGeneration) return;
  const submittedCode = getCode();
  els.run.disabled = true;
  els.run.textContent = "Проверяю…";
  const controller = new AbortController();
  checkController = controller;
  const timeout = setTimeout(() => controller.abort(), 35_000);
  try {
    const response = await fetch("/api/check", {
      method: "POST",
      headers: csrfHeaders(),
      signal: controller.signal,
      body: JSON.stringify({
        problem_id: currentId,
        exam_id: examId,
        code: submittedCode,
      }),
    });
    const data = await response.json();
    if (requestGeneration !== checkGeneration) return;
    if (!response.ok) {
      throw new Error(data.detail || "Ошибка проверки");
    }
    if (data.status === "ok") {
      solvedIds.add(aliases.get(currentId) || currentId);
      if (examMode && data.exam?.id === examId) {
        examSolved = new Set(data.exam.solved_ids);
        examSkip = new Set(data.exam.skipped_ids);
      }
      localStorage.removeItem(ladderKey());
      renderList();
      renderProgress();
    } else {
      data.sameErrorCount = sameErrorTries(data);
    }
    const pid = aliases.get(currentId) || currentId;
    problemStats[pid] = { attempts: data.tries, fails: data.failed_attempts, solved: solvedIds.has(pid) };
    renderLearningProgress();
    if (data.status !== "ok") renderList();
    if (submittedCode !== getCode()) {
      setResultOpen(true);
      const notice = data.status === "ok"
        ? "Предыдущая версия принята."
        : "Предыдущая версия не прошла проверку.";
      els.result.innerHTML = `<div class="banner warn">${notice} Код изменился во время проверки. Проверь новую версию.</div>`;
      return;
    }
    saveResult(currentId, data);
    lastCheck = data;
    tutorReviewReady = false;
    renderResult(data, checkPagePosition);
    refreshTutorChrome();
    if (data.status !== "ok" && data.attempt_id) watchAnsReview(data.attempt_id, currentId);
  } catch (error) {
    if (requestGeneration !== checkGeneration) return;
    setResultOpen(true);
    const message = error.name === "AbortError"
      ? "Проверка заняла слишком много времени или соединение прервалось."
      : (error.message || "Не удалось связаться с проверяющей системой.");
    els.result.innerHTML = `
      <div class="banner bad">${escapeHtml(message)}</div>
      <button type="button" class="ghost-link" data-retry-check="1">Повторить проверку</button>
    `;
    restorePageScroll(checkPagePosition);
  } finally {
    clearTimeout(timeout);
    if (checkController === controller) {
      checkController = null;
      els.run.disabled = examComplete();
      els.run.textContent = "Проверить";
    }
  }
}

function renderResult(data, savedPosition = capturePagePosition()) {
  setResultOpen(true);
  const wrap = editor ? editor.getWrapperElement() : els.code;
  wrap.classList.toggle("syntax-mark", data.status === "syntax");

  const explain = explanationCard(data);
  const examBit = examFooter(data);
  const solutionBit = data.solution_available
    ? `<button type="button" class="solution-button" data-view-solution="1">Посмотреть подробное решение</button>`
    : "";

  if (data.status === "ok") {
    els.result.innerHTML = `${explain}${examBit}`;
    restorePageScroll(savedPosition);
    renderExamBar();
    return;
  }

  const askBit = assistAllowed() && !data.explanation
    ? `<p class="tutor-inline"><button type="button" data-tutor-ask="ask_error">Уточнить по этой ошибке</button></p>`
    : "";
  els.result.innerHTML = `${explain}${askBit}${examBit}${solutionBit}`;
  placeCursor(data);
  restorePageScroll(savedPosition);
}

function renderSolution(data, options = {}) {
  const lines = (data.annotated_code || []).map((item) => `
    <div class="solution-line"><code>${escapeHtml(String(item.line).padStart(3, " "))}  ${escapeHtml(item.code)}</code><span>${escapeHtml(item.purpose)}</span></div>
  `).join("");
  const steps = (data.steps || []).map((step) => `<li><b>${escapeHtml(step.title)}</b><span>${escapeHtml(step.text)}</span></li>`).join("");
  const mistakes = (data.common_mistakes || []).map((item) => `<li><b>${escapeHtml(item.title)}</b><span>${escapeHtml(item.detail)}</span></li>`).join("");
  setResultOpen(true);
  els.result.innerHTML = `
    <article class="solution-card">
      <p class="explain-kicker">Подробное решение после 10 неудачных попыток</p>
      <h3>${escapeHtml(data.title || "Решение")}</h3>
       <p>${escapeHtml(data.overview || "")}</p>
      <div class="solution-io"><div><b>Что дано</b><span>${escapeHtml(data.input_format || "Смотри условие.")}</span></div><div><b>Что вывести</b><span>${escapeHtml(data.output_format || "Смотри условие.")}</span></div></div>
      <h4>Идея метода: ${escapeHtml(data.method || "")}</h4>
      <ol class="solution-steps">${steps}</ol>
      <h4>Код по строкам</h4>
      <div class="solution-code">${lines}</div>
      <p><b>Сложность:</b> ${escapeHtml(data.complexity || "")}</p>
      <p>${escapeHtml(data.why || "")}</p>
      <h4>Что часто путают</h4>
      <ul class="solution-mistakes">${mistakes}</ul>
      <div class="solution-fast"><b>Быстрый путь:</b> ${escapeHtml(data.fast_path || "")}</div>
    </article>
  `;
  if (options.scroll !== false) scrollResultIntoView();
}

// Rendering a large result can change document height.  Do not let the
// browser choose a new page position differently in different engines.  The
// learner can use the explicit "Показать разбор" control when they want to
// jump to the result.
function capturePagePosition() {
  return { x: window.pageXOffset || window.scrollX || 0, y: window.pageYOffset || window.scrollY || 0 };
}

function restorePageScroll(position) {
  if (!position || !Number.isFinite(position.y)) return;
  const restore = () => window.scrollTo(position.x || 0, position.y);
  restore();
  requestAnimationFrame(() => {
    restore();
    requestAnimationFrame(restore);
  });
}

function scrollBehavior() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
}

function scrollResultIntoView() {
  if (document.body.classList.contains("editor-full")) toggleEditorFull();
  els.result.scrollIntoView({ behavior: scrollBehavior(), block: "start" });
}

function revealStatement() {
  const fold = document.getElementById("statement-fold");
  if (fold) fold.open = true;
}

function collapseStatement() {
  const fold = document.getElementById("statement-fold");
  if (fold) fold.open = false;
}

function lineFromExplanation(data) {
  const exp = data && data.explanation;
  if (exp && Number.isInteger(exp.line) && exp.line > 0) return exp.line;
  if (data && data.syntax && data.syntax.line) return data.syntax.line;
  if (!editor) return 0;
  const how = (exp && (exp.mentor || exp.how)) || "";
  const snippets = [...how.matchAll(/`([^`]+)`/g)]
    .map((match) => match[1].replace(/\s+/g, ""))
    .filter((snippet) => snippet);
  const lines = editor.getValue().split("\n");
  for (const needle of snippets) {
    for (let index = 0; index < lines.length; index += 1) {
      if (lines[index].replace(/\s+/g, "").includes(needle)) return index + 1;
    }
  }
  return 0;
}

function placeCursor(data) {
  if (!editor) return;
  const line = lineFromExplanation(data);
  if (!line) return;
  editor.setCursor({ line: line - 1, ch: 0 });
  focusWithoutScrolling(editor);
}

function settleAfterCheck(savedPosition) {
  restorePageScroll(savedPosition);
}

function focusWithoutScrolling(cm) {
  const field = cm && typeof cm.getInputField === "function" ? cm.getInputField() : null;
  if (field && typeof field.focus === "function") {
    try {
      field.focus({ preventScroll: true });
      return;
    } catch {
      /* Older browsers do not accept focus options. */
    }
  }
}

function replacedLineBlock(data) {
  if (!data || Number(data.sameErrorCount ?? data.tries) < 3 || !editor) return "";
  const how = (data.explanation && data.explanation.how) || "";
  const match = /Замени `([^`]+)` на `([^`]+)`/.exec(how);
  if (!match) return "";
  const lineNo = lineFromExplanation(data);
  if (!lineNo) return "";
  const sourceLine = editor.getLine(lineNo - 1);
  if (!sourceLine || !sourceLine.includes(match[1])) return "";
  const next = sourceLine.replace(match[1], match[2]);
  if (!next || next === sourceLine) return "";
  return `<div class="replaced-line"><span>Эта строка после замены</span><code>${escapeHtml(next)}</code></div>`;
}

function ladderKey() {
  return `${workspaceKey()}:ladder:${currentId}`;
}

function sameErrorTries(data) {
  const sig = (data.explanation && data.explanation.headline) || data.message || "";
  let prev = {};
  try {
    prev = JSON.parse(localStorage.getItem(ladderKey()) || "{}");
  } catch {
    prev = {};
  }
  const tries = prev.sig === sig ? (Number(prev.tries) || 0) + 1 : 1;
  localStorage.setItem(ladderKey(), JSON.stringify({ sig, tries }));
  return tries;
}

function retryLine(exp) {
  const text = ((exp && exp.retry) || "").trim();
  if (!text) return "";
  return `<p class="retry-note">${escapeHtml(text)}</p>`;
}

function shorterHint(exp) {
  const text = ((exp && exp.next_step) || "").trim();
  if (!/можно короче/i.test(text)) return "";
  return `<p class="can-shorter">${escapeHtml(text)}</p>`;
}

function openFailure(data) {
  return (data.tests || []).find((test) => !test.hidden && test.verdict && test.verdict !== "OK") || null;
}

function counterexampleBlock(test) {
  if (!test) return "";
  const row = (label, value) => `<span>${label}</span><code>${escapeHtml(preview(value))}</code>`;
  return `<div class="counterexample">
      ${row("Ввод", test.stdin)}
      ${row("Нужно", test.expected)}
      ${row("Получилось", test.got || test.error || "ничего")}
    </div>`;
}

function explainBlock(label, text, extraClass) {
  if (!text) return "";
  const cls = extraClass ? `explain-block ${extraClass}` : "explain-block";
  return `<div class="${cls}"><span>${label}</span><p>${escapeHtml(text)}</p></div>`;
}

function verdictLabel(verdict) {
  return { OK: "верно", WA: "неверно", RE: "ошибка", TLE: "время", SE: "ошибка" }[verdict] || verdict;
}

function testsTable(data) {
  const rows = (data.tests || []).map((test) => `
    <tr>
      <td>${test.index + 1}${test.hidden ? " · скрытый" : ""}</td>
      <td><span class="pill ${test.verdict}">${escapeHtml(verdictLabel(test.verdict))}</span></td>
      <td><code>${test.hidden ? "скрыт" : escapeHtml(preview(test.stdin))}</code></td>
      <td><code>${test.hidden ? "скрыт" : escapeHtml(preview(test.expected))}</code></td>
      <td><code>${test.hidden ? (test.verdict === "OK" ? "совпало" : escapeHtml(test.error || "не совпало")) : escapeHtml(test.verdict === "OK" ? (test.got || "").trim() : (test.got || test.error || "—"))}</code></td>
    </tr>
  `).join("");
  if (!rows) return "";
  return `<table class="tests">
      <thead><tr><th>#</th><th>Вердикт</th><th>Ввод</th><th>Ожидали</th><th>Получили</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

function explainMore(exp, data, options = {}) {
  const trace = (data.trace || []).map((step) => {
    const locals = Object.entries(step.locals || {})
      .map(([key, value]) => `${key} = ${value}`)
      .join(", ");
    return `<div class="trace"><b>стр. ${step.line}</b> ${escapeHtml(locals || "—")}</div>`;
  }).join("");
  const snippet = !options.omitSnippet && data.syntax && data.syntax.snippet
    ? `<pre class="snippet">${escapeHtml(data.syntax.snippet)}</pre>`
    : "";
  const inner = [
    snippet,
    testsTable(data),
    trace ? `<h3 class="trace-head">Ход программы на упавшем тесте</h3>${trace}` : "",
  ].join("");
  if (!inner.trim()) return "";
  return `<details class="explain-more"><summary>Подробнее: таблица тестов</summary>${inner}</details>`;
}

function syntaxSnippet(data) {
  if (!data || !data.syntax || !data.syntax.snippet) return "";
  return `<pre class="snippet">${escapeHtml(data.syntax.snippet)}</pre>`;
}

function mentorBlock(exp) {
  const note = (exp && exp.mentor) || "";
  if (!note.trim()) return "";
  const dead = exp.mentor_path === "dead_end";
  const mechanical = note.includes("Поменяй это на") || note.includes("не довести правкой");
  const label = mechanical
    ? (dead ? "Этот путь не довести до ответа" : "Путь можно поправить")
    : "Что сделать";
  const reason = ((exp && exp.mentor_reason) || "").trim();
  const reasonHtml = reason
    ? `<p class="mentor-reason"><b>Почему</b> ${escapeHtml(reason)}</p>`
    : "";
  return `<div class="explain-block mentor${dead ? " dead-end" : ""}"><span>${label}</span><p>${escapeHtml(note)}</p>${reasonHtml}</div>`;
}

function explanationCard(data) {
  const exp = data.explanation;
  if (!exp) {
    return `<div class="banner ${data.status === "ok" ? "ok" : data.status === "syntax" ? "warn" : "bad"}">${escapeHtml(data.message || "")}</div>`;
  }
  if (data.status === "ok") {
    const next = (exp.how || "").trim();
    return `
      <article class="explain-card ok">
        <h3>${escapeHtml(exp.headline || "Задача сдана")}</h3>
        ${shorterHint(exp)}
        ${next ? `<p>${escapeHtml(next)}</p>` : ""}
      </article>
    `;
  }
  const action = mentorBlock(exp) || `<div class="explain-block"><span>Что сделать</span><p>${escapeHtml(exp.how || data.message || "")}</p></div>`;
  const snippet = data.status === "syntax" ? syntaxSnippet(data) : "";
  const tries = data.tries > 1 ? `<p class="explain-kicker">${escapeHtml(ruPlural(data.tries, "попытка", "попытки", "попыток"))}</p>` : "";
  return `
    <article class="explain-card ${escapeAttr(exp.kind || "logic")}">
      ${tries}
      ${retryLine(exp)}
      <h3>${escapeHtml(exp.headline || data.message || "Нужно поправить решение")}</h3>
      ${snippet}
      ${counterexampleBlock(openFailure(data))}
      ${explainBlock("Что случилось", exp.what)}
      ${explainBlock("Возможная мысль, которая подвела", exp.thought, "thought")}
      ${action}
      ${exp.question ? `<div class="coach-question"><span>Вопрос преподавателя</span><p>${escapeHtml(exp.question)}</p></div>` : ""}
      ${replacedLineBlock(data)}
      ${explainMore(exp, data, { omitSnippet: Boolean(snippet) })}
      ${assistAllowed() ? `<p class="tutor-inline"><button type="button" data-tutor-ask="ask_error">Уточнить по этой ошибке</button></p>` : ""}
    </article>
  `;
}

function nextStepLabel() {
  const next = nextUnsolvedItem();
  if (!next) return "Следующая нерешённая";
  return `Дальше: ${next.title}`;
}

function examFooter(data) {
  const skipBit = examMode
    ? ` <button type="button" class="ghost-link" data-exam-skip="1">Пропустить</button>`
    : "";
  const nextLabel = escapeHtml(nextStepLabel());
  if (data.status !== "ok") {
    return skipBit ? `<p>${skipBit}</p>` : "";
  }
  if (!examMode) {
    return `<p><button type="button" class="ghost-link" data-next="1">${nextLabel}</button></p>`;
  }
  const { items, done } = examCounts();
  if (items.length && done >= items.length) {
    return `<div class="banner ok">Зачёт по теме «${escapeHtml(examTopic)}» закрыт: ${done} из ${items.length}.</div>
      <p><button type="button" class="ghost-link" data-exam-exit="1">Завершить экзамен</button></p>`;
  }
  return `<p>В зачёте сдано ${done} из ${items.length}. <button type="button" class="ghost-link" data-next="1">Дальше по теме</button>${skipBit}</p>`;
}

function readingGuide(problem) {
  const tags = new Set(problem.tags || []);
  const file = problem.files && problem.files[0] ? problem.files[0].name : "";
  const alias = fileAlias(problem);
  const sample = ((problem.examples || [])[0] || {}).stdin || "";
  const lines = sample.split("\n").filter((line) => line.trim());
  const first = lines[0] || "";
  const words = first.trim().split(/\s+/).filter(Boolean);
  const numbers = words.length > 0 && words.every((word) => /^-?\d+$/.test(word));

  if (tags.has("ip_restore")) {
    return {
      title: "Правило IPv4",
      text: "Адрес состоит ровно из четырёх десятичных частей. В каждой — от 0 до 255 и от одной до трёх цифр; многозначная часть не начинается с 0. Поставь три точки так, чтобы все четыре части выполняли это правило.",
      code: "часть.часть.часть.часть\n0…255 в каждой части",
    };
  }

  if (file) {
    const name = alias && alias !== file ? alias : file;
    if (tags.has("ege9")) {
      return {
        title: "Как читать таблицу",
        text: "Данные уже лежат в файле. Каждая строка таблицы — отдельная строка файла. Сначала открой файл, потом раздели строку.",
        code: `for line in open('${name}'):\n    parts = line.strip().split(';')`,
      };
    }
    if (tags.has("ege3")) {
      return {
        title: "Как читать таблицу",
        text: "Каждая строка файла — запись с полями через точку с запятой. Сначала раздели строку, затем преобразуй числовые поля.",
        code: `for line in open('${name}'):\n    fields = line.strip().split(';')`,
      };
    }
    if (tags.has("ege10")) {
      return {
        title: "Как читать текст",
        text: "Файл содержит сплошной текст. Прочитай его целиком, нормализуй регистр и только потом ищи слова.",
        code: `text = open('${name}').read().lower()`,
      };
    }
    return {
      title: "Как читать файл",
      text: "Ничего вводить с клавиатуры не нужно. Файл уже подставлен проверяльщиком: открой его и обработай каждую строку.",
      code: tags.has("ege24")
        ? `s = open('${name}').read().strip()`
        : `data = [int(x) for x in open('${name}')]`,
    };
  }
  if (looksLikeSizedTable(lines, numbers, words, tags)) {
    return {
      title: "Как читать таблицу",
      text: "Сначала число строк, затем сама таблица: каждая следующая строка ввода — отдельная строка таблицы. Не читай всю таблицу одним split второй строки.",
      code: "n = int(input())\nrows = [list(map(int, input().split())) for _ in range(n)]",
    };
  }
  if (lines.length === 2 && numbers && words.length === 1 && lines[1].trim().split(/\s+/).length > 1) {
    return {
      title: "Как читать ввод",
      text: "Сначала в первой строке одно число, затем во второй — несколько чисел через пробел. Нужны два отдельных чтения.",
      code: "n = int(input())\nnums = list(map(int, input().split()))",
    };
  }
  if (lines.length >= 2) {
    return {
      title: "Как читать ввод",
      text: `Во вводе ${lines.length} строки. Каждый вызов input() читает ровно одну следующую строку.`,
      code: lines.slice(0, 3).map((_, index) => `line${index + 1} = input()`).join("\n"),
    };
  }
  if (numbers && words.length > 1) {
    return {
      title: "Как читать ввод",
      text: "Все числа находятся в одной строке и разделены пробелами. Одного int(input()) недостаточно: сначала раздели строку.",
      code: words.length === 2
        ? "a, b = map(int, input().split())"
        : "nums = list(map(int, input().split()))",
    };
  }
  if (numbers && words.length === 1) {
    return {
      title: "Как читать ввод",
      text: "Во вводе ровно одно целое число. input() получает его как текст, поэтому сразу преобразуй в int.",
      code: "n = int(input())",
    };
  }
  if (first && !numbers) {
    return {
      title: "Как читать ввод",
      text: "Здесь вход — текст, а не число. input() уже возвращает строку, int() для неё не нужен.",
      code: "s = input().strip()",
    };
  }
  return {
    title: "Как читать ввод",
    text: "Сверь количество строк и значений с примером. Один input() читает одну строку целиком.",
    code: "line = input().strip()",
  };
}

function fileAlias(problem) {
  const tags = (problem && problem.tags) || [];
  if (tags.includes("ege3")) return "3.txt";
  if (tags.includes("ege9")) return "9.txt";
  if (tags.includes("ege10")) return "10.txt";
  if (tags.includes("ege17")) return "17.txt";
  if (tags.includes("ege18")) return "18.txt";
  if (tags.includes("ege22")) return "22.txt";
  if (tags.includes("ege24")) return "24.txt";
  return "";
}

function looksLikeSizedTable(lines, numbers, words, tags) {
  const tableTag = tags.has("ege18") || tags.has("ege22") || tags.has("ege26") || tags.has("ege27");
  if (lines.length < 3 || !numbers) return false;
  const firstIsCount = words.length === 1 && /^-?\d+$/.test(words[0]);
  if (!firstIsCount && !tableTag) return false;
  const rows = lines.slice(1);
  const wide = rows.filter((line) => line.trim().split(/\s+/).filter(Boolean).length > 1);
  if (wide.length < 2) return false;
  const count = Number(words[0]);
  if (Number.isFinite(count) && count >= 2 && (rows.length === count || rows.length === count + 1)) {
    return true;
  }
  return tableTag && wide.length >= 2;
}

function preview(text) {
  return String(text || "").replace(/\s+$/g, "") || "—";
}

function ruPlural(n, one, few, many) {
  const value = Math.abs(Number(n) || 0);
  const n100 = value % 100;
  const n10 = value % 10;
  const word = n10 === 1 && n100 !== 11 ? one : n10 >= 2 && n10 <= 4 && (n100 < 10 || n100 >= 20) ? few : many;
  return `${value} ${word}`;
}

let ansReviewTimer = null;
function watchAnsReview(attemptId, problemId) {
  if (ansReviewTimer) clearTimeout(ansReviewTimer);
  const started = Date.now();
  const box = document.createElement("div");
  box.className = "explain-block ans-review";
  box.dataset.attempt = String(attemptId);
  box.innerHTML = `<span>Разбор наставника</span><p>Наставник читает твоё решение. Разбор появится здесь через минуту-две.</p>`;
  const old = els.result.querySelector(".ans-review");
  if (old) old.remove();
  els.result.appendChild(box);
  const tick = async () => {
    if (problemId !== currentId) return;
    const current = els.result.querySelector(`.ans-review[data-attempt="${attemptId}"]`);
    if (!current) return;
    try {
      const response = await fetch(`/api/ans/review?attempt_id=${encodeURIComponent(attemptId)}`, { cache: "no-store" });
      if (response.status === 401) {
        current.remove();
        return;
      }
      if (response.ok) {
        const info = await response.json();
        if (info.state === "done" && info.review) {
          tutorReviewReady = true;
          const ask = assistAllowed()
            ? `<p class="tutor-inline"><button type="button" data-tutor-ask="ask_review">Спросить по разбору</button></p>`
            : "";
          current.innerHTML = `<span>Разбор наставника</span><p>${escapeHtml(info.review).replace(/\n/g, "<br>")}</p>${ask}`;
          refreshTutorChrome();
          return;
        }
        if (info.state === "none") {
          current.remove();
          return;
        }
      }
    } catch (err) { /* повторим позже */ }
    if (Date.now() - started > 8 * 60 * 1000) {
      current.innerHTML = `<span>Разбор наставника</span><p>Разбор пока не пришёл. Посмотри подсказки выше и попробуй ещё раз.</p>`;
      return;
    }
    ansReviewTimer = setTimeout(tick, 6000);
  };
  ansReviewTimer = setTimeout(tick, 1500);
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function escapeAttr(value) {
  return escapeHtml(value);
}

function markNameState() {
  const loggedIn = window.studentAccount ? window.studentAccount.loggedIn() : Boolean(sessionName);
  els.student.classList.toggle("missing", !loggedIn);
}

els.topics.addEventListener("change", () => {
  topicFilter = els.topics.value;
  searchQuery = "";
  els.search.value = "";
  if (studentId && !examMode) localStorage.setItem(workspaceKey() + ":topic", topicFilter);
  renderChips();
  renderList();
  renderCoach(topicFilter);
  const items = filteredProblems();
  if (topicFilter !== "все" && items[0] && (!currentProblem || currentProblem.topic !== topicFilter)) {
    openProblem(items[0].id, true);
  }
});

els.levels.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-level]");
  if (!button) return;
  levelFilter = button.dataset.level;
  renderChips();
  renderList();
});


if (els.search) {
  els.search.addEventListener("input", () => {
    searchQuery = els.search.value || "";
    if (/^(?:егэ|№|[0-9])/.test(searchQuery.trim().toLowerCase())) {
      topicFilter = "все";
      els.topics.value = topicFilter;
    }
    renderList();
  });
}

if (els.hideSolved) {
  els.hideSolved.addEventListener("change", () => {
    hideSolved = els.hideSolved.checked;
    renderList();
  });
}

els.code.addEventListener("keydown", (event) => {
  if (event.key === "Tab") {
    event.preventDefault();
    const start = els.code.selectionStart;
    const end = els.code.selectionEnd;
    els.code.value = `${els.code.value.slice(0, start)}    ${els.code.value.slice(end)}`;
    els.code.selectionStart = els.code.selectionEnd = start + 4;
  }
  if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
    event.preventDefault();
    check();
  }
});

window.addEventListener("hashchange", () => {
  const hash = decodeURIComponent(location.hash.slice(1));
  const id = examMode ? hash : aliases.get(hash) || hash;
  if (id && id !== currentId && (examMode ? examIds.includes(id) : problems.some((item) => item.id === id))) {
    openProblem(id, false);
  }
});

document.getElementById("jump-code").addEventListener("click", () => {
  const toolbar = document.querySelector(".editor-wrap");
  document.getElementById("jump-task").focus({ preventScroll: true });
  scrollNodeIntoPage(toolbar);
});
document.getElementById("jump-task").addEventListener("click", () => {
  revealStatement();
  els.title.focus({ preventScroll: true });
  scrollNodeIntoPage(document.querySelector(".brief"));
});

els.run.addEventListener("click", check);

async function copyText(button, value) {
  let copied = false;
  try {
    await navigator.clipboard.writeText(value);
    copied = true;
  } catch {
    // Plain HTTP on a classroom network can lack the Clipboard API.
    const temp = document.createElement("textarea");
    temp.className = "sr-only";
    temp.value = value;
    document.body.appendChild(temp);
    temp.select();
    try { copied = document.execCommand("copy"); } catch { /* use manual selection */ }
    temp.remove();
    button.focus({ preventScroll: true });
  }
  const status = document.getElementById("copy-status");
  status.textContent = copied ? "Скопировано" : "Не удалось скопировать. Выдели текст вручную.";
  clearTimeout(copyTimer);
  copyTimer = setTimeout(() => { status.textContent = ""; }, 2000);
}

let copyTimer;
function copyCode() {
  copyText(els.copy, getCode());
}

function resetCode() {
  if (!currentProblem) return;
  if (!window.confirm("Вернуть заготовку? Текст в поле заменится.")) return;
  setCode(starterFor(currentProblem));
  persistCode();
}

function nextUnsolvedItem() {
  const solved = solvedSet();
  const items = filteredProblems();
  if (!items.length) return null;
  const idx = items.findIndex((item) => item.id === currentId);
  const wanted = (item) => !solved.has(item.id) && (!examMode || !examSkip.has(item.id));
  const later = idx >= 0 ? items.slice(idx + 1) : items;
  return later.find(wanted) || items.find((item) => wanted(item) && item.id !== currentId) || null;
}

function openNextUnsolved() {
  const next = nextUnsolvedItem();
  if (next) openProblem(next.id, true);
}

if (els.copy) els.copy.addEventListener("click", copyCode);
if (els.reset) els.reset.addEventListener("click", resetCode);
if (els.next) els.next.addEventListener("click", openNextUnsolved);
if (els.showResult) els.showResult.addEventListener("click", scrollResultIntoView);
if (els.examples) {
  els.examples.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-copy-sample]");
    if (!button || !currentProblem) return;
    const example = (currentProblem.examples || [])[Number(button.dataset.copySample)];
    if (!example) return;
    const text = button.dataset.part === "stdout" ? example.stdout : example.stdin;
    await copyText(button, String(text ?? ""));
  });
}
if (els.exportProgress) els.exportProgress.addEventListener("click", exportMyProgress);
if (els.repeatErrors) els.repeatErrors.addEventListener("click", () => {
  repeatErrorsMode = !repeatErrorsMode;
  els.repeatErrors.classList.toggle("active", repeatErrorsMode);
  els.repeatErrors.setAttribute("aria-pressed", String(repeatErrorsMode));
  renderList();
});
els.result.addEventListener("click", (event) => {
  if (event.target.closest("[data-show-result]")) {
    scrollResultIntoView();
    return;
  }
  if (event.target.closest("[data-retry-check]")) {
    check();
    return;
  }
  const tutorAsk = event.target.closest("[data-tutor-ask]");
  if (tutorAsk) {
    askTutor(tutorAsk.dataset.tutorAsk);
    return;
  }
  const solutionButton = event.target.closest("[data-view-solution]");
  if (solutionButton) {
    viewSolution(solutionButton);
    return;
  }
  if (event.target.closest("[data-next]")) openNextUnsolved();
  if (event.target.closest("[data-exam-exit]")) stopExam();
  if (event.target.closest("[data-exam-skip]")) skipExamTask();
});

async function viewSolution(button) {
  if (!currentId || examMode) return;
  const generation = openGen;
  button.disabled = true;
  button.textContent = "Открываю решение…";
  try {
    const response = await fetch("/api/solution/view", {
      method: "POST",
      headers: csrfHeaders(),
      body: JSON.stringify({ problem_id: currentId }),
    });
    const data = await response.json().catch(() => ({}));
    if (generation !== openGen) return;
    if (!response.ok) throw new Error(data.detail || "Не удалось открыть решение");
    renderSolution(data);
    saveResult(currentId, { status: "solution_viewed", solution: data, tries: data.failed_attempts });
  } catch (error) {
    button.disabled = false;
    button.textContent = "Посмотреть подробное решение";
    const note = document.createElement("p");
    note.className = "banner warn";
    note.textContent = error.message;
    button.insertAdjacentElement("afterend", note);
  }
}
if (els.progressRecommendations) {
  els.progressRecommendations.addEventListener("click", (event) => {
    const button = event.target.closest("[data-progress-task]");
    if (button) {
      const item = problems.find((p) => p.id === button.dataset.progressTask);
      if (!item || examMode) return;
      topicFilter = item.topic;
      levelFilter = "все";
      searchQuery = els.search.value = "";
      repeatErrorsMode = false;
      els.repeatErrors.classList.remove("active");
      els.repeatErrors.setAttribute("aria-pressed", "false");
      renderChips();
      els.progressCard.open = false;
      catalogToggle.setAttribute("aria-expanded", "false");
      openProblem(item.id, true);
    }
  });
}

if (els.startExam) els.startExam.addEventListener("click", startExam);
if (els.examExit) els.examExit.addEventListener("click", stopExam);
if (els.examSkip) els.examSkip.addEventListener("click", skipExamTask);
if (els.onboardOk) {
  els.onboardOk.addEventListener("click", () => {
    localStorage.setItem("onboard", "1");
    renderOnboard();
  });
}

function assistAllowed() {
  return !examMode && Boolean(els.tutor);
}

function syncAssistVisibility() {
  const show = assistAllowed();
  document.querySelectorAll(".practice-assist").forEach((node) => {
    node.classList.toggle("hidden", !show);
  });
}

function editorSelection() {
  if (editor && typeof editor.getSelection === "function") {
    return editor.getSelection() || "";
  }
  if (!els.code) return "";
  const start = els.code.selectionStart || 0;
  const end = els.code.selectionEnd || 0;
  if (start === end) return "";
  return els.code.value.slice(start, end);
}

function tutorHistoryKey(id) {
  return `tutor:${studentId || "_"}:${id || "_"}`;
}

function loadTutorHistory(id) {
  try {
    const raw = sessionStorage.getItem(tutorHistoryKey(id));
    const data = raw ? JSON.parse(raw) : [];
    return Array.isArray(data) ? data : [];
  } catch {
    return [];
  }
}

function saveTutorHistory(id, items) {
  sessionStorage.setItem(tutorHistoryKey(id), JSON.stringify(items.slice(-24)));
}

function renderSafeMarkdown(text) {
  const escaped = escapeHtml(text || "");
  const blocks = [];
  const withFences = escaped.replace(/```(?:python)?\n?([\s\S]*?)```/g, (_, code) => {
    const token = `@@CODE${blocks.length}@@`;
    blocks.push(`<pre><code>${code}</code></pre>`);
    return token;
  });
  const html = withFences
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .split(/\n{2,}/)
    .map((part) => `<p>${part.replace(/\n/g, "<br>")}</p>`)
    .join("");
  return html.replace(/@@CODE(\d+)@@/g, (_, index) => blocks[Number(index)] || "");
}

function renderTutorHistory(options = {}) {
  if (!els.tutorHistory) return;
  const items = loadTutorHistory(currentId);
  const pending = options.pending
    ? `<article class="tutor-msg assistant pending"><p>Наставник готовит ответ…</p></article>`
    : "";
  els.tutorHistory.innerHTML = items.map((item, index) => {
    const fresh = options.fresh && index === items.length - 1 && item.role !== "student";
    return `
    <article class="tutor-msg ${item.role === "student" ? "student" : "assistant"}${fresh ? " fresh" : ""}">
      ${renderSafeMarkdown(item.text || "")}
    </article>`;
  }).join("") + pending;
  els.tutorHistory.scrollTop = els.tutorHistory.scrollHeight;
}

function tutorChipList() {
  const selection = editorSelection().trim();
  const status = lastCheck && lastCheck.status;
  const chips = [];
  if (tutorReviewReady) chips.push(["explain_review", "Поясни разбор проще"]);
  if (status === "syntax" || (lastCheck && /Error/.test(String(lastCheck.message || "")))) {
    chips.push(["explain_error", "Объясни ошибку"], ["hint", "Дай подсказку"]);
  } else if (status && status !== "ok") {
    chips.push(["why_fail", "Почему не проходит?"], ["next_step", "Следующий шаг"], ["hint", "Дай подсказку"]);
  } else {
    chips.push(["start", "С чего начать?"], ["read", "Разбери условие"], ["idea", "Дай идею"]);
  }
  if (selection) chips.push(["selection", "Разбери выделенные строки"]);
  return chips;
}

function tutorChipsSignature() {
  return tutorChipList().map(([action, label]) => `${action}:${label}`).join("|");
}

function syncTutorChipState() {
  if (!els.tutorChips) return;
  els.tutorChips.querySelectorAll("button[data-tutor-chip]").forEach((button) => {
    const active = tutorBusy && button.dataset.tutorChip === tutorActiveAction;
    button.disabled = tutorBusy;
    button.classList.toggle("busy", active);
    button.classList.toggle("active", active);
    button.setAttribute("aria-busy", String(active));
  });
  if (els.tutorSelection) {
    els.tutorSelection.classList.toggle("hidden", !editorSelection().trim());
  }
}

function renderTutorChips() {
  if (!els.tutorChips) return;
  const key = tutorChipsSignature();
  const hasButtons = els.tutorChips.childElementCount > 0;
  if (hasButtons && (tutorChipPointer || tutorBusy || key === tutorChipKey)) {
    syncTutorChipState();
    return;
  }
  tutorChipKey = key;
  els.tutorChips.innerHTML = tutorChipList().map(([action, label]) => (
    `<button type="button" data-tutor-chip="${escapeAttr(action)}">${escapeHtml(label)}</button>`
  )).join("");
  syncTutorChipState();
}

function setTutorLoading(on) {
  if (!els.tutorLoading) return;
  els.tutorLoading.classList.toggle("hidden", !on);
}

function scrollNodeIntoPage(node) {
  if (!node) return;
  const top = node.getBoundingClientRect().top + (window.pageYOffset || window.scrollY || 0) - 16;
  window.scrollTo({ top: Math.max(0, top), behavior: scrollBehavior() });
}

function waitMs(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function localSeesLine() {
  const sees = ["задача"];
  if ((getCode() || "").trim()) sees.push("код");
  if (editorSelection().trim()) sees.push("выделенные строки");
  if (lastCheck) {
    sees.push("последняя проверка");
    if (lastCheck.status && lastCheck.status !== "ok") sees.push("ошибка");
  }
  if (tutorReviewReady) sees.push("разбор наставника");
  return `Вижу: ${sees.join(" · ")}`;
}

async function refreshTutorChrome() {
  syncAssistVisibility();
  if (!assistAllowed() || !currentId) return;
  if (els.tutorSees) els.tutorSees.textContent = localSeesLine();
  renderTutorChips();
  renderTutorHistory();
  const loggedIn = window.studentAccount ? window.studentAccount.loggedIn() : Boolean(sessionName);
  if (!loggedIn) return;
  try {
    const response = await fetch(`/api/tutor/status?problem_id=${encodeURIComponent(currentId)}`, { cache: "no-store" });
    if (!response.ok) return;
    const data = await response.json();
    if (els.tutorDepth) {
      els.tutorDepth.textContent = `Шаг ${data.hint_level || 1} · ${data.hint_title || "Направление"}`;
    }
    if (els.tutorNote) els.tutorNote.textContent = data.anti_spoiler || "Подсказываю по шагам, готовый ответ не выдаю";
    if (els.tutorSees && Array.isArray(data.sees) && data.sees.length) {
      const sees = data.sees.slice();
      if (editorSelection().trim() && !sees.includes("выделенные строки")) sees.push("выделенные строки");
      els.tutorSees.textContent = `Вижу: ${sees.join(" · ")}`;
    }
    if (data.review_ready) tutorReviewReady = true;
    renderTutorChips();
  } catch {
    /* badge stays on the last local state */
  }
}

function openTutorPanel() {
  if (!assistAllowed() || !els.tutor) return;
  if (document.body.classList.contains("editor-full")) toggleEditorFull();
  els.tutor.classList.remove("hidden");
  if (els.tutorBody) els.tutorBody.classList.remove("hidden");
  if (els.tutorToggle) {
    els.tutorToggle.setAttribute("aria-expanded", "true");
    els.tutorToggle.textContent = "Свернуть";
  }
}

function pushTutorMessage(text) {
  const items = loadTutorHistory(currentId);
  items.push({ role: "assistant", text });
  saveTutorHistory(currentId, items);
  renderTutorHistory({ fresh: true });
  scrollNodeIntoPage(els.tutorHistory && els.tutorHistory.lastElementChild);
}

async function askTutor(action) {
  if (!assistAllowed() || !currentId) return;
  const preset = String(action || "").trim();
  if (!preset) return;
  if (tutorBusy) {
    pushTutorMessage("Помощник ещё готовит предыдущий ответ. Подожди секунду.");
    return;
  }
  openTutorPanel();
  tutorBusy = true;
  tutorActiveAction = preset;
  setTutorLoading(true);
  renderTutorChips();
  const started = Date.now();
  try {
    let loggedIn = false;
    try {
      loggedIn = await ensureSession();
    } catch (error) {
      pushTutorMessage((error && error.message) || "Не удалось проверить вход. Обнови страницу и попробуй ещё раз.");
      return;
    }
    if (!loggedIn) {
      window.studentAccount.focus();
      return;
    }
    const history = loadTutorHistory(currentId);
    history.push({ role: "student", text: chipLabel(preset) });
    saveTutorHistory(currentId, history);
    renderTutorHistory({ pending: true });
    const response = await fetch("/api/tutor/ask", {
      method: "POST",
      headers: csrfHeaders(),
      body: JSON.stringify({
        problem_id: currentId,
        action: preset,
        code: getCode(),
        selection: editorSelection(),
        attempt_id: lastCheck && lastCheck.attempt_id ? lastCheck.attempt_id : 0,
      }),
    });
    let data = await response.json().catch(() => ({}));
    const askedFor = currentId;
    if (response.ok && data.state === "pending" && data.request_id) {
      data = await pollTutorReply(data.request_id, askedFor);
      if (!data) return;
    }
    const reply = response.ok
      ? (data.reply || "Помощник не смог ответить.")
      : (data.detail || "Помощник сейчас недоступен.");
    const elapsed = Date.now() - started;
    if (elapsed < 450) await waitMs(450 - elapsed);
    if (currentId !== askedFor) return;
    history.push({ role: "assistant", text: reply });
    saveTutorHistory(currentId, history);
    if (response.ok) {
      if (els.tutorDepth) {
        els.tutorDepth.textContent = `Шаг ${data.hint_level || 1} · ${data.hint_title || "Направление"}`;
      }
      if (els.tutorSees && data.sees_line) els.tutorSees.textContent = data.sees_line;
      if (els.tutorNote && data.anti_spoiler) els.tutorNote.textContent = data.anti_spoiler;
    }
    renderTutorHistory({ fresh: true });
    scrollNodeIntoPage(els.tutorHistory && els.tutorHistory.lastElementChild);
  } catch {
    const elapsed = Date.now() - started;
    if (elapsed < 450) await waitMs(450 - elapsed);
    pushTutorMessage("Не удалось связаться с помощником. Попробуй ещё раз.");
  } finally {
    tutorBusy = false;
    tutorActiveAction = "";
    setTutorLoading(false);
    renderTutorChips();
  }
}

async function pollTutorReply(requestId, problemId) {
  const deadline = Date.now() + 70000;
  while (Date.now() < deadline) {
    if (currentId !== problemId) return null;
    await waitMs(1500);
    if (currentId !== problemId) return null;
    const response = await fetch(`/api/tutor/status/${encodeURIComponent(requestId)}`, { cache: "no-store" });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      return { reply: data.detail || "Помощник сейчас недоступен." };
    }
    if (data.state === "done") return data;
  }
  return { reply: "Наставник не успел ответить. Попробуй ещё раз." };
}

function chipLabel(action) {
  const labels = {
    start: "С чего начать?",
    read: "Разбери условие",
    idea: "Дай идею",
    explain_error: "Объясни ошибку",
    selection: "Разбери выделенные строки",
    hint: "Дай подсказку",
    why_fail: "Почему не проходит?",
    next_step: "Следующий шаг",
    explain_review: "Поясни разбор проще",
    ask_error: "Уточнить по этой ошибке",
    ask_review: "Спросить по разбору",
  };
  return labels[action] || "Подсказка";
}

function ideaKey(id) {
  return `idea:${studentId || "_"}:${id || "_"}`;
}

async function loadIdeaSteps(id) {
  ideaStepsCache = [];
  ideaShown = Number(sessionStorage.getItem(ideaKey(id)) || 0) || 0;
  renderIdeaSteps();
  if (!assistAllowed() || !id) return;
  const loggedIn = window.studentAccount ? window.studentAccount.loggedIn() : Boolean(sessionName);
  if (!loggedIn) return;
  try {
    const response = await fetch(`/api/tutor/idea?problem_id=${encodeURIComponent(id)}`, { cache: "no-store" });
    if (!response.ok) return;
    const data = await response.json();
    ideaStepsCache = Array.isArray(data.steps) ? data.steps : [];
    renderIdeaSteps();
  } catch {
    ideaStepsCache = [];
  }
}

function renderIdeaSteps() {
  if (!els.ideaSteps) return;
  const total = ideaStepsCache.length;
  const shown = Math.max(0, Math.min(ideaShown, total));
  if (els.ideaCover) els.ideaCover.classList.toggle("hidden", shown > 0);
  if (els.ideaList) {
    els.ideaList.classList.toggle("hidden", shown === 0);
    els.ideaList.innerHTML = ideaStepsCache.slice(0, shown).map((step) => (
      `<li><b>${escapeHtml(step.title || "Шаг")}</b><span>${escapeHtml(step.text || "")}</span></li>`
    )).join("");
  }
  if (els.ideaReveal) els.ideaReveal.classList.toggle("hidden", shown > 0);
  if (els.ideaNext) {
    els.ideaNext.classList.toggle("hidden", shown === 0 || shown >= total);
  }
}

function revealIdeaStep() {
  if (!ideaStepsCache.length) return;
  ideaShown = Math.min(ideaStepsCache.length, ideaShown + 1);
  sessionStorage.setItem(ideaKey(currentId), String(ideaShown));
  renderIdeaSteps();
}

function bindTutorUi() {
  syncAssistVisibility();
  if (els.tutorToggle) {
    els.tutorToggle.addEventListener("click", () => {
      const open = els.tutorBody && !els.tutorBody.classList.contains("hidden");
      if (els.tutorBody) els.tutorBody.classList.toggle("hidden", open);
      els.tutorToggle.setAttribute("aria-expanded", String(!open));
      els.tutorToggle.textContent = open ? "Открыть" : "Свернуть";
    });
  }
  if (els.tutorOpen) {
    els.tutorOpen.addEventListener("click", () => {
      openTutorPanel();
      scrollNodeIntoPage(els.tutor);
    });
  }
  if (els.tutorChips) {
    const holdChips = () => { tutorChipPointer = true; };
    const releaseChips = () => {
      window.setTimeout(() => {
        tutorChipPointer = false;
        if (!tutorBusy) renderTutorChips();
      }, 0);
    };
    els.tutorChips.addEventListener("pointerdown", holdChips);
    els.tutorChips.addEventListener("mousedown", holdChips);
    els.tutorChips.addEventListener("touchstart", holdChips, { passive: true });
    document.addEventListener("pointerup", releaseChips);
    document.addEventListener("mouseup", releaseChips);
    document.addEventListener("touchend", releaseChips);
    document.addEventListener("pointercancel", releaseChips);
    els.tutorChips.addEventListener("click", (event) => {
      const button = event.target.closest("[data-tutor-chip]");
      if (!button || button.disabled) return;
      const action = button.dataset.tutorChip;
      button.classList.add("active", "busy");
      if (action === "idea") revealIdeaStep();
      askTutor(action);
    });
  }
  if (els.ideaReveal) els.ideaReveal.addEventListener("click", revealIdeaStep);
  if (els.ideaNext) els.ideaNext.addEventListener("click", revealIdeaStep);
  document.addEventListener("selectionchange", () => {
    if (!assistAllowed()) return;
    if (tutorChipPointer || tutorBusy) {
      if (els.tutorSees) els.tutorSees.textContent = localSeesLine();
      return;
    }
    renderTutorChips();
    if (els.tutorSees) els.tutorSees.textContent = localSeesLine();
  });
}

bindTutorUi();
boot();
