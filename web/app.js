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
  practiceLock: document.getElementById("practice-lock"),
  practiceRefresh: document.getElementById("practice-refresh"),
  code: document.getElementById("code"),
  draftWarning: document.getElementById("draft-warning"),
  run: document.getElementById("run"),
  details: document.getElementById("check-details"),
  detailsTitle: document.getElementById("check-details-title"),
  detailsBody: document.getElementById("check-details-body"),
  result: document.getElementById("result"),
  student: document.getElementById("student"),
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
  examDownload: document.getElementById("exam-download"),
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
let trial = null;
let openGen = 0;
let studentId = "";
let examId = null;
let examSolved = new Set();
const aliases = new Map();
let examMode = false;
let examClosed = false;
let examTopic = "";
let examIds = [];
let examSkip = new Set();
let problemStats = {};
let studentCsrf = "";
let solvedIds = new Set();
let sessionName = "";
let checkController = null;
let checkGeneration = 0;
let lastCheck = null;
let practicePaused = false;
let tutorRequest = null;
let tutorStatusGeneration = 0;
let activeReview = null;
let tutorChipKey = "";
let tutorChipPointer = false;
let ideaStepsCache = [];
let ideaShown = 0;
const assessmentChannel = typeof BroadcastChannel === "function" ? new BroadcastChannel("checker-assessment") : null;

// Keep practice tabs in sync. The signal carries no answers or decision about access.
// Reload the card from the server so overlapping assessments still lock assistance.
if (assessmentChannel) assessmentChannel.onmessage = ({ data }) => {
  if (!studentId || data !== studentId || !currentId || practicePaused) return;
  if (!examMode) applyAssistPolicy({ practice_assist: false });
  checkPractice();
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
let loadingDraft = false;
const codeDrafts = studentDrafts(els.draftWarning, saved => {
  if (!currentProblem) return;
  const value = saved ?? starterFor(currentProblem);
  if (editor) editor.setValue(value);
  else {
    els.code.value = value;
    forgetStaleResult();
  }
});

function workspaceKey(owner = studentId) {
  return `student:${owner}:${examMode ? "exam:" + examId : "practice"}`;
}

function codeKey(id, owner = studentId) {
  return `${workspaceKey(owner)}:draft:${id}`;
}

function loadSavedCode(id) {
  return studentId ? codeDrafts.read(codeKey(id)) : guestDrafts.get(id);
}

function getCode() {
  return editor ? editor.getValue() : els.code.value;
}

function setCode(value, reset = false) {
  if (editor) {
    editor.loadDraft(currentProblem ? codeKey(currentId) : null, value, reset);
  } else {
    els.code.value = value;
  }
}

function persistCode() {
  if (loadingDraft || currentProblem?.id !== currentId || !currentId) return;
  const code = getCode();
  const reset = code === starterFor(currentProblem);
  if (!studentId) {
    if (reset) guestDrafts.delete(currentId);
    else guestDrafts.set(currentId, code);
  } else {
    codeDrafts.save(codeKey(currentId), reset ? null : code);
  }
}

// Only the tab where the student signed in can offer to keep guest edits.
window.addEventListener("studentlogin", ({ detail: owner }) => {
  if (studentId || !owner || examMode) return;
  persistCode();
  if (!guestDrafts.size || !confirm("Сохранить черновики из этой вкладки в твоём профиле на этом компьютере?")) return;
  const unsaved = {};
  for (const [id, code] of guestDrafts) {
    const key = codeKey(id, owner);
    const old = localCache.getItem(key);
    if (!old || old === code || confirm(`Заменить сохранённое решение задачи «${id}» новым черновиком?`)) {
      if (!localCache.setItem(key, code)) unsaved[id] = code;
      else window.accountDrafts?.imported(key);
    }
  }
  if (Object.keys(unsaved).length && confirm("Браузер не смог сохранить черновики. Скачать их файлом перед входом?")) {
    downloadProgress({ drafts: unsaved }, "drafts");
  }
});

function tableReader(name, letters) {
  const fields = name.endsWith(".txt") ? "line.split()" : "line.strip().split(';')";
  const row = letters ? fields : `list(map(int, ${fields}))`;
  return `for line in open('${name}'):\n    a = ${row}`;
}

function showReadingGuide(problem) {
  if (examMode || problem.practice_assist === false) return false;
  return !/ввода нет/i.test(problem.input_format || "") || problem.tags?.includes("ip_restore") === true
    || (!problem.archived && dataFilesFor(problem).length > 0);
}

function fileReadingGuide(problem) {
  const files = dataFilesFor(problem);
  if (!files.length) return null;
  const tags = new Set(problem.tags || []);
  const name = files[0].name;
  if (tags.has("ege3")) {
    const names = files.map(file => "    " + JSON.stringify(file.name) + ",").join("\n");
    return {
      title: "Как читать таблицы",
      text: "В первой строке каждой таблицы стоят заголовки. DictReader берёт из них имена полей и учитывает кавычки. Значения пока остаются строками.",
      code: `import csv\n\nfiles = [\n${names}\n]\ntables = {}\nfor name in files:\n    with open(name) as f:\n        rows = csv.DictReader(\n            f, delimiter=';'\n        )\n        tables[name] = list(rows)`,
      starter: `import csv\n\nfiles = [\n${names}\n]`,
    };
  }
  if (tags.has("ege9")) {
    const letters = tags.has("letter_cells");
    return {
      title: "Как читать таблицу",
      text: letters
        ? "В списке a будут буквы одной строки. Оставь их строками, чтобы сравнивать между собой."
        : "На каждом шаге цикла в списке a будут числа одной строки таблицы.",
      code: tableReader(name, letters),
    };
  }
  if (tags.has("ege10")) {
    return {
      title: "Как читать текст",
      text: "Прочитай весь текст с сохранением переносов строк. Сверь с условием, какую часть текста нужно исследовать.",
      code: `text = open('${name}').read()`,
    };
  }
  if (tags.has("ege18")) {
    return {
      title: "Как читать поле",
      text: "Сначала указан размер поля n. За ним идут n строк с монетами. После меток RIGHT и DOWN находятся ещё две таблицы того же размера со стенами справа и снизу.",
      code: `def grid(f, n):\n    return [list(map(int, next(f).split())) for _ in range(n)]\n\nwith open('${name}') as f:\n    n = int(next(f))\n    coins = grid(f, n)\n    next(f)  # RIGHT\n    right = grid(f, n)\n    next(f)  # DOWN\n    down = grid(f, n)`,
      starter: `with open('${name}') as f:\n    lines = f.read().splitlines()`,
    };
  }
  if (tags.has("ege22")) {
    return {
      title: "Как читать процессы",
      text: "Пропусти строку заголовков. Первые два числа задают номер и время процесса. В словаре processes по номеру хранятся время и список зависимостей. Если вместо номеров стоит ноль, список пуст.",
      code: `processes = {}\nwith open('${name}') as f:\n    next(f)\n    for line in f:\n        row = map(int, line.split(';'))\n        pid, duration, *deps = row\n        if deps == [0]:\n            deps = []\n        processes[pid] = (duration, deps)`,
    };
  }
  if (tags.has("ege24")) {
    return {
      title: "Как читать строку",
      text: "Прочитай последовательность символов целиком. Убери перевод строки в конце, чтобы он не влиял на длину.",
      code: `text = open('${name}').read().rstrip('\\r\\n')`,
    };
  }
  if (tags.has("ege26")) {
    return {
      title: "Как читать записи",
      text: "Сохрани числа первой строки отдельно в header. Сверь их смысл с условием. В rows каждая следующая непустая строка станет отдельным списком чисел.",
      code: `with open('${name}') as f:\n    header = list(map(int, next(f).split()))\n    rows = []\n    for line in f:\n        if line.strip():\n            rows.append(list(map(int, line.split())))`,
    };
  }
  if (tags.has("ege27") && files.length === 1 && tags.has("coordinates")) {
    return {
      title: "Как читать координаты",
      text: "В каждой строке два числа. Замени десятичную запятую точкой. Вызов split() без аргументов разделит координаты и по пробелам, и по табуляции.",
      code: `points = []\nfor line in open('${name}'):\n    x, y = map(float, line.replace(',', '.').split())\n    points.append((x, y))`,
    };
  }
  if (tags.has("ege17")) {
    return {
      title: "Как читать последовательность",
      text: "В каждой строке одно целое число. Собери их в список data в исходном порядке, чтобы соседние элементы остались рядом.",
      code: `data = [int(x) for x in open('${name}')]`,
    };
  }
  return {
    title: "Как читать файлы",
    text: "Файлы уже доступны программе. Сверь порядок строк и значения полей с условием.",
    code: `files = ${JSON.stringify(files.map(file => file.name))}\nfor name in files:\n    lines = open(name).read().splitlines()`,
  };
}

function starterFor(problem) {
  if (examMode || problem.practice_assist === false) {
    return `# ${problem.title}\n# Напиши решение с нуля, как на экзамене.\n\n`;
  }
  const tags = problem.tags || [];
  const guide = fileReadingGuide(problem);
  if (guide) return `# ${problem.title}\n${guide.starter || guide.code}\n\n`;
  if (tags.includes("ege8")) {
    return `# ${problem.title}\nfrom itertools import product\n\n`;
  }
  if (tags.includes("ege13")) {
    return `# ${problem.title}\nfrom ipaddress import ip_address, ip_network\n\n`;
  }
  if (tags.includes("ege16") || tags.includes("ege23")) {
    return `# ${problem.title}\nfrom functools import lru_cache\n\n`;
  }
  if (problem.topic.startsWith("ЕГЭ ") && !problem.archived) return `# ${problem.title}\n\n`;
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

function closeDetails() {
  if (els.details.open) els.details.close();
  els.detailsBody.replaceChildren();
}

function showDetails(title, html) {
  if (!assistAllowed()) return;
  els.detailsTitle.textContent = title;
  els.detailsBody.innerHTML = html;
  els.details.showModal();
  els.detailsBody.scrollTop = 0;
}

function setResultOpen(open) {
  closeDetails();
  els.result.classList.toggle("hidden", !open);
}

function forgetStaleResult() {
  if (loadingDraft || !currentId || currentProblem?.id !== currentId) return;
  // The verdict belongs to the draft. The review belongs to the submitted attempt.
  const hadFeedback = Boolean(lastCheck || tutorRequest);
  lastCheck = null;
  if (!tutorRequest?.review) cancelTutorRequest();
  if (assistAllowed()) {
    if (els.tutorSees) els.tutorSees.textContent = localSeesLine();
    if (hadFeedback) renderTutorChips();
    markOlderReplies();
  }
  if (els.result && !els.result.classList.contains("hidden")) {
    setResultOpen(false);
    els.result.innerHTML = "";
  }
}

function saveResult(id, data, stamp) {
  if (!codeDrafts.current(codeKey(id))) return;
  try {
    const payload = Object.assign({}, data, { codeStamp: stamp });
    localCache.setItem(resultKey(id), JSON.stringify(payload));
  } catch {
    /* quota */
  }
}

function loadResult(id) {
  if (!studentId) return null;
  try {
    return JSON.parse(localCache.getItem(resultKey(id)) || "null");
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
    student_id: studentId,
    solved: [...solvedIds].sort(),
    attempts: Object.values(problemStats).reduce((sum, item) => sum + item.attempts, 0),
    problems: problemStats,
    drafts,
  };
  downloadProgress(payload, name);
}

function downloadProgress(payload, name) {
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
  const attempted = problems.filter(item => problemStats[item.id]?.attempts).length;
  const completed = problems.filter(item => solvedIds.has(item.id)).length;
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
  els.progressSummary.textContent = `Решено ${completed} из ${problems.length} · начато ${attempted}`;
  const items = [...stuck.slice(0, 1), ...recommendations]
    .filter((item, index, all) => all.findIndex((other) => other.id === item.id) === index)
    .slice(0, 3);
  els.progressRecommendations.innerHTML = items.length
    ? items.map((item) => `<button type="button" class="progress-task" data-progress-task="${escapeAttr(item.id)}">
        <strong>${escapeHtml(item.title)}</strong><small>${escapeHtml(item.topic)} · ${escapeHtml(item.level)}${problemStats[item.id]?.fails ? ` · ${ruPlural(problemStats[item.id].fails, "ошибка", "ошибки", "ошибок")}` : ""}</small>
      </button>`).join("")
    : `<span class="muted">Все доступные задачи решены — отличный результат.</span>`;
}

let archivedExamItems = new Map();
let examCache = null;
let examCacheKey = "";

function examProblems() {
  // Memoize: examIds/examTopic/problems change rarely, but this is called 13+ times per render.
  const key = `${examIds.length}:${examTopic}:${problems.length}`;
  if (examCache && examCacheKey === key) return examCache;
  examCacheKey = key;
  examCache = examIds.length
    ? examIds.map((id) => {
        const item = archivedExamItems.get(id) || problems.find((p) => p.id === (aliases.get(id) || id));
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
  els.coach.querySelector(".coach-fast-path")?.remove();
  const name = topic && topic !== "все" ? topic : (currentProblem && currentProblem.topic);
  const card = topicCards.find((item) => item.topic === name);
  if (!card || !assistAllowed() || currentProblem?.method) {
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
  if (currentProblem?.fast_path) {
    const fast = document.createElement("p");
    fast.className = "coach-fast-path";
    fast.innerHTML = `<strong>Быстрый путь</strong> ${escapeHtml(currentProblem.fast_path)}`;
    els.coach.appendChild(fast);
  }
  els.coach.open = false;
}

function renderOnboard() {
  if (!els.onboard) return;
  const seen = localCache.getItem("onboard") === "1";
  els.onboard.classList.toggle("hidden", seen || examMode || Boolean(studentId));
}

function applyExam(exam) {
  if (!Number.isSafeInteger(exam?.id) || exam.status !== "live" || !exam.topic ||
      !Array.isArray(exam.problem_ids) || !exam.problem_ids.length ||
      !Array.isArray(exam.solved_ids) || !Array.isArray(exam.skipped_ids)) return false;
  examMode = true;
  examClosed = false;
  examId = exam.id;
  examSolved = new Set(exam.solved_ids);
  examTopic = exam.topic;
  topicFilter = exam.topic;
  archivedExamItems = new Map((exam.archived_problems || []).map(item => [item.id, item]));
  examIds = exam.problem_ids;
  examSkip = new Set(exam.skipped_ids);
  examCache = null;
  renderLearningProgress();
  return true;
}

async function pingExam(action, extra) {
  if (!studentCsrf && !readCookie("student_csrf")) return null;
  try {
    const response = await fetch("/api/exam", {
      method: "POST",
      signal: window.AbortSignal?.timeout?.(10000),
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

function validExamProgress(exam) {
  return examMode && exam?.id === examId && ["live", "done", "left"].includes(exam.status)
    && [exam.solved_ids, exam.skipped_ids].every(ids => Array.isArray(ids) && ids.every(id => examIds.includes(id)));
}

// A focus event can supersede an automatic site poll. Settle an explicit
// command independently, even if its tab has just lost focus.
async function confirmExamAction() {
  if (!examMode || examClosed || window.studentAccount?.closing?.()) return;
  try {
    const response = await fetch(`/api/site?exam_id=${examId}`, {
      cache: "no-store", signal: window.AbortSignal?.timeout?.(6000),
    });
    const state = response.ok && await response.json();
    if (state?.practice === true && !window.studentAccount?.closing?.()) syncExamProgress(state.exam);
  } catch { /* Leave the editor intact so the pupil can retry. */ }
}

function syncExamProgress(exam) {
  if (!validExamProgress(exam) || examClosed) return;
  // Replies can arrive out of order. In one sitting only a successful
  // submission removes a skip, and a solved problem stays solved.
  const before = [examSolved.size, examSkip.size];
  for (const id of exam.solved_ids) {
    examSolved.add(id);
    solvedIds.add(aliases.get(id) || id);
    examSkip.delete(id);
  }
  for (const id of exam.skipped_ids) if (!examSolved.has(id)) examSkip.add(id);
  examClosed = exam.status !== "live" || examComplete();
  if (!examClosed && before[0] === examSolved.size && before[1] === examSkip.size) return;
  if (examClosed) {
    els.run.disabled = true;
    els.result.querySelector("[data-retry-check]")?.remove();
  }
  renderList();
  const footer = els.result.querySelector("[data-exam-footer]");
  if (footer && lastCheck) footer.innerHTML = examFooter(lastCheck);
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
  if (els.startExam) els.startExam.textContent = examComplete() ? "Зачёт сдан" : examClosed ? "Зачёт завершён" : "Идёт зачёт";
  if (els.examHeading) els.examHeading.textContent = examTopic;
  els.examSkip.disabled = examClosed || examSolved.has(currentId);
  els.examSkip.hidden = examClosed;
  els.examDownload.hidden = !examClosed;
  els.examDownload.disabled = currentProblem?.id !== currentId;
  els.examExit.textContent = examClosed ? "К тренировкам" : "Выйти из зачёта";
  if (els.examStatus) {
    els.examStatus.textContent = examClosed
      ? `${examComplete() ? "Зачёт сдан" : "Зачёт завершён в другой вкладке или на другом устройстве"} · ${done} из ${items.length}`
      : `Задача ${idx >= 0 ? idx + 1 : "—"} из ${items.length} · сдано ${done} · пропущено ${examSkip.size}`;
  }
}

async function startExam() {
  if (examMode || els.startExam.disabled) return;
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
  els.startExam.disabled = true;
  await window.accountDrafts?.flush();
  if (window.studentAccount.closing()) return;
  const exam = await pingExam("start", { topic });
  els.startExam.disabled = false;
  if (!exam || !applyExam(exam)) {
    setResultOpen(true);
    els.result.innerHTML = `<div class="banner warn">Не удалось начать зачёт. Обнови страницу.</div>`;
    return;
  }
  assessmentChannel?.postMessage(studentId);
  currentId = null;
  catalogToggle.setAttribute("aria-expanded", "false");
  renderCoach(exam.topic);
  renderChips();
  renderList();
  const next = nextUnsolvedItem() || examProblems()[0];
  if (next) openProblem(next.id, true);
  renderExamBar();
  renderOnboard();
  syncAssistVisibility();
}

async function stopExam() {
  if (!examMode) return;
  const leaving = examId;
  if (!examClosed) {
    await window.accountDrafts?.flush();
    if (leaving !== examId || window.studentAccount.closing()) return;
    const reply = await pingExam("leave");
    if (leaving !== examId) return;
    if (!validExamProgress(reply) || reply.status !== "left") {
      await confirmExamAction();
      if (leaving !== examId) return;
      if (!examClosed) {
        els.examStatus.textContent = "Не удалось подтвердить выход. Попробуй ещё раз.";
        return;
      }
    } else {
      syncExamProgress(reply);
    }
  }
  assessmentChannel?.postMessage(studentId);
  persistCode();
  const nextId = aliases.get(currentId) || currentId;
  currentId = null;
  examMode = false;
  examClosed = false;
  examId = null;
  examTopic = "";
  examIds = [];
  examSolved.clear();
  examSkip.clear();
  examCache = null;
  window.accountDrafts?.scan();
  renderChips();
  renderExamBar();
  renderLearningProgress();
  renderOnboard();
  if (nextId) await openProblem(nextId, true);
  syncAssistVisibility();
  // The other tab may have submitted attempts that this editor never saw.
  const generation = checkGeneration;
  try {
    const response = await fetch("/api/student/me", { cache: "no-store", signal: window.AbortSignal?.timeout?.(6000) });
    const me = response.ok && await response.json();
    if (me?.student_id === studentId && me.progress && generation === checkGeneration && !examMode && !checkController) {
      applyProgress(me.progress);
      renderList();
    }
  } catch { /* The locally confirmed solves remain visible while offline. */ }
}

async function skipExamTask() {
  if (!examMode || examClosed || !currentId || examSolved.has(currentId)) return;
  const sitting = examId;
  const previous = currentId;
  const updated = await pingExam("skip", { problem_id: previous });
  if (sitting !== examId || examClosed) return;
  if (!validExamProgress(updated)) {
    await confirmExamAction();
    if (sitting !== examId || examClosed || examSolved.has(previous)) return;
    if (!examSkip.has(previous)) {
      if (previous === currentId) els.examStatus.textContent = "Не удалось пропустить задачу. Попробуй ещё раз.";
      return;
    }
  } else {
    syncExamProgress(updated);
  }
  assessmentChannel?.postMessage(studentId);
  if (previous === currentId && !examClosed && !examSolved.has(previous)) openNextUnsolved();
}


const search = catalogSearch(() => {
  if (!examMode && !practicePaused && search.parse(searchQuery).full) renderList();
});
const searchStatus = document.getElementById("search-status");
const resetFilters = document.getElementById("reset-filters");
const copyLink = document.getElementById("copy-link");

function selectTopic(topic) {
  topicFilter = topic;
  els.topics.value = topic;
  if (studentId && !examMode) localCache.setItem(workspaceKey() + ":topic", topic);
}

function clearFilters(topic = "все") {
  selectTopic(topic);
  levelFilter = "все";
  searchQuery = els.search.value = "";
  hideSolved = els.hideSolved.checked = false;
  repeatErrorsMode = false;
  els.repeatErrors.classList.remove("active");
  els.repeatErrors.setAttribute("aria-pressed", "false");
  renderChips();
}

resetFilters.onclick = () => {
  clearFilters();
  renderList();
  els.search.focus({ preventScroll: true });
};

function catalogResults() {
  if (examMode) return { items: examProblems(), snippets: new Map() };
  const solved = solvedSet();
  const pool = problems.filter(item => {
    if (topicFilter !== "все" && item.topic !== topicFilter) return false;
    if (levelFilter !== "все" && item.level !== levelFilter) return false;
    if ((hideSolved || repeatErrorsMode) && solved.has(item.id)) return false;
    return !repeatErrorsMode || problemStats[item.id]?.fails > 0;
  });
  return search.search(pool, searchQuery);
}

function filteredProblems() {
  return catalogResults().items;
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
  const { items, snippets } = catalogResults();
  const filtered = searchQuery.trim() || levelFilter !== "все" || hideSolved || repeatErrorsMode;
  searchStatus.parentElement.hidden = examMode || !filtered;
  const status = search.status(searchQuery);
  searchStatus.textContent = status || (items.length ? "Найдено " + items.length : "Задач не найдено");
  const next = nextUnsolvedItem(items);
  els.next.disabled = !next;
  els.next.title = next ? "Следующая нерешённая · " + next.title : "Других нерешённых задач в списке нет";
  const solved = solvedSet();
  const passed = items.filter((item) => solved.has(item.id)).length;
  els.count.textContent = passed ? passed + " / " + items.length : String(items.length);
  els.count.title = "Сдано " + passed + " из " + items.length;
  filterToggle.classList.toggle("active", hideSolved || repeatErrorsMode);
  renderProgress();
  const pageSize = 40;
  // While typing, show the highest-ranked match even when the open task
  // appears several pages later. Opening a task restores its own page.
  const ranking = !examMode && searchQuery.trim() && document.activeElement === els.search;
  const active = ranking ? -1 : items.findIndex((item) => item.id === currentId);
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
      const snippet = snippets.get(item.id);
      if (snippet) {
        const line = document.createElement("span");
        const match = document.createElement("mark");
        line.className = "search-excerpt";
        match.textContent = snippet[1];
        line.append(snippet[0], match, snippet[2]);
        button.append(line);
      }
      button.addEventListener("click", event => {
        if (catalogToggle.getAttribute("aria-expanded") === "true") {
          catalogToggle.setAttribute("aria-expanded", "false");
          els.title.focus({ preventScroll: true });
        }
        if (currentProblem?.id !== item.id) openProblem(item.id, true);
        if (!event.detail || currentProblem?.id === item.id) els.title.focus({ preventScroll: true });
      });
      button.addEventListener("keydown", event => {
        if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        if (event.key === "Escape" && !examMode) {
          event.preventDefault();
          els.search.focus();
          return;
        }
        if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
        event.preventDefault();
        const index = start + offset + (event.key === "ArrowDown" ? 1 : -1);
        if (index < 0 && !examMode) els.search.focus();
        if (!items[index]) return;
        const target = Math.floor(index / pageSize);
        if (target !== page) {
          page = target;
          displayPage();
        }
        els.list.children[index % pageSize].focus();
      });
      els.list.appendChild(button);
    }
    const selected = !ranking && els.list.querySelector(".active");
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
    els.list.innerHTML = search.ready() && status ? "" :
      '<p class="muted">Попробуй другую тему, номер или слово из условия.</p>';
  }
}

const retryLoad = document.getElementById("retry-load");
const statementFold = document.getElementById("statement-fold");

function linkedId() {
  try { return decodeURIComponent(location.hash.slice(1)); }
  catch { return ""; }
}

function alignLinkedTask(id) {
  if (examMode) return;
  const task = problems.find(item => item.id === id);
  if (task && !filteredProblems().includes(task)) clearFilters(task.topic);
}

async function boot() {
  retryLoad.hidden = true;
  els.title.textContent = "Загрузка…";
  els.run.disabled = true;
  els.startExam.disabled = true;
  statementFold.hidden = true;
  studentCsrf = readCookie("student_csrf");
  const timeout = () => window.AbortSignal?.timeout?.(12000);
  // An unavailable topic guide must not block opening a problem or drafting code.
  const topics = fetch("/api/topics", { signal: timeout() })
    .then(response => response.ok ? response.json() : [])
    .catch(() => []);
  try {
    const problemRes = await fetch("/api/problems", { signal: timeout() });
    if (!problemRes.ok) throw new Error("bad");
    const catalog = await problemRes.json();
    if (!Array.isArray(catalog) || !catalog.length || catalog.some(item => !item?.id || !item.title || !item.topic)) {
      throw new Error("catalog");
    }
    problems = catalog;
    for (const item of problems) {
      for (const alias of item.aliases || []) aliases.set(alias, item.id);
    }
    topics.then(cards => {
      if (!Array.isArray(cards)) return;
      topicCards = cards;
      if (currentProblem && !currentProblem.archived) renderCoach(currentProblem.topic);
    });
  } catch {
    els.title.textContent = "Не удалось загрузить задачи";
    retryLoad.hidden = false;
    retryLoad.onclick = boot;
    return;
  }
  let me = null;
  try {
    if (window.studentAccount) me = await window.studentAccount.ready;
  } catch {
    me = null;
  }
  if (me && me.ok) {
    window.accountDrafts?.start(me);
    sessionName = me.student || "";
    els.student.value = sessionName;
    studentId = me.student_id || "";
    studentCsrf = (window.studentAccount && window.studentAccount.csrf()) || studentCsrf || readCookie("student_csrf");
    applyProgress(me.progress || {});
    applyExam(me.exam);
    offerDraftRecovery(me, aliases);
  }
  markNameState();
  renderOnboard();
  if (!examMode) {
    const savedTopic = studentId && localCache.getItem(workspaceKey() + ":topic");
    if (savedTopic === "все" || problems.some((item) => item.topic === savedTopic)) {
      topicFilter = savedTopic;
    }
  }
  renderChips();
  renderProgress();
  renderCoach(examMode ? examTopic : topicFilter);
  const hash = linkedId();
  const fromHash = examMode ? hash : aliases.get(hash) || hash;
  const savedTask = studentId && localCache.getItem(workspaceKey() + ":task") || "";
  let start = canOpenLink(fromHash)
    ? fromHash
    : (!examMode && problems.some(item => item.id === savedTask) ? savedTask : filteredProblems()[0]?.id || problems[0]?.id);
  if (examMode) {
    const items = examProblems();
    const hashOk = fromHash && items.some((item) => item.id === fromHash);
    start = hashOk
      ? fromHash
      : (nextUnsolvedItem() || items[0] || {}).id || start;
  }
  if (start) {
    alignLinkedTask(start);
    await openProblem(start, false);
  } else {
    renderList();
  }
}

function setupEditor() {
  try {
    editor = PythonEditor.create(els.code, {
      debugInput: () => trial?.debugInput() ?? ({
        problem_id: currentProblem?.id, stdin: currentProblem?.examples?.[0]?.stdin || "",
      }),
      files: () => [...dataFilesFor(currentProblem).map(file => file.name), fileAlias(currentProblem)],
    });
    editor.on("change", () => {
      persistCode();
      forgetStaleResult();
    });
    if (typeof practiceConsole === "function") {
      trial = practiceConsole(editor, {
        allowed: () => assistAllowed() && !checkController,
        denied: applyAssistPolicy,
      });
    }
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
  lockPendingEditor(true);
}

function lockPendingEditor(loading) {
  if (editor) editor.setOption("readOnly", loading);
  else els.code.readOnly = loading;
}

// Explicit old links still open. They never enter search, recommendations or fresh exams.
function canOpenLink(id) {
  return problems.some(item => item.id === id) || /^(?:author-|archive-|ege\d+-)[a-z0-9-]+$/.test(id);
}

async function fetchProblem(id, signal) {
  const response = await fetch(`/api/problems/${encodeURIComponent(id)}`, {
    cache: "no-store", signal: signal || window.AbortSignal?.timeout?.(12000),
  });
  if (!response.ok) throw new Error("missing");
  const problem = await response.json();
  if (problem?.id !== id || !Array.isArray(problem.examples) || typeof problem.statement !== "string") {
    throw new Error("incomplete");
  }
  return problem;
}

function renderReadingGuide(problem) {
  const panel = els.readHelp;
  if (!panel || !assistAllowed() || !showReadingGuide(problem)) return;
  const guide = readingGuide(problem);
  const files = dataFilesFor(problem);
  const samples = files.filter(file => file.preview);
  panel.classList.remove("hidden");
  panel.open = false;
  panel.innerHTML = `<summary>${escapeHtml(guide.title)}</summary>
    <p>${escapeHtml(guide.text)}</p>`;
  if (samples.length) {
    const heading = document.createElement("div");
    heading.className = "example-tools file-preview-head";
    heading.textContent = "Начало файла";
    const preview = document.createElement("pre");
    preview.className = "file-preview";
    preview.tabIndex = 0;
    function select(file) {
      preview.textContent = file.preview;
      preview.setAttribute("aria-label", "Первые строки " + file.name);
      preview.scrollLeft = 0;
    }
    if (samples.length > 1) {
      const picker = document.createElement("select");
      picker.setAttribute("aria-label", "Файл для просмотра");
      samples.forEach(file => picker.add(new Option(file.name, file.name)));
      picker.onchange = () => select(samples[picker.selectedIndex]);
      heading.append(picker);
    } else {
      const name = document.createElement("span");
      name.textContent = samples[0].name;
      heading.append(name);
    }
    select(samples[0]);
    panel.append(heading, preview);
  }
  if (files.length) {
    const heading = document.createElement("div");
    heading.className = "example-tools";
    heading.innerHTML = `<span>Чтение в Python</span>
      <button type="button" class="icon-btn" title="Скопировать пример чтения" aria-label="Скопировать пример чтения">
        <svg class="ui-icon" aria-hidden="true"><use href="/static/icons.svg#copy"/></svg></button>`;
    const copy = heading.querySelector("button");
    copy.onclick = () => {
      if (currentProblem === problem && assistAllowed()) copyText(copy, guide.code);
    };
    panel.append(heading);
  }
  const code = document.createElement("pre");
  code.className = "reading-code";
  code.tabIndex = 0;
  code.textContent = guide.code;
  panel.append(code);
}

async function openProblem(id, updateHash, loadedProblem = null) {
  if (practicePaused || (examMode && !examIds.includes(id))) return;
  // An access refresh must not replace this tab's text or undo history with
  // a newer draft saved by a different tab.
  const keepDraft = loadedProblem && currentProblem?.id === id;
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
  copyLink.disabled = true;
  els.practiceLock.querySelector('[role="status"]').textContent = "Помощник и разборы закрыты до конца проверочной работы.";
  if (!keepDraft) codeDrafts.close();
  clearAssistance();
  els.run.disabled = true;
  els.run.textContent = "Проверить";
  lockPendingEditor(true);
  if (!keepDraft) setCode("");
  lastCheck = null;
  if (updateHash) {
    history.replaceState(null, "", `#${id}`);
  }
  renderList();
  retryLoad.hidden = true;
  statementFold.hidden = true;
  els.level.replaceChildren();
  els.title.textContent = "Загрузка…";
  els.statement.textContent = "";
  els.fileBox.classList.add("hidden");
  els.fileBox.replaceChildren();
  setResultOpen(false);
  els.result.innerHTML = "";
  try {
    const problem = loadedProblem || await fetchProblem(id);
    if (gen !== openGen) return;
    currentProblem = problem;
    statementFold.hidden = false;
    if (studentId && !examMode) localCache.setItem(workspaceKey() + ":task", id);
    copyLink.disabled = examMode;
    if (els.progressCard.open) renderLearningProgress();
    if (examMode) renderExamBar();
    els.level.innerHTML = `<span class="difficulty" data-level="${escapeAttr(problem.level)}">${escapeHtml(problem.level)}</span><span>${escapeHtml(problem.topic)}</span>`;
    renderCoach(problem.topic);
    if (problem.archived) {
      els.level.append(document.createTextNode(" · Архив"));
      els.coach?.classList.add("hidden");
    }
    els.title.textContent = problem.title;
    revealStatement();
    renderProblemStatement(els.statement, problem);
    const oldProvenance = document.querySelector(".problem-provenance");
    if (oldProvenance) oldProvenance.remove();
    renderReadingGuide(problem);
    if (problem.files && problem.files.length) {
      els.fileBox.classList.remove("hidden");
      els.fileBox.innerHTML = problemFilesHtml(problem);
    }
    const examTask = problem.topic.startsWith("ЕГЭ ") && !problem.archived;
    const hasExamples = !!problem.examples?.length;
    els.examples.hidden = !hasExamples;
    document.getElementById("examples-title").hidden = !hasExamples;
    els.input.parentElement.hidden = examTask;
    els.output.parentElement.hidden = examTask && /^Только ответ в том виде/.test(problem.output_format);
    els.input.closest(".meta").hidden = els.input.parentElement.hidden && els.output.parentElement.hidden;
    els.input.closest(".meta").classList.toggle("single", examTask);
    els.input.textContent = problem.input_format;
    els.output.textContent = problem.output_format;
    els.examples.innerHTML = problemExamplesHtml(problem.examples, { copy: true });
    if (els.mistakeGuide) {
      const items = assistAllowed() ? (problem.mistake_hints || []).slice(0, problem.method ? 1 : 3) : [];
      els.mistakeGuide.open = false;
      els.mistakeGuide.hidden = !items.length;
      els.mistakeGuide.innerHTML = items.length
        ? `<summary>${problem.method ? "На что обратить внимание" : "Типичные ошибки"}</summary><ul>${items.map((item) => `<li><b>${escapeHtml(item.title || "Ошибка")}</b><span>${escapeHtml(item.detail || "Сверь шаги решения с условием.")}</span></li>`).join("")}</ul>`
        : "";
    }
    if (!keepDraft) {
      const saved = studentId ? codeDrafts.open(codeKey(id)) : guestDrafts.get(id);
      loadingDraft = true;
      try { setCode(saved ?? starterFor(problem)); }
      finally { loadingDraft = false; }
    }
    lockPendingEditor(false);
    if (assistAllowed()) trial?.open(problem);
    els.run.disabled = examClosed;
    const awaiting = studentId && !examClosed && pendingCheck(id, getCode());
    const saved = awaiting || (!examMode && !assistAllowed()) ? null : loadResult(id);
    const previous = resultMatchesCode(saved) ? saved : null;
    if (awaiting) {
      showCheckRetry("Результат ещё не получен. Повтори проверку. Если ответ уже в журнале, лишняя попытка не добавится.");
    } else if (previous) {
      if (previous.status === "solution_viewed") {
        // Old drafts may contain a saved solution. Never open it on page load.
        setResultOpen(assistAllowed());
        els.result.innerHTML = assistAllowed() ? solutionButton() : "";
      } else {
        if (!examMode && previous.status !== "ok" && (problemStats[id]?.fails || 0) >= 10) {
          previous.solution_available = true;
        }
        renderResult(previous);
      }
    } else if (assistAllowed() && (problemStats[id]?.fails || 0) >= 10) {
      setResultOpen(true);
      els.result.innerHTML = solutionButton();
    } else {
      setResultOpen(false);
    }
    lastCheck = previous && previous.status !== "solution_viewed" ? previous : null;
    loadIdeaSteps(id);
    refreshTutorChrome();
    if (assistAllowed() && saved?.attempt_id && saved.status !== "ok" && saved.status !== "solution_viewed") {
      watchAnsReview(saved.attempt_id, id, saved.codeStamp, saved.check_tip);
    }
  } catch {
    if (gen !== openGen) return;
    els.title.textContent = "Не удалось открыть задачу";
    retryLoad.hidden = false;
    retryLoad.onclick = () => openProblem(id, false);
  }
}

function pendingCheckKey(id) {
  return `${workspaceKey()}:pending-check:${id}`;
}

function pendingCheck(id, code) {
  const key = pendingCheckKey(id);
  try {
    const saved = JSON.parse(sessionCache.getItem(key));
    if (saved?.code === code && typeof saved.submission === "string" &&
        /^[0-9a-f]{32}$/.test(saved.submission)) return saved.submission;
  } catch { sessionCache.removeItem(key); }
  return null;
}

function beginCheck(id, code) {
  const pending = pendingCheck(id, code);
  if (pending) return pending;
  // getRandomValues also works on local classroom sites served over HTTP.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  const submission = Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
  sessionCache.setItem(pendingCheckKey(id), JSON.stringify({ code, submission }));
  return submission;
}

function checkConfirmed(data, submission, exam) {
  if (!data || data.submission_id !== submission ||
      !["syntax", "fail", "ok"].includes(data.status) ||
      typeof data.message !== "string" || typeof data.practice_assist !== "boolean" ||
      typeof data.solution_available !== "boolean" || !Array.isArray(data.tests)) return false;
  if (![data.attempt_id, data.tries, data.failed_attempts, data.passed, data.total].every(Number.isSafeInteger) ||
      data.attempt_id < 1 || data.tries < 1 || data.failed_attempts < 0 ||
      data.total < 1 || data.passed < 0 || data.passed > data.total) return false;
  if (data.status !== "ok") return data.passed < data.total;
  if (data.passed !== data.total) return false;
  return !exam || (examId === exam && validExamProgress(data.exam) && data.exam.solved_ids.includes(currentId));
}

function showCheckRetry(message) {
  setResultOpen(true);
  els.result.innerHTML = `
    <div class="banner warn">${escapeHtml(message)}</div>
    <button type="button" class="ghost-link" data-retry-check="1">Повторить проверку</button>
  `;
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
  if (requestGeneration !== checkGeneration || examClosed) return;
  const submittedCode = getCode();
  cancelTutorRequest();
  els.run.disabled = true;
  els.run.textContent = "Проверяю…";
  const controller = new AbortController();
  checkController = controller;
  trial?.beforeCheck();
  const timeout = setTimeout(() => controller.abort(), 35_000);
  try {
    const submission = beginCheck(currentId, submittedCode);
    const request = {
      method: "POST",
      headers: csrfHeaders(),
      signal: controller.signal,
      body: JSON.stringify({
        problem_id: currentId,
        exam_id: examId,
        submission_id: submission,
        code: submittedCode,
      }),
    };
    const submit = async () => {
      const response = await fetch("/api/check", request);
      return { response, data: await response.json().catch(() => null) };
    };
    let { response, data } = await submit();
    if (requestGeneration !== checkGeneration) return;
    // Retry once only when the queue refused this exact submission before
    // execution. Spread out a class's retries and keep the original deadline.
    if (response.status === 503 && data?.not_started === true && data.submission_id === submission) {
      els.run.textContent = "Жду очереди…";
      await new Promise(resolve => setTimeout(resolve, 750 + Math.random() * 750));
      if (requestGeneration !== checkGeneration || examClosed || practicePaused || window.studentAccount.closing()) return;
      controller.signal.throwIfAborted();
      if (submittedCode !== getCode()) {
        setResultOpen(true);
        els.result.innerHTML = '<div class="banner warn">Код изменился. Предыдущая версия не запускалась. Проверь новую версию.</div>';
        return;
      }
      els.run.textContent = "Проверяю…";
      ({ response, data } = await submit());
    }
    if (requestGeneration !== checkGeneration) return;
    if (data?.practice_assist === false) applyAssistPolicy(data);
    const key = pendingCheckKey(currentId);
    if (!response.ok) {
      if (data?.submission_conflict) sessionCache.removeItem(key);
      if (data?.exam_changed) await (examMode ? confirmExamAction() : checkPractice());
      throw new Error(data?.detail || "Не удалось получить результат проверки.");
    }
    if (!checkConfirmed(data, submission, examId)) {
      throw new Error("Не удалось подтвердить результат. Повтори запрос, чтобы получить его из журнала.");
    }
    sessionCache.removeItem(key);
    // A separate response may already have locked the card during grading.
    if (!examMode && !assistAllowed() && data.practice_assist !== false) return;
    if (data.status === "ok") {
      solvedIds.add(aliases.get(currentId) || currentId);
      if (examMode && data.exam?.id === examId) {
        syncExamProgress(data.exam);
        assessmentChannel?.postMessage(studentId);
      }
      localCache.removeItem(ladderKey());
      renderList();
      renderProgress();
    } else {
      data.sameErrorCount = sameErrorTries(data);
    }
    const pid = aliases.get(currentId) || currentId;
    problemStats[pid] = { attempts: data.tries, fails: data.failed_attempts, solved: solvedIds.has(pid) };
    renderLearningProgress();
    if (data.status !== "ok") renderList();
    cancelTutorRequest();
    stopReview();
    const stamp = codeStamp(submittedCode);
    if (examMode || assistAllowed()) saveResult(currentId, data, stamp);
    if (submittedCode !== getCode()) {
      lastCheck = null;
      setResultOpen(true);
      const notice = data.status === "ok"
        ? "Предыдущая версия принята."
        : "Предыдущая версия не прошла проверку.";
      els.result.innerHTML = `<div class="banner warn">${notice} Код изменился во время проверки. Проверь новую версию.</div>`;
    } else {
      lastCheck = data;
      renderResult(data, checkPagePosition);
    }
    refreshTutorChrome();
    if (assistAllowed() && data.status !== "ok" && data.attempt_id) watchAnsReview(data.attempt_id, currentId, stamp, data.check_tip);
  } catch (error) {
    if (requestGeneration !== checkGeneration) return;
    if (examClosed) {
      setResultOpen(false);
      els.result.replaceChildren();
      return;
    }
    const message = error.name === "AbortError"
      ? "Проверка заняла слишком много времени или соединение прервалось."
      : error instanceof TypeError ? "Связь прервалась. Повтори запрос, когда соединение восстановится."
      : (error.message || "Не удалось связаться с проверяющей системой.");
    showCheckRetry(message);
    restorePageScroll(checkPagePosition);
  } finally {
    clearTimeout(timeout);
    if (checkController === controller) {
      checkController = null;
      trial?.sync();
      els.run.disabled = examClosed;
      els.run.textContent = "Проверить";
    }
  }
}

function solutionButton() {
  return `<button type="button" class="ghost-link" data-view-solution="1" aria-haspopup="dialog">Подробное решение</button>`;
}

function checkStatus(data) {
  if (data.status === "ok") return "Принято";
  const line = data.syntax?.line || data.line || data.explanation?.line;
  if (Number.isInteger(line) && line > 0) return `Ошибка в строке ${line}`;
  if (data.status === "syntax") return "Ошибка синтаксиса";
  if (data.tests?.some(test => test.verdict === "TLE")) return "Превышено время";
  if (data.tests?.some(test => test.verdict === "RE")) return "Ошибка выполнения";
  return "Не принято";
}

function showIpHelp(data) {
  const exp = data.explanation;
  if (lastCheck !== data || !assistAllowed() || data.practice_assist !== true || exp?.action !== "ip_help") return;
  const prose = value => escapeHtml(value).replace(
    /\b(strict=(?:True|False)|strict|True|False|ip_network|ip_address|IPv4Address|netmask|prefixlen|num_addresses|(?:bin|int|len)\(\))(?=\W|$)/g,
    "<code>$1</code>"
  );
  showDetails(exp.headline, `
    <section class="ip-advice">
      <p>${prose(exp.why)}</p>
      <h3>Что проверить</h3>
      <p>${prose(exp.how)}</p>
      <p class="ip-question">${prose(exp.question)}</p>
    </section>
  `);
}

function renderResult(data, savedPosition = capturePagePosition()) {
  setResultOpen(true);
  if (editor) editor.showRunResult(data, assistAllowed(), () => showIpHelp(data));
  else els.code.classList.toggle("syntax-mark", data.status === "syntax");

  const passed = data.status === "ok";
  const tests = !passed && assistAllowed() && data.tests?.some(test => !test.hidden)
    ? `<button type="button" class="ghost-link" data-show-tests aria-haspopup="dialog">Тесты</button>`
    : "";
  const footer = examMode ? `<span data-exam-footer>${examFooter(data)}</span>` : examFooter(data);
  const solution = !passed && assistAllowed() && data.solution_available ? solutionButton() : "";
  els.result.innerHTML = `<strong class="check-status ${passed ? "passed" : ""}">${checkStatus(data)}</strong>${tests}${footer}${solution}`;
  if (passed) renderExamBar();
  else placeCursor(data);
  restorePageScroll(savedPosition);
}

function renderSolution(data) {
  const extraTip = data.fast_path && !(data.steps || []).some(step => step.text === data.fast_path);
  const lines = (data.annotated_code || []).map((item) => `
    <div class="solution-line"><code>${escapeHtml(String(item.line).padStart(3, " "))}  ${escapeHtml(item.code)}</code><span>${escapeHtml(item.purpose)}</span></div>
  `).join("");
  const steps = (data.steps || []).map((step) => `<li><b>${escapeHtml(step.title)}</b><span>${escapeHtml(step.text)}</span></li>`).join("");
  const mistakes = (data.common_mistakes || []).map((item) => `<li><b>${escapeHtml(item.title)}</b><span>${escapeHtml(item.detail)}</span></li>`).join("");
  showDetails("Подробное решение", `
    <article class="solution-card">
      <p class="explain-kicker">Подробное решение после 10 неудачных попыток</p>
      <h3>${escapeHtml(data.title || "Решение")}</h3>
      ${data.overview ? `<p>${escapeHtml(data.overview)}</p>` : ""}
      <div class="solution-io"><div><b>Что дано</b><span>${escapeHtml(data.input_format || "Смотри условие.")}</span></div><div><b>Что вывести</b><span>${escapeHtml(data.output_format || "Смотри условие.")}</span></div></div>
      <h4>${escapeHtml(data.method || "Идея метода")}</h4>
      <ol class="solution-steps">${steps}</ol>
      <h4>Почему метод работает</h4>
      <p>${escapeHtml(data.why || "")}</p>
      <h4>Код по строкам</h4>
      <div class="solution-code">${lines}</div>
      <h4>Сложность</h4>
      <p>${escapeHtml(data.complexity || "")}</p>
      <h4>Что проверить</h4>
      <ul class="solution-mistakes">${mistakes}</ul>
      ${extraTip ? `<div class="solution-fast">${escapeHtml(data.fast_path)}</div>` : ""}
    </article>
  `);
}

// Checking a program should never move the learner away from the editor.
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

function ladderKey() {
  return `${workspaceKey()}:ladder:${currentId}`;
}

function sameErrorTries(data) {
  const sig = (data.explanation && data.explanation.headline) || data.message || "";
  let prev = {};
  try {
    prev = JSON.parse(localCache.getItem(ladderKey()) || "{}");
  } catch {
    prev = {};
  }
  const tries = prev.sig === sig ? (Number(prev.tries) || 0) + 1 : 1;
  localCache.setItem(ladderKey(), JSON.stringify({ sig, tries }));
  return tries;
}

function verdictLabel(verdict) {
  return { OK: "верно", WA: "неверно", RE: "ошибка", TLE: "время", SE: "ошибка" }[verdict] || verdict;
}

function testsTable(data) {
  let nextExample = 0;
  const rows = (data.tests || []).map((test) => {
    const index = test.hidden ? -1 : nextExample++;
    const example = currentProblem?.examples[index];
    const debug = trial && editor?.debugger && example && example.stdout === test.expected &&
      (example.file_input || example.stdin === test.stdin)
      ? `<button type="button" class="ghost-link" data-debug-case="${index}" aria-label="Отладить пример ${index + 1}">По шагам</button>` : "";
    return `
    <tr>
      <td>${test.index + 1}${test.hidden ? " · скрытый" : ""}</td>
      <td><span class="pill ${escapeAttr(test.verdict)}">${escapeHtml(verdictLabel(test.verdict))}</span>${debug}</td>
      ${test.hidden ? '<td colspan="3" class="muted">Данные скрыты</td>' : `
      <td data-label="Ввод"><code>${escapeHtml(preview(example?.file_input ? example.stdin : test.stdin))}</code></td>
      <td data-label="Ожидали"><code>${escapeHtml(preview(test.expected))}</code></td>
      <td data-label="Получили"><code>${escapeHtml(test.got || test.error || "Нет вывода")}</code></td>`}
    </tr>
  `;
  }).join("");
  if (!rows) return "";
  return `<table class="tests">
      <thead><tr><th>#</th><th>Вердикт</th><th>Ввод</th><th>Ожидали</th><th>Получили</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

function testDetails(data) {
  const trace = (data.trace || []).map((step) => {
    const locals = Object.entries(step.locals || {}).map(([key, value]) => `${key} = ${value}`).join(", ");
    return `<div class="trace"><b>стр. ${escapeHtml(step.line)}</b> ${escapeHtml(locals || "—")}</div>`;
  }).join("");
  return testsTable(data) + (trace ? `<h3 class="trace-head">Ход программы на тесте</h3>${trace}` : "");
}

function examFooter(data) {
  if (examClosed) {
    const { items, done } = examCounts();
    const status = examComplete() ? "сдан" : "завершён";
    return `Зачёт ${status} · ${done} из ${items.length} <button type="button" class="ghost-link" data-exam-exit="1">К тренировкам</button>`;
  }
  const skipBit = examMode && !examSolved.has(currentId)
    ? ` <button type="button" class="ghost-link" data-exam-skip="1">Пропустить</button>`
    : "";
  if (data.status !== "ok") return skipBit;
  const next = nextUnsolvedItem();
  if (!next) return "";
  return `<button type="button" class="ghost-link" data-next="1" title="${escapeAttr(next.title)}">Дальше</button>`;
}

function readingGuide(problem) {
  const tags = new Set(problem.tags || []);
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

  const guide = fileReadingGuide(problem);
  if (guide) return guide;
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
  if (dataFilesFor(problem).length !== 1) return "";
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

function stopReview() {
  if (!activeReview) return;
  clearTimeout(activeReview.timer);
  activeReview.controller.abort();
  activeReview.box.remove();
  activeReview = null;
}

// A waiting GET completes as soon as the callback is saved. Pace short polls
// if the server is busy or doesn't support waiting yet.
function mentorStatus(url, signal) {
  return fetch(url, { cache: "no-store", signal, headers: { Prefer: "wait=8" } });
}

function nextMentorPoll(sent) {
  return Math.max(0, 1400 + Math.random() * 200 - (Date.now() - sent));
}

function watchAnsReview(attemptId, problemId, stamp, tip) {
  stopReview();
  const controller = new AbortController();
  const { signal } = controller;
  const gen = openGen;
  const started = Date.now();
  const box = document.createElement("section");
  box.className = "panel ans-review practice-assist";
  box.setAttribute("aria-live", "polite");
  box.setAttribute("aria-labelledby", "review-title");
  box.dataset.attempt = String(attemptId);
  box.innerHTML = `<h2 id="review-title">Разбор наставника</h2><p class="muted">Наставник читает твоё решение…</p>`;
  if (tip) {
    box.querySelector("h2").textContent = "Подсказка проверки";
    box.querySelector("p").before(Object.assign(document.createElement("p"), { textContent: tip }));
    box.querySelector(".muted").textContent = "Наставник готовит разбор…";
  }
  box.addEventListener("click", event => {
    if (event.target.closest("[data-tutor-ask]") && isCurrent()) askTutor("ask_review");
  });
  const label = document.createElement("small");
  label.className = "muted";
  label.dataset.draftStamp = stamp;
  label.textContent = "К предыдущей версии кода";
  box.querySelector("h2").after(label);
  const review = { attemptId, stamp, box, label, controller, ready: false, timer: null };
  activeReview = review;
  markOlderReplies();
  els.tutor.before(box);
  const isCurrent = () => gen === openGen && problemId === currentId && assistAllowed()
    && activeReview === review && box.isConnected;
  const tick = async () => {
    if (!isCurrent()) return;
    const sent = Date.now();
    let delay = 2500;
    try {
      const response = await mentorStatus(`/api/ans/review?attempt_id=${encodeURIComponent(attemptId)}`, signal);
      if (!isCurrent()) return;
      if (response.status === 401 || response.status === 403) {
        stopReview();
        return;
      }
      if (response.ok) {
        const info = await response.json();
        if (!isCurrent() || !applyAssistPolicy(info)) return;
        if (info.state === "done" && info.review) {
          review.ready = true;
          const ask = `<p class="tutor-inline"><button type="button" data-tutor-ask="ask_review">Спросить по разбору</button></p>`;
          const title = box.querySelector("h2");
          title.textContent = "Разбор наставника";
          box.replaceChildren(title, label, Object.assign(document.createElement("p"), { textContent: info.review }));
          box.insertAdjacentHTML("beforeend", ask);
          refreshTutorChrome();
          return;
        }
        if (info.state === "none") {
          stopReview();
          return;
        }
        delay = nextMentorPoll(sent);
      }
    } catch (err) { /* повторим позже */ }
    if (!isCurrent()) return;
    if (Date.now() - started > 8 * 60 * 1000) {
      box.querySelector("p.muted").textContent = "Разбор пока не пришёл. Можно задать вопрос помощнику.";
      return;
    }
    if (Date.now() - started > 65000) {
      box.querySelector("p.muted").textContent = "Разбор задерживается. Повторно нажимать «Проверить» не нужно.";
    }
    review.timer = setTimeout(tick, delay);
  };
  tick();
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
  selectTopic(els.topics.value);
  searchQuery = "";
  els.search.value = "";
  renderChips();
  renderList();
  const items = filteredProblems();
  if (topicFilter !== "все" && items[0] && (!currentProblem || currentProblem.archived || currentProblem.topic !== topicFilter)) {
    openProblem(items[0].id, true);
  }
});

els.levels.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-level]");
  if (!button) return;
  levelFilter = button.dataset.level;
  renderChips();
  renderList();
  els.levels.querySelector("[aria-pressed=true]").focus({ preventScroll: true });
});


els.search.addEventListener("input", () => {
  searchQuery = els.search.value;
  if (search.parse(searchQuery).number || /^(?:егэ|ege|№|#)/i.test(searchQuery.trim())) {
    if (topicFilter !== "все") selectTopic("все");
  }
  search.prepare(searchQuery);
  renderList();
});

els.search.addEventListener("keydown", async event => {
  if (!["Enter", "ArrowDown"].includes(event.key) || event.isComposing || examMode ||
      event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
  event.preventDefault();
  const text = searchQuery;
  if (search.parse(text).full) await search.ready();
  if (text !== searchQuery || document.activeElement !== els.search || examMode || practicePaused) return;
  const first = els.list.querySelector("button[data-id]");
  if (!first) return;
  if (event.key === "ArrowDown") {
    first.focus();
    return;
  }
  first.click();
  els.title.focus({ preventScroll: true });
});

window.addEventListener("online", () => {
  if (!examMode && !practicePaused) search.prepare(searchQuery);
});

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
  if (!problems.length) return;
  const hash = linkedId();
  const id = examMode ? hash : aliases.get(hash) || hash;
  if (id && id !== currentId && (examMode ? examIds.includes(id) : canOpenLink(id))) {
    alignLinkedTask(id);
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

copyLink.onclick = async () => {
  if (!currentProblem || examMode || practicePaused) return;
  const url = problemUrl(currentProblem.id);
  if (!await copyText(copyLink, url, "Ссылка на задачу скопирована")) {
    window.prompt("Скопируй ссылку на задачу", url);
  }
};

function copyCode() {
  copyText(els.copy, getCode());
}

function resetCode() {
  if (!currentProblem) return;
  if (!window.confirm("Вернуть заготовку? Текст в поле заменится.")) return;
  setCode(starterFor(currentProblem), true);
  persistCode();
  forgetStaleResult();
}

function nextUnsolvedItem(items = filteredProblems()) {
  const solved = solvedSet();
  if (!items.length) return null;
  const idx = items.findIndex((item) => item.id === currentId);
  const wanted = (item) => !solved.has(item.id) && (!examMode || !examSkip.has(item.id));
  const later = idx >= 0 ? items.slice(idx + 1) : items;
  const next = later.find(wanted) || items.find((item) => wanted(item) && item.id !== currentId);
  if (next || !examMode) return next || null;
  const deferred = item => !solved.has(item.id) && item.id !== currentId;
  return later.find(deferred) || items.find(deferred) || null;
}

function openNextUnsolved() {
  const next = nextUnsolvedItem();
  if (next) openProblem(next.id, true);
}

if (els.copy) els.copy.addEventListener("click", copyCode);
if (els.reset) els.reset.addEventListener("click", resetCode);
if (els.next) els.next.addEventListener("click", openNextUnsolved);
els.details.addEventListener("close", () => {
  if (!els.details.open) els.detailsBody.replaceChildren();
});
els.detailsBody.addEventListener("click", event => {
  const button = event.target.closest("[data-debug-case]");
  if (!button || !lastCheck || !assistAllowed()) return;
  closeDetails();
  trial?.startDebug(Number(button.dataset.debugCase));
});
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
  if (event.target.closest("[data-show-tests]")) {
    if (lastCheck && assistAllowed()) showDetails("Результаты тестов", testDetails(lastCheck));
    return;
  }
  if (event.target.closest("[data-retry-check]")) {
    check();
    return;
  }
  const solution = event.target.closest("[data-view-solution]");
  if (solution) {
    viewSolution(solution);
    return;
  }
  if (event.target.closest("[data-next]")) openNextUnsolved();
  if (event.target.closest("[data-exam-exit]")) stopExam();
  if (event.target.closest("[data-exam-skip]")) skipExamTask();
});

async function viewSolution(button) {
  if (!currentId || !assistAllowed()) return;
  const generation = openGen;
  button.parentElement.querySelector("[data-solution-error]")?.remove();
  button.disabled = true;
  button.textContent = "Открываю решение…";
  try {
    const response = await fetch("/api/solution/view", {
      method: "POST",
      headers: csrfHeaders(),
      body: JSON.stringify({ problem_id: currentId }),
    });
    const data = await response.json().catch(() => ({}));
    if (generation !== openGen || !applyAssistPolicy(data) || !button.isConnected) return;
    if (!response.ok) throw new Error(data.detail || "Не удалось открыть решение");
    button.disabled = false;
    button.textContent = "Подробное решение";
    renderSolution(data);
  } catch (error) {
    if (generation !== openGen || !assistAllowed() || !button.isConnected) return;
    button.disabled = false;
    button.textContent = "Подробное решение";
    const note = document.createElement("p");
    note.dataset.solutionError = "";
    note.className = "banner warn";
    note.textContent = error.message;
    button.insertAdjacentElement("afterend", note);
  }
}
els.progressCard.addEventListener("toggle", () => {
  if (els.progressCard.open) renderLearningProgress();
});
if (els.progressRecommendations) {
  els.progressRecommendations.addEventListener("click", (event) => {
    const button = event.target.closest("[data-progress-task]");
    if (button) {
      const item = problems.find((p) => p.id === button.dataset.progressTask);
      if (!item || examMode) return;
      clearFilters(item.topic);
      els.progressCard.open = false;
      catalogToggle.setAttribute("aria-expanded", "false");
      openProblem(item.id, true);
    }
  });
}

if (els.startExam) els.startExam.addEventListener("click", startExam);
if (els.examExit) els.examExit.addEventListener("click", stopExam);
if (els.examSkip) els.examSkip.addEventListener("click", skipExamTask);
if (els.examDownload) els.examDownload.addEventListener("click", () => {
  if (examClosed && currentProblem?.id === currentId) downloadPythonDraft(getCode());
});
if (els.onboardOk) {
  els.onboardOk.addEventListener("click", () => {
    localCache.setItem("onboard", "1");
    renderOnboard();
  });
}

function assistAllowed() {
  return Boolean(currentProblem && currentProblem.id === currentId && !examMode && !practicePaused
    && currentProblem.practice_assist !== false && !window.studentAccount?.closing?.() && els.tutor);
}

function clearAssistance() {
  trial?.open(null);
  editor?.clearRunResult?.();
  cancelTutorRequest();
  stopReview();
  closeDetails();
  syncAssistVisibility();
  els.coach?.classList.add("hidden");
  els.readHelp?.classList.add("hidden");
  els.readHelp?.replaceChildren();
  if (els.mistakeGuide) els.mistakeGuide.hidden = true;
  if (els.tutorHistory) els.tutorHistory.replaceChildren();
  if (els.tutorDepth) els.tutorDepth.textContent = "Шаг 1 · Направление";
  ideaStepsCache = [];
  renderIdeaSteps();
}

function applyAssistPolicy(data) {
  if (data.practice_assist === false && !examMode && currentProblem && currentProblem.practice_assist !== false) {
    ++tutorStatusGeneration;
    currentProblem.practice_assist = false;
    lastCheck = null;
    clearAssistance();
    setResultOpen(false);
    els.result.replaceChildren();
  }
  return assistAllowed();
}

window.addEventListener("accountreset", () => {
  ++openGen;
  ++checkGeneration;
  checkController?.abort();
  currentProblem = null;
  clearAssistance();
});

function syncAssistVisibility() {
  const show = assistAllowed();
  els.practiceLock.hidden = examMode || currentProblem?.practice_assist !== false;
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
    const raw = sessionCache.getItem(tutorHistoryKey(id));
    const data = raw ? JSON.parse(raw) : [];
    return Array.isArray(data) ? data : [];
  } catch {
    return [];
  }
}

function saveTutorHistory(id, items) {
  sessionCache.setItem(tutorHistoryKey(id), JSON.stringify(items.slice(-24)));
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

function markOlderReplies() {
  const labels = [...els.tutorHistory.querySelectorAll("[data-draft-stamp]")];
  if (activeReview) labels.push(activeReview.label);
  if (!labels.length) return;
  const stamp = codeStamp(getCode());
  for (const label of labels) label.hidden = label.dataset.draftStamp === stamp;
}

function renderTutorHistory(options = {}) {
  if (!els.tutorHistory) return;
  const items = loadTutorHistory(currentId);
  if (options.question) items.push(options.question);
  const pending = options.pending
    ? `<article class="tutor-msg assistant pending"><p>Наставник готовит ответ…</p></article>`
    : "";
  els.tutorHistory.innerHTML = items.map((item, index) => {
    const fresh = options.fresh && index === items.length - 1 && item.role !== "student";
    return `
    <article class="tutor-msg ${item.role === "student" ? "student" : "assistant"}${fresh ? " fresh" : ""}">
      ${item.stamp ? `<small class="muted" data-draft-stamp="${escapeAttr(item.stamp)}">К предыдущей версии кода</small>` : ""}
      ${renderSafeMarkdown(item.text || "")}
    </article>`;
  }).join("") + pending;
  markOlderReplies();
  els.tutorHistory.scrollTop = els.tutorHistory.scrollHeight;
}

function tutorChipList() {
  const selection = editorSelection().trim();
  const status = lastCheck && lastCheck.status;
  const chips = [];
  if (activeReview?.ready) chips.push(["explain_review", "Поясни разбор проще"]);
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
    const active = button.dataset.tutorChip === tutorRequest?.action;
    button.disabled = Boolean(tutorRequest);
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
  if (hasButtons && (tutorChipPointer || tutorRequest || key === tutorChipKey)) {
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
  if (activeReview?.ready) sees.push(lastCheck ? "разбор наставника" : "разбор последней попытки");
  return `Вижу: ${sees.join(" · ")}`;
}

function refreshTutorChrome() {
  syncAssistVisibility();
  if (!assistAllowed() || !currentId) return;
  if (els.tutorSees) els.tutorSees.textContent = localSeesLine();
  renderTutorChips();
  if (!tutorRequest) renderTutorHistory();
  return refreshTutorStatus();
}

async function refreshTutorStatus(manual = false) {
  if (!currentProblem || examMode || practicePaused || window.studentAccount?.closing?.()) return;
  const loggedIn = window.studentAccount ? window.studentAccount.loggedIn() : Boolean(sessionName);
  if (!loggedIn) return;
  const gen = openGen;
  const statusGeneration = ++tutorStatusGeneration;
  const wasLocked = currentProblem.practice_assist === false;
  const notice = els.practiceLock.querySelector('[role="status"]');
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10000);
  if (manual) notice.textContent = "Проверяю доступ…";
  try {
    const response = await fetch(`/api/tutor/status?problem_id=${encodeURIComponent(currentId)}`, {
      cache: "no-store", signal: controller.signal,
    });
    const data = await response.json();
    if (gen !== openGen || statusGeneration !== tutorStatusGeneration) return;
    if (data.practice_assist === false) {
      applyAssistPolicy(data);
      notice.textContent = data.detail || "Помощник и разборы закрыты до конца проверочной работы.";
      return;
    }
    if (!response.ok || !data.ok) throw new Error("status");
    if (wasLocked) {
      // Keep the draft in the editor until the complete practice card arrives.
      const card = await fetchProblem(currentId, controller.signal);
      if (gen !== openGen || statusGeneration !== tutorStatusGeneration) return;
      if (card.id !== currentId || card.practice_assist !== true) throw new Error("locked");
      if (checkController) {
        notice.textContent = "Дождись проверки программы и обнови доступ.";
        return;
      }
      persistCode();
      await openProblem(currentId, false, card);
      return;
    }
    if (!assistAllowed()) return;
    if (els.tutorDepth) {
      els.tutorDepth.textContent = `Шаг ${data.hint_level || 1} · ${data.hint_title || "Направление"}`;
    }
    if (els.tutorNote) els.tutorNote.textContent = data.anti_spoiler || "Подсказываю по шагам, готовый ответ не выдаю";
    // Only watchAnsReview enables follow-ups, once the review is visible.
    // This metadata request can finish before the review itself arrives.
    if (els.tutorSees) els.tutorSees.textContent = localSeesLine();
    renderTutorChips();
  } catch {
    if (gen === openGen && statusGeneration === tutorStatusGeneration && wasLocked) {
      notice.textContent = "Не удалось проверить доступ. Попробуй ещё раз.";
    }
  } finally {
    clearTimeout(timeout);
  }
}

function updatePractice(data, changed) {
  practicePaused = !data.practice;
  if (practicePaused) {
    if (!changed) return;
    persistCode();
    ++openGen;
    ++tutorStatusGeneration;
    ++checkGeneration;
    checkController?.abort();
    checkController = null;
    els.run.textContent = "Проверить";
    lastCheck = null;
    clearAssistance();
    setResultOpen(false);
    els.result.replaceChildren();
    return;
  }
  if (examMode && data.exam) syncExamProgress(data.exam);
  if (changed) {
    if (!problems.length || !currentId) return location.reload();
    if (!currentProblem) return openProblem(currentId, false);
    // Never replay cached explanations while an assessment is active or
    // the server has yet to confirm this pupil's access.
    if (studentId && !examMode && data.practice_assist !== true) applyAssistPolicy({ practice_assist: false });
    openProblem(currentId, false, currentProblem);
  }
  if (!currentProblem || examMode) return;
  if (data.practice_assist === false) applyAssistPolicy(data);
  if (data.practice_assist === true && !assistAllowed() && !checkController) refreshTutorStatus();
}

els.practiceRefresh.addEventListener("click", () => refreshTutorStatus(true));

function openTutorPanel() {
  if (!assistAllowed() || !els.tutor) return;
  if (editor) editor.exitFull();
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

function finishTutorRequest(request) {
  if (tutorRequest !== request) return;
  clearTimeout(request.timeout);
  tutorRequest = null;
  setTutorLoading(false);
  if (assistAllowed()) renderTutorChips();
}

function cancelTutorRequest() {
  const request = tutorRequest;
  if (!request) return;
  finishTutorRequest(request);
  request.controller.abort();
  if (assistAllowed()) renderTutorHistory();
}

async function askTutor(action) {
  const preset = String(action || "").trim();
  if (!preset || tutorRequest || !assistAllowed()) return;
  const aboutReview = preset === "ask_review" || preset === "explain_review";
  if (aboutReview && !activeReview?.ready) return;
  const review = aboutReview ? activeReview : null;
  // For a review follow-up the server loads the checked program by attempt ID.
  const context = review ? { attempt_id: review.attemptId }
    : { code: getCode(), selection: editorSelection(), attempt_id: lastCheck?.attempt_id || 0 };
  const request = { action: preset, review, controller: new AbortController() };
  const stillOpen = () => tutorRequest === request && assistAllowed();
  tutorRequest = request;
  request.timeout = setTimeout(() => {
    if (!stillOpen()) return;
    cancelTutorRequest();
    pushTutorMessage("Наставник не успел ответить. Попробуй ещё раз.");
  }, 150000);
  openTutorPanel();
  setTutorLoading(true);
  renderTutorChips();
  try {
    const loggedIn = await ensureSession();
    if (!stillOpen()) return;
    if (!loggedIn) {
      window.studentAccount.focus();
      return;
    }
    const question = { role: "student", text: chipLabel(preset) };
    renderTutorHistory({ pending: true, question });
    const signal = request.controller.signal;
    let response = await fetch("/api/tutor/ask", {
      method: "POST",
      headers: csrfHeaders(),
      signal,
      body: JSON.stringify({
        problem_id: currentId, action: preset, ...context,
      }),
    });
    let data = await response.json();
    if (!stillOpen() || !applyAssistPolicy(data)) return;
    if (response.ok && data.state === "pending" && data.request_id) {
      const result = await pollTutorReply(data.request_id, signal);
      if (!stillOpen() || !result || !applyAssistPolicy(result.data)) return;
      ({ data, response } = result);
    }
    if (!response.ok || !data.reply) {
      pushTutorMessage(data.detail || "Помощник сейчас недоступен.");
      return;
    }
    const history = loadTutorHistory(currentId);
    const stamp = ["start", "read", "idea", "hint"].includes(preset) ? null : review?.stamp ?? codeStamp(context.code);
    history.push(question, { role: "assistant", text: data.reply, stamp });
    saveTutorHistory(currentId, history);
    if (els.tutorDepth) {
      els.tutorDepth.textContent = `Шаг ${data.hint_level || 1} · ${data.hint_title || "Направление"}`;
    }
    if (els.tutorSees) els.tutorSees.textContent = localSeesLine();
    if (els.tutorNote && data.anti_spoiler) els.tutorNote.textContent = data.anti_spoiler;
    renderTutorHistory({ fresh: true });
    scrollNodeIntoPage(els.tutorHistory && els.tutorHistory.lastElementChild);
  } catch {
    if (stillOpen()) pushTutorMessage("Не удалось связаться с помощником. Попробуй ещё раз.");
  } finally {
    finishTutorRequest(request);
  }
}

async function pollTutorReply(requestId, signal) {
  while (!signal.aborted) {
    const sent = Date.now();
    try {
      const response = await mentorStatus(`/api/tutor/status/${encodeURIComponent(requestId)}`, signal);
      if (response.status >= 500) throw new Error("Status temporarily unavailable");
      const data = await response.json();
      if (!response.ok || data.state !== "pending" || data.practice_assist === false) return { response, data };
      await waitMs(nextMentorPoll(sent));
    } catch {
      if (signal.aborted) break;
      // Only retry the status GET, never submit the question twice.
      await waitMs(2000);
    }
  }
  return null;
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
  const gen = openGen;
  ideaStepsCache = [];
  ideaShown = Number(sessionCache.getItem(ideaKey(id)) || 0) || 0;
  renderIdeaSteps();
  if (!assistAllowed() || !id) return;
  const loggedIn = window.studentAccount ? window.studentAccount.loggedIn() : Boolean(sessionName);
  if (!loggedIn) {
    if (els.ideaReveal) {
      els.ideaReveal.disabled = false;
      els.ideaReveal.textContent = "Войти для подсказок";
    }
    return;
  }
  try {
    const response = await fetch(`/api/tutor/idea?problem_id=${encodeURIComponent(id)}`, { cache: "no-store" });
    const data = await response.json();
    if (gen !== openGen || id !== currentId || !applyAssistPolicy(data)) return;
    if (!response.ok) throw new Error("idea");
    if (!Array.isArray(data.steps) || !data.steps.length) throw new Error("steps");
    ideaStepsCache = data.steps;
    renderIdeaSteps();
  } catch {
    if (gen !== openGen || !assistAllowed() || !els.ideaReveal) return;
    els.ideaReveal.disabled = false;
    els.ideaReveal.textContent = "Загрузить подсказки ещё раз";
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
  if (els.ideaReveal) {
    els.ideaReveal.classList.toggle("hidden", shown > 0);
    els.ideaReveal.disabled = !total;
    els.ideaReveal.textContent = total ? "Показать первый шаг" : "Загрузка…";
  }
  if (els.ideaNext) {
    els.ideaNext.classList.toggle("hidden", shown === 0 || shown >= total);
    if (shown < total) els.ideaNext.textContent = `Следующий шаг · ${shown + 1} из ${total}`;
  }
}

function revealIdeaStep() {
  if (!assistAllowed() || !currentProblem) return;
  if (!ideaStepsCache.length) {
    if (window.studentAccount && !window.studentAccount.loggedIn()) window.studentAccount.focus();
    else loadIdeaSteps(currentId);
    return;
  }
  ideaShown = Math.min(ideaStepsCache.length, ideaShown + 1);
  sessionCache.setItem(ideaKey(currentId), String(ideaShown));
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
        if (!tutorRequest) renderTutorChips();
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
    if (tutorChipPointer || tutorRequest) {
      if (els.tutorSees) els.tutorSees.textContent = localSeesLine();
      return;
    }
    renderTutorChips();
    if (els.tutorSees) els.tutorSees.textContent = localSeesLine();
  });
}

bindTutorUi();
setupEditor();
boot();
const checkPractice = watchPracticePage(editor, updatePractice, () =>
  examMode && !examClosed ? `?exam_id=${examId}` : studentId && !examMode ? "?assist=1" : "");
