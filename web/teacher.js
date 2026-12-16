const loginPanel = document.getElementById("login-panel");
const board = document.getElementById("board");
const stats = document.getElementById("stats");
const grid = document.getElementById("grid");
const attemptBox = document.getElementById("attempt");
const trendBox = document.getElementById("trend");
const logout = document.getElementById("logout");
const loginForm = document.getElementById("login-form");
const loginError = document.getElementById("login-error");
const pin = document.getElementById("pin");
const boardSearch = document.getElementById("board-search");
const boardTopic = document.getElementById("board-topic");
const boardCols = document.getElementById("board-cols");
const boardPeriod = document.getElementById("board-period");
const boardAuto = document.getElementById("board-auto");
const boardRefresh = document.getElementById("board-refresh");
const practiceText = document.getElementById("practice-lock-text");
const practiceToggle = document.getElementById("practice-lock-toggle");

let teacherCsrf = "";
let problems = [];
let summary = { students: [], total_attempts: 0, total_students: 0, stuck: [], topics: [], hard_tasks: [], inactive: [], exams: { live: [], recent: [] }, solution_views: [], controls: { latest: [], live: [] } };
let solutionViews = [];
let topicFilter = "все";
let classFilter = "";
let groups = [];
let colMode = "attempted";
let period = "all";
let query = "";
let openCell = null;
let refreshTimer = 0;

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function ruPlural(n, one, few, many) {
  const value = Math.abs(Number(n) || 0);
  const n100 = value % 100;
  const n10 = value % 10;
  const word = n10 === 1 && n100 !== 11 ? one : n10 >= 2 && n10 <= 4 && (n100 < 10 || n100 >= 20) ? few : many;
  return `${value} ${word}`;
}

function when(ts) {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleString("ru-RU", { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" });
}

function periodStart() {
  if (period === "all") return 0;
  if (period === "lesson") return Date.now() / 1000 - 45 * 60;
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  return start.getTime() / 1000;
}

function inPeriod(ts) {
  if (period === "all") return true;
  if (!ts) return false;
  const now = Date.now() / 1000;
  if (period === "lesson") return now - ts <= 45 * 60;
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  return ts >= start.getTime() / 1000;
}

function readCookie(name) {
  const parts = document.cookie.split(";").map((item) => item.trim());
  for (const part of parts) {
    if (part.startsWith(`${name}=`)) return decodeURIComponent(part.slice(name.length + 1));
  }
  return "";
}

function csrfHeaders(extra) {
  const headers = Object.assign({ "Content-Type": "application/json" }, extra || {});
  const token = teacherCsrf || readCookie("teacher_csrf");
  if (token) headers["X-CSRF-Token"] = token;
  return headers;
}

function clearTeacherState() {
  teacherCsrf = "";
  summary = { students: [], total_attempts: 0, total_students: 0, stuck: [], topics: [], hard_tasks: [], inactive: [], exams: { live: [], recent: [] }, solution_views: [], controls: { latest: [], live: [] } };
  openCell = null;
  query = "";
  if (boardSearch) boardSearch.value = "";
  if (attemptBox) {
    attemptBox.classList.add("hidden");
    attemptBox.innerHTML = "";
  }
  if (grid) grid.innerHTML = "";
  if (stats) stats.innerHTML = "";
  const classroom = document.getElementById("classroom");
  if (classroom) classroom.innerHTML = "";
}

async function api(url, options) {
  const opts = options || {};
  if (opts.method && opts.method !== "GET") {
    opts.headers = csrfHeaders(opts.headers);
  }
  const response = await fetch(url, opts);
  if (response.status === 401) {
    stopAuto();
    clearTeacherState();
    showLogin();
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.detail || "Ошибка запроса");
    error.status = response.status;
    throw error;
  }
  return data;
}

async function boot() {
  teacherCsrf = readCookie("teacher_csrf");
  try {
    const me = await api("/api/teacher/me");
    if (me.ok) {
      await showBoard();
      return;
    }
  } catch {
    showLogin();
    return;
  }
  showLogin();
}

function renderPractice(open) {
  if (!practiceText || !practiceToggle) return;
  practiceText.textContent = open
    ? "Задачи, песочница и разборы открыты."
    : "Сейчас у учеников открыта только контрольная. Задачи, песочница и готовые решения выключены.";
  practiceToggle.textContent = open ? "Оставить только контрольную" : "Включить задачи обратно";
  practiceToggle.dataset.open = open ? "1" : "0";
}

function fillTopicFilter() {
  const topics = ["все", ...[...new Set(problems.map((item) => item.topic))]];
  boardTopic.innerHTML = topics.map((topic) => `<option value="${escapeHtml(topic)}">${escapeHtml(topic)}</option>`).join("");
  boardTopic.value = topicFilter;
}

function showLogin() {
  stopAuto();
  loginPanel.classList.remove("hidden");
  board.classList.add("hidden");
  logout.classList.add("hidden");
}

function renderGroups() {
  const box = document.getElementById("groups");
  const classSelect = document.getElementById("control-class");
  const topicSelect = document.getElementById("control-topic");
  const boardClass = document.getElementById("board-class");
  if (classSelect) {
    classSelect.innerHTML = groups.length
      ? groups.map((item) => `<option value="${escapeHtml(item.id)}">${escapeHtml(item.name)}</option>`).join("")
      : `<option value="">Сначала создай группу</option>`;
  }
  if (topicSelect && problems.length && !topicSelect.options.length) {
    const topics = [...new Set(problems.map((item) => item.topic))];
    topicSelect.innerHTML = [`<option value="">любая</option>`]
      .concat(topics.map((topic) => `<option value="${escapeHtml(topic)}">${escapeHtml(topic)}</option>`))
      .join("");
  }
  if (boardClass) {
    const current = classFilter;
    boardClass.innerHTML = `<option value="">Все группы</option>${groups.map((item) => `<option value="${escapeHtml(item.id)}">${escapeHtml(item.name)}</option>`).join("")}`;
    boardClass.value = current;
  }
  if (!box) return;
  if (!groups.length) {
    box.innerHTML = `<p class="muted">Групп пока нет.</p>`;
    return;
  }
  box.innerHTML = groups.map((item) => {
    const people = item.members.length
      ? item.members.map((member) => escapeHtml(member.name)).join(", ")
      : "пока никто не ввёл код";
    const paper = item.control
      ? `<p class="muted">${escapeHtml(item.control.title)} · ${item.control.problem_ids.length} задач</p>`
      : "";
    return `<article class="classroom-card"><h3>${escapeHtml(item.name)}</h3><p>Код группы: <b>${escapeHtml(item.join_code)}</b></p><p class="muted">${people}</p>${paper}</article>`;
  }).join("");
}

async function loadGroups() {
  const data = await api("/api/teacher/classes");
  groups = data.classes || [];
  renderGroups();
}

async function showBoard() {
  loginPanel.classList.add("hidden");
  board.classList.remove("hidden");
  logout.classList.remove("hidden");
  problems = await api("/api/problems");
  fillTopicFilter();
  const me = await api("/api/teacher/me");
  renderPractice(me.practice !== false);
  await loadGroups();
  await loadSummary();
  boardSearch.focus();
}

async function loadSummary() {
  summary = await api("/api/teacher/summary");
  solutionViews = summary.solution_views || [];
  renderStats();
  renderGrid();
}

function roster() {
  const q = query.trim().toLowerCase();
  let students = summary.students.filter((item) => inPeriod(item.last_ts));
  if (classFilter) {
    const group = groups.find((item) => item.id === classFilter);
    const ids = new Set((group && group.members ? group.members : []).map((item) => item.id));
    students = students.filter((item) => ids.has(item.id));
  }
  if (!q) return students;
  const nameHits = students.filter((item) => item.name.toLowerCase().includes(q));
  if (nameHits.length) return nameHits;
  return students;
}

function renderStats() {
  const students = roster();
  const attempted = new Set();
  let solved = 0;
  const topicIds = topicFilter === "все" ? [] : problems.filter((item) => item.topic === topicFilter).map((item) => item.id);
  let topicSolved = 0;
  for (const student of students) {
    solved += student.solved || 0;
    for (const id of Object.keys(student.problems || {})) attempted.add(id);
    if (topicIds.length) {
      topicSolved += topicIds.filter((id) => student.problems?.[id]?.best_status === "ok").length;
    }
  }
  const topicStat = topicIds.length
    ? `<article class="stat"><b>${topicSolved}</b><span>сдач по теме</span></article>`
    : `<article class="stat"><b>${attempted.size} / ${problems.length}</b><span>задач трогали</span></article>`;
  stats.innerHTML = `
    <article class="stat"><b>${students.length}</b><span>учеников в срезе</span></article>
    <article class="stat"><b>${solved}</b><span>сдач задач</span></article>
    ${topicStat}
    <article class="stat"><b>${summary.total_attempts}</b><span>${ruPlural(summary.total_attempts, "попытка", "попытки", "попыток").replace(/^\d+\s/, "")} всего</span></article>
  `;
  renderAnalytics();
  renderClassroom();
}

function renderWorkOnErrors() {
  const topics = (summary.weak_topics && summary.weak_topics.length)
    ? summary.weak_topics
    : (summary.topics || []).filter((item) => item.unsolved).slice().sort((a, b) => (b.unsolved || 0) - (a.unsolved || 0));
  const hard = summary.hard_tasks || [];
  const shown = topics.filter((item) => item.unsolved).slice(0, 6);
  if (!shown.length) {
    return `<p class="muted">Пока нет тем, где ученики застряли.</p>`;
  }
  return shown.map((topic) => {
    const tasks = hard.filter((item) => item.topic === topic.topic && item.stuck_students).slice(0, 4);
    const taskHtml = tasks.length
      ? `<ul>${tasks.map((item) => `<li><button type="button" class="ghost-link" data-find-problem="${escapeHtml(item.problem_id)}">${escapeHtml(item.title)}</button> · не сдали: ${item.stuck_students} · неудачных попыток: ${item.fails}</li>`).join("")}</ul>`
      : "";
    return `<section class="weak-topic"><h4>${escapeHtml(topic.topic)}</h4><p class="muted">${topic.solved} пар сдано · ${topic.unsolved} пар ещё не сдано · всего ${topic.attempted} пар «ученик и задача» · ${topic.success_rate}% успеха</p>${taskHtml}</section>`;
  }).join("");
}

function renderAnalytics() {
  const box = document.getElementById("analytics");
  if (!box) return;
  const topics = (summary.topics || []).filter((item) => item.attempts);
  const inactive = (summary.inactive || []).slice(0, 8);
  const hardTasks = (summary.hard_tasks || []).slice(0, 8);
  box.innerHTML = `
    <article class="classroom-card wide">
      <h3>Работа над ошибками</h3>
      <p class="muted">Темы, где есть несданные задачи, и сами эти задачи. Нажми задачу, чтобы найти её в журнале.</p>
      ${renderWorkOnErrors()}
    </article>
    <article class="classroom-card">
      <h3>Темы класса</h3>
      ${topics.length ? `<ul>${topics.slice(0, 8).map((item) => `<li><b>${escapeHtml(item.topic)}</b> · ${item.solved} из ${item.attempted} пар «ученик и задача» сдано${item.unsolved ? ` · ${item.unsolved} пар ещё нет` : ""} · ${item.success_rate}% успеха</li>`).join("")}</ul>` : `<p class="muted">Пока нет данных по темам.</p>`}
    </article>
    <article class="classroom-card">
      <h3>Самые сложные задачи</h3>
      ${hardTasks.length ? `<ul>${hardTasks.map((item) => `<li><button type="button" class="ghost-link" data-find-problem="${escapeHtml(item.problem_id)}">${escapeHtml(item.title)}</button> · ${escapeHtml(item.topic || "")} · ${item.stuck_students || 0} не сдали · ${item.fails} неудач</li>`).join("")}</ul>` : `<p class="muted">Пока недостаточно попыток.</p>`}
    </article>
    <article class="classroom-card">
      <h3>Нет активности 45+ минут</h3>
      ${inactive.length ? `<ul>${inactive.map((item) => `<li><button type="button" class="ghost-link" data-find="${escapeHtml(item.name)}">${escapeHtml(item.name)}</button></li>`).join("")}</ul>` : `<p class="muted">Все ученики активны.</p>`}
    </article>
  `;
}

function findStudentFrom(event) {
  const button = event.target.closest("[data-find]");
  if (!button) return;
  query = button.dataset.find || "";
  boardSearch.value = query;
  renderStats();
  renderGrid();
}

function findProblemFrom(event) {
  const button = event.target.closest("[data-find-problem]");
  if (!button) return;
  query = button.dataset.findProblem || "";
  boardSearch.value = query;
  boardCols.value = "all";
  colMode = "all";
  renderStats();
  renderGrid();
}

function visibleProblems() {
  const students = roster();
  const attempted = new Set();
  for (const student of students) {
    for (const id of Object.keys(student.problems || {})) attempted.add(id);
  }
  const q = query.trim().toLowerCase();
  const nameHits = q ? students.filter((item) => item.name.toLowerCase().includes(q)) : [];
  return problems.filter((problem) => {
    if (topicFilter !== "все" && problem.topic !== topicFilter) return false;
    if (colMode === "attempted" && !attempted.has(problem.id)) return false;
    if (colMode === "help" && !students.some((student) => {
      const cell = student.problems?.[problem.id];
      return cell && cell.best_status !== "ok";
    })) return false;
    if (!q) return true;
    const titleHit = problem.title.toLowerCase().includes(q) || problem.id.toLowerCase().includes(q);
    if (titleHit) return true;
    if (nameHits.length) return true;
    return false;
  });
}

function problemTitle(id) {
  return problems.find((item) => item.id === id)?.title || id;
}

function problemTopic(id) {
  return problems.find((item) => item.id === id)?.topic || "";
}

function renderClassroom() {
  const box = document.getElementById("classroom");
  if (!box) return;
  const live = (summary.exams && summary.exams.live) || [];
  const recent = (summary.exams && summary.exams.recent) || [];
  const stuck = (summary.stuck || []).filter((item) => inPeriod(item.ts)).slice(0, 12);
  const liveHtml = live.length
    ? `<ul>${live.map((item) => `<li><button type="button" class="ghost-link" data-find="${escapeHtml(item.student)}">${escapeHtml(item.student)}</button> · ${escapeHtml(item.topic)} · ${item.solved}/${item.total}</li>`).join("")}</ul>`
    : `<p class="muted">Сейчас никто не пишет зачёт.</p>`;
  const stuckHtml = stuck.length
    ? `<ul>${stuck.map((item) => `<li><button type="button" class="ghost-link" data-find="${escapeHtml(item.student)}">${escapeHtml(item.student)}</button> · ${escapeHtml(problemTopic(item.problem_id))} · ${escapeHtml(problemTitle(item.problem_id))} · ${ruPlural(item.attempts, "попытка", "попытки", "попыток")}, не сдано</li>`).join("")}</ul>`
    : `<p class="muted">Нет учеников с тремя и больше неудачами на одной задаче.</p>`;
  const views = solutionViews.filter((item) => inPeriod(item.ts)).slice(0, 12);
  const viewsHtml = views.length
    ? `<ul>${views.map((item) => `<li><b>${escapeHtml(item.student)}</b> · ${escapeHtml(problemTitle(item.problem_id))} · ${when(item.ts)}</li>`).join("")}</ul>`
    : `<p class="muted">Пока никто не открывал подробное решение.</p>`;
  const recentHtml = recent.length
    ? `<p class="muted">${recent.slice(0, 6).map((item) => `${escapeHtml(item.student)}: ${item.solved}/${item.total} «${escapeHtml(item.topic)}»`).join(" · ")}</p>`
    : "";
  const controls = summary.controls || { latest: [], live: [] };
  const controlRows = (controls.latest || []).filter((item) => inPeriod(item.ts));
  const controlLive = controls.live || [];
  const controlLiveHtml = controlLive.length
    ? `<p class="muted">Сейчас пишут: ${controlLive.map((item) => escapeHtml(item.student)).join(", ")}</p>`
    : "";
  const handed = controlRows.filter((item) => item.status === "ok").length;
  const controlSummary = controlRows.length
    ? `<p class="muted">Сдали ${handed} из ${controlRows.length}. В работе рядом с ответом ученика стоит верный.</p>`
    : "";
  const controlShown = [...controlRows].sort((a, b) => a.percent - b.percent || a.passed - b.passed);
  const controlTable = controlShown.length
    ? `<table class="board-table control-board">
        <thead><tr><th>Ученик</th><th>Результат</th><th>Балл</th><th>Процент</th><th>Когда</th></tr></thead>
        <tbody>${controlShown.map((item) => {
          const passed = item.status === "ok";
          return `<tr>
            <td><button type="button" class="ghost-link" data-control="${item.id}" data-student="${escapeHtml(item.student)}">${escapeHtml(item.student)}</button></td>
            <td class="${passed ? "ok" : "bad"}">${passed ? "Сдал" : "Не сдал"}</td>
            <td>${item.passed} из ${item.total}</td>
            <td>${item.percent}%</td>
            <td>${when(item.ts)}${item.attempts > 1 ? ` · ${item.attempts} сдачи` : ""}</td>
          </tr>`;
        }).join("")}</tbody>
      </table>`
    : `<p class="muted">Пока никто не сдавал контрольную.</p>`;
  const misses = controlDifficulty(controlRows);
  const missList = misses.length
    ? `<ul class="control-misses">${misses.slice(0, 12).map((item) => `<li><b>${item.ok} из ${item.total}</b> верно · ${escapeHtml(item.label)}</li>`).join("")}</ul>${misses.length > 12 ? `<p class="muted">Ещё ${misses.length - 12} задач, где были ошибки.</p>` : ""}`
    : (controlRows.length ? `<p class="muted">В этих работах нет задач с ошибкой.</p>` : "");
  box.innerHTML = `
    <article class="classroom-card controls-card">
      <div class="control-tools">
        <h3>Контрольные</h3>
        <button type="button" class="ghost-link" data-export-controls="1">Скачать работы</button>
      </div>
      ${controlSummary}
      ${controlLiveHtml}
      ${controlTable}
      ${missList ? `<h3>Где ошиблись</h3>${missList}` : ""}
    </article>
    <article class="classroom-card">
      <h3>Сейчас пишут зачёт</h3>
      ${liveHtml}
      ${recentHtml}
    </article>
    <article class="classroom-card">
      <h3>Кто застрял</h3>
      ${stuckHtml}
    </article>
    <article class="classroom-card solution-views-card">
      <h3>Кто посмотрел решения</h3>
      ${viewsHtml}
    </article>
  `;
}

function controlDifficulty(rows) {
  const map = new Map();
  for (const paper of rows) {
    for (const item of paper.items || []) {
      const label = `${item.topic || ""} · ${item.title || ""}`.replace(/^ · | · $/g, "");
      if (!label) continue;
      const stat = map.get(label) || { label, ok: 0, total: 0 };
      stat.total += 1;
      if (item.ok) stat.ok += 1;
      map.set(label, stat);
    }
  }
  return [...map.values()]
    .filter((item) => item.ok < item.total)
    .sort((a, b) => (a.ok / a.total) - (b.ok / b.total) || b.total - a.total);
}

function topicScore(student) {
  if (topicFilter === "все") return `${student.solved} сдано · ${ruPlural(student.attempts, "попытка", "попытки", "попыток")} · ${when(student.last_ts)}`;
  const ids = problems.filter((item) => item.topic === topicFilter).map((item) => item.id);
  const done = ids.filter((id) => student.problems?.[id]?.best_status === "ok").length;
  return `${done}/${ids.length} по теме · ${ruPlural(student.attempts, "попытка", "попытки", "попыток")} · ${when(student.last_ts)}`;
}

function renderGrid() {
  const rowsData = roster();
  if (!summary.students.length) {
    grid.innerHTML = `<p class="muted">Пока никто не отправлял решения. Пусть ученики укажут имя и нажмут «Проверить».</p>`;
    return;
  }
  if (!rowsData.length) {
    grid.innerHTML = `<p class="muted">В этом периоде никого нет. Переключи «Всё время», если журнал за сегодня пуст.</p>`;
    return;
  }
  const cols = visibleProblems();
  if (!cols.length) {
    grid.innerHTML = `<p class="muted">Нет задач в этом фильтре. Переключи «Все задачи» или сбрось поиск.</p>`;
    return;
  }
  const head = cols.map((problem) => `<th title="${escapeHtml(problem.title)}">${escapeHtml(problem.title)}</th>`).join("");
  const viewCounts = new Map();
  for (const item of solutionViews.filter((item) => inPeriod(item.ts))) {
    const key = `${item.student}\u0000${item.problem_id}`;
    viewCounts.set(key, (viewCounts.get(key) || 0) + 1);
  }
  const rows = rowsData.map((student) => {
    const cells = cols.map((problem) => {
      const cell = student.problems[problem.id];
      if (!cell || (colMode === "help" && cell.best_status === "ok")) {
        return `<td class="cell empty">—</td>`;
      }
      const klass = cell.best_status === "ok" ? "ok" : cell.best_status === "syntax" ? "warn" : "bad";
      const label = cell.best_status === "ok" ? "сдано" : `${cell.passed}/${cell.total}`;
      const attemptId = cell.best_attempt_id || cell.attempt_id;
      const views = viewCounts.get(`${student.name}\u0000${problem.id}`) || 0;
      const viewMark = views ? `<small class="solution-view-mark">решение ×${views}</small>` : "";
      return `<td class="cell ${klass}" tabindex="0" role="button" data-student="${escapeHtml(student.name)}" data-student-id="${escapeHtml(student.id || "")}" data-problem="${problem.id}" data-id="${attemptId}">${label}<small>${ruPlural(cell.attempts, "попытка", "попытки", "попыток")}</small>${viewMark}</td>`;
    }).join("");
    return `<tr>
      <th class="name-col" tabindex="0" data-student="${escapeHtml(student.name)}" data-student-id="${escapeHtml(student.id || "")}" title="Нажми, чтобы найти этого ученика">${escapeHtml(student.name)}<small>${topicScore(student)}</small>${student.recovery_code ? `<small>код ${escapeHtml(student.recovery_code)}</small>` : ""}${student.id ? `<button type="button" class="ghost-link trend-link" data-trend="${escapeHtml(student.id)}" data-student="${escapeHtml(student.name)}">ход</button>` : ""}</th>
      ${cells}
    </tr>`;
  }).join("");
  grid.innerHTML = `
    <table class="board-table">
      <thead><tr><th>Ученик</th>${head}</tr></thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

async function openAttempt(student, problemId, attemptId, studentId) {
  openCell = { student, problemId, attemptId, studentId };
  attemptBox.classList.remove("hidden");
  attemptBox.innerHTML = `<p class="muted">Загружаю попытку…</p>`;
  try {
    const identity = studentId
      ? `student_id=${encodeURIComponent(studentId)}`
      : `student=${encodeURIComponent(student)}`;
    const [item, history] = await Promise.all([
      attemptId
        ? api(`/api/teacher/attempts/${attemptId}`)
        : api(`/api/teacher/latest?${identity}&problem_id=${encodeURIComponent(problemId)}`),
      api(`/api/teacher/attempts?${identity}&problem_id=${encodeURIComponent(problemId)}`),
    ]);
    const problem = problems.find((entry) => entry.id === item.problem_id);
    const isControl = item.problem_id === "control";
    let review = [];
    if (isControl) {
      try {
        const parsed = JSON.parse(item.code || "[]");
        review = Array.isArray(parsed) ? parsed : [];
      } catch (error) {
        review = [];
      }
    }
    const wrongCount = review.filter((entry) => !entry.ok).length;
    const onlyWrong = isControl && wrongCount > 0 && wrongCount < review.length
      ? `<button type="button" class="ghost-btn" data-only-wrong="1">Только ошибки · ${wrongCount}</button>`
      : "";
    const answersHtml = review.map((entry) => {
      const code = Object.prototype.hasOwnProperty.call(entry, "code")
        ? (String(entry.code || "").trim()
          ? `<pre class="snippet control-code" data-title="${escapeHtml(entry.title || "")}">${escapeHtml(entry.code)}</pre>`
          : `<p class="muted">В редакторе кода не было.</p>`)
        : "";
      const mark = entry.ok ? "верно" : (entry.needs_code ? "не засчитано, нет кода" : "неверно");
      const right = entry.expected
        ? ` · <span class="control-right">верный: ${escapeHtml(entry.expected)}</span>`
        : "";
      return `
      <li class="${entry.ok ? "ok" : "bad"}">
        <b>${escapeHtml(entry.topic || "")} · ${escapeHtml(entry.title || "")}</b>
        <p>ученик: ${escapeHtml(entry.answer || "пусто")}${right} · ${mark}</p>
        ${code}
      </li>`;
    }).join("");
    const currentId = String(item.id);
    const historyHtml = (history || []).map((entry) => {
      const klass = entry.status === "ok" ? "ok" : entry.status === "syntax" ? "warn" : "bad";
      const active = String(entry.id) === currentId ? " active" : "";
      const code = entry.code
        ? `<pre class="snippet history-code">${escapeHtml(entry.code)}</pre>`
        : "";
      return `<div class="history-item-wrap">
        <button type="button" class="history-item ${klass}${active}" data-id="${entry.id}" data-student="${escapeHtml(entry.student)}" data-student-id="${escapeHtml(entry.student_id || studentId || "")}" data-problem="${entry.problem_id}">${when(entry.ts)} · ${entry.status === "ok" ? "сдано" : `${entry.passed}/${entry.total}`}</button>
        ${code}
      </div>`;
    }).join("");
    const exp = item.explanation;
    const explanationHtml = exp && (exp.headline || exp.what || exp.how)
      ? `<article class="teacher-explanation">
          <h3>${escapeHtml(exp.headline || "Разбор, который видел ученик")}</h3>
          ${exp.what ? `<p>${escapeHtml(exp.what)}</p>` : ""}
          ${exp.why ? `<p>${escapeHtml(exp.why)}</p>` : ""}
          ${exp.how ? `<p><b>Что сделать.</b> ${escapeHtml(exp.how)}</p>` : ""}
        </article>`
      : `<p class="muted">Разбор этой попытки не сохранился — так бывает у старых записей до обновления журнала.</p>`;
    attemptBox.innerHTML = `
      <div class="banner ${item.status === "ok" ? "ok" : item.status === "syntax" ? "warn" : "bad"}">
        ${escapeHtml(item.student)} · ${escapeHtml(isControl ? "Контрольная" : (problem ? problem.title : item.problem_id))} · ${escapeHtml(item.message)}
      </div>
      <p class="muted">${when(item.ts)} · ${isControl ? "верно" : "тесты"} ${item.passed} / ${item.total}</p>
      ${isControl ? "" : explanationHtml}
      <h3>История попыток</h3>
      <div class="history-list">${historyHtml || "<p class='muted'>Других попыток нет.</p>"}</div>
      <div class="editor-actions spacing">
        <button type="button" class="ghost-btn" data-copy-code="1">Копировать код</button>
      </div>
      ${isControl ? `<div class="control-tools"><h3>Ответы</h3>${onlyWrong}</div>${answersHtml ? `<ul class="control-review">${answersHtml}</ul>` : `<p class="muted">Ответы не сохранились.</p>`}` : `<h3>Код</h3>
      <pre class="snippet" id="attempt-code">${escapeHtml(item.code || "")}</pre>`}
    `;
    attemptBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (error) {
    attemptBox.innerHTML = `<div class="banner bad">${escapeHtml(error.message)}</div>`;
  }
}

async function doLogin(event) {
  if (event) event.preventDefault();
  loginError.classList.add("hidden");
  try {
    const data = await api("/api/teacher/login", {
      method: "POST",
      body: JSON.stringify({ pin: pin.value }),
    });
    teacherCsrf = data.csrf || readCookie("teacher_csrf");
    pin.value = "";
    await showBoard();
  } catch (error) {
    loginError.textContent = error.message;
    loginError.classList.remove("hidden");
    pin.focus();
    pin.select();
  }
}

function stopAuto() {
  clearInterval(refreshTimer);
  refreshTimer = 0;
}

function startAuto() {
  stopAuto();
  refreshTimer = setInterval(() => {
    loadSummary().catch((error) => {
      if (importNote) {
        importNote.classList.remove("hidden");
        importNote.textContent = error.message || "Автообновление не удалось.";
      }
    });
  }, 12000);
}

loginForm.addEventListener("submit", doLogin);

const classForm = document.getElementById("class-form");
if (classForm) {
  classForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = document.getElementById("class-name").value.trim();
    try {
      await api("/api/teacher/classes", { method: "POST", body: JSON.stringify({ name }) });
      document.getElementById("class-name").value = "";
      await loadGroups();
    } catch (error) {
      if (importNote) {
        importNote.classList.remove("hidden");
        importNote.textContent = error.message;
      }
    }
  });
}

const controlForm = document.getElementById("control-form");
if (controlForm) {
  controlForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const classId = document.getElementById("control-class").value;
    const topic = document.getElementById("control-topic").value;
    const level = document.getElementById("control-level").value;
    const size = Number(document.getElementById("control-size").value || 6);
    if (!topic && !level) {
      if (importNote) {
        importNote.classList.remove("hidden");
        importNote.textContent = "Выбери тему или уровень.";
      }
      return;
    }
    try {
      await api("/api/teacher/controls", {
        method: "POST",
        body: JSON.stringify({ class_id: classId, topic, level, size }),
      });
      await loadGroups();
    } catch (error) {
      if (importNote) {
        importNote.classList.remove("hidden");
        importNote.textContent = error.message;
      }
    }
  });
}

const boardClass = document.getElementById("board-class");
if (boardClass) {
  boardClass.addEventListener("change", () => {
    classFilter = boardClass.value || "";
    renderStats();
    renderGrid();
    renderClassroom();
  });
}

if (practiceToggle) {
  practiceToggle.addEventListener("click", async () => {
    practiceToggle.disabled = true;
    try {
      const data = await api("/api/teacher/practice", {
        method: "POST",
        body: JSON.stringify({ open: practiceToggle.dataset.open !== "1" }),
      });
      renderPractice(data.practice !== false);
    } catch (error) {
      practiceText.textContent = error.message || "Не удалось переключить.";
    } finally {
      practiceToggle.disabled = false;
    }
  });
}

logout.addEventListener("click", async () => {
  stopAuto();
  if (boardAuto) boardAuto.checked = false;
  try {
    await api("/api/teacher/logout", { method: "POST" });
  } catch {
    /* still leave */
  }
  clearTeacherState();
  showLogin();
});

grid.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" && event.key !== " ") return;
  const name = event.target.closest("th.name-col[data-student]");
  if (name) {
    event.preventDefault();
    query = name.dataset.student || "";
    boardSearch.value = query;
    renderStats();
    renderGrid();
    return;
  }
  const cell = event.target.closest("td.cell[data-student]");
  if (!cell) return;
  event.preventDefault();
  openAttempt(cell.dataset.student, cell.dataset.problem, cell.dataset.id, cell.dataset.studentId);
});

async function openTrend(studentId, studentName) {
  if (!trendBox || !studentId) return;
  trendBox.classList.remove("hidden");
  trendBox.innerHTML = `<p class="muted">Считаю ход ${escapeHtml(studentName || "ученика")}…</p>`;
  let data;
  try {
    data = await api(`/api/teacher/trend?student_id=${encodeURIComponent(studentId)}`);
  } catch {
    trendBox.innerHTML = `<p class="muted">Ход ученика сейчас не открылся.</p>`;
    return;
  }
  if (!data || !data.ok) {
    trendBox.innerHTML = `<p class="muted">Для этого ученика ход пока не собрался.</p>`;
    return;
  }
  const days = (data.days || []).map((day) =>
    `<li>${escapeHtml(day.date)}: ${ruPlural(day.attempts, "попытка", "попытки", "попыток")}, сдано за день ${day.passed}, всего решено ${day.solved}</li>`
  ).join("");
  const topics = (data.topics || []).map((item) =>
    `<li>${escapeHtml(item.topic)} — ${ruPlural(item.fails, "неудача", "неудачи", "неудач")}</li>`
  ).join("");
  const tasks = (data.tasks || []).map((item) =>
    `<li>${escapeHtml(item.title)} <small>${escapeHtml(item.topic)}</small> — ${ruPlural(item.fails, "неудача", "неудачи", "неудач")}</li>`
  ).join("");
  trendBox.innerHTML = `
    <p class="eyebrow">Ход ученика</p>
    <h2>${escapeHtml(data.name || studentName || "")}</h2>
    <p class="muted">Попыток ${data.attempts}, решено задач ${data.solved}. Группы, контрольные и код в журнале на месте.</p>
    <div class="trend-columns">
      <div><h3>По дням</h3><ul>${days || "<li>Попыток ещё нет.</li>"}</ul></div>
      <div><h3>Темы с ошибками</h3><ul>${topics || "<li>Неудачных тем нет.</li>"}</ul></div>
      <div><h3>Задачи с ошибками</h3><ul>${tasks || "<li>Неудачных задач нет.</li>"}</ul></div>
    </div>`;
}

grid.addEventListener("click", (event) => {
  const trend = event.target.closest("[data-trend]");
  if (trend) {
    openTrend(trend.dataset.trend, trend.dataset.student);
    return;
  }
  const name = event.target.closest("th.name-col[data-student]");
  if (name) {
    query = name.dataset.student || "";
    boardSearch.value = query;
    renderStats();
    renderGrid();
    return;
  }
  const cell = event.target.closest("td.cell[data-student]");
  if (!cell) return;
  openAttempt(cell.dataset.student, cell.dataset.problem, cell.dataset.id, cell.dataset.studentId);
});

attemptBox.addEventListener("click", async (event) => {
  const onlyWrong = event.target.closest("[data-only-wrong]");
  if (onlyWrong) {
    if (!onlyWrong.dataset.label) onlyWrong.dataset.label = onlyWrong.textContent;
    const on = attemptBox.classList.toggle("only-wrong");
    onlyWrong.textContent = on ? "Показать все ответы" : onlyWrong.dataset.label;
    return;
  }
  if (event.target.closest("[data-copy-code]")) {
    const code = document.getElementById("attempt-code");
    const blocks = [...attemptBox.querySelectorAll(".control-code")];
    const text = code
      ? code.textContent
      : blocks.map((block) => `# ${block.dataset.title || "Задача"}\n${block.textContent}`).join("\n\n");
    try {
      await navigator.clipboard.writeText(text || "");
      event.target.textContent = "Скопировано";
    } catch {
      event.target.textContent = "Не вышло";
    }
    return;
  }
  const button = event.target.closest("button.history-item[data-id]");
  if (!button) return;
  openAttempt(button.dataset.student, button.dataset.problem, button.dataset.id, button.dataset.studentId);
});

boardSearch.addEventListener("input", () => {
  query = boardSearch.value || "";
  renderStats();
  renderGrid();
});

boardTopic.addEventListener("change", () => {
  topicFilter = boardTopic.value || "все";
  renderStats();
  renderGrid();
});

boardCols.addEventListener("change", () => {
  colMode = boardCols.value || "attempted";
  renderGrid();
});

boardPeriod.addEventListener("change", () => {
  period = boardPeriod.value || "all";
  renderStats();
  renderGrid();
});

if (boardAuto) {
  boardAuto.addEventListener("change", () => {
    if (boardAuto.checked) startAuto();
    else stopAuto();
  });
}

document.addEventListener("click", findStudentFrom);
document.addEventListener("click", findProblemFrom);

boardRefresh.addEventListener("click", async () => {
  boardRefresh.disabled = true;
  try {
    await loadGroups();
    await loadSummary();
    if (openCell) {
      await openAttempt(openCell.student, openCell.problemId, openCell.attemptId, openCell.studentId);
    }
  } catch (error) {
    grid.innerHTML = `<div class="banner bad">${escapeHtml(error.message)}</div>`;
  } finally {
    boardRefresh.disabled = false;
  }
});

const classroom = document.getElementById("classroom");
if (classroom) {
  classroom.addEventListener("click", (event) => {
    if (event.target.closest("[data-export-controls]")) {
      const since = Math.floor(periodStart());
      downloadExport(`/api/teacher/controls.txt?since=${since}`, "controls.txt").catch((error) => {
        if (importNote) {
          importNote.classList.remove("hidden");
          importNote.textContent = error.message || "Не удалось скачать работы.";
        }
      });
      return;
    }
    const control = event.target.closest("[data-control]");
    if (control) {
      openAttempt(control.dataset.student, "control", control.dataset.control);
      return;
    }
    const button = event.target.closest("[data-find]");
    if (!button) return;
    query = button.dataset.find || "";
    boardSearch.value = query;
    renderStats();
    renderGrid();
  });
}

const importInput = document.getElementById("board-import");
const importNote = document.getElementById("import-note");
if (importInput) {
  importInput.addEventListener("change", async () => {
    const file = importInput.files && importInput.files[0];
    importInput.value = "";
    if (!file) return;
    const text = await file.text();
    const format = /\.json$/i.test(file.name) ? "json" : "csv";
    try {
      const result = await api("/api/teacher/import", {
        method: "POST",
        body: JSON.stringify({ format, text }),
      });
      await loadSummary();
      if (importNote) {
        importNote.classList.remove("hidden");
        importNote.textContent = `Вернул журнал: добавлено ${result.inserted}, пропущено ${result.skipped}.`;
      }
    } catch (error) {
      if (importNote) {
        importNote.classList.remove("hidden");
        importNote.textContent = error.message || "Не удалось вернуть журнал.";
      }
    }
  });
}

async function downloadExport(path, filename) {
  const response = await fetch(path, { method: "POST", headers: csrfHeaders() });
  if (response.status === 401) {
    stopAuto();
    clearTeacherState();
    showLogin();
    throw new Error("Нужен вход учителя");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || "Не удалось скачать файл");
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function bindExport(id, path, filename) {
  const button = document.getElementById(id);
  if (!button) return;
  button.addEventListener("click", async () => {
    try {
      await downloadExport(path, filename);
    } catch (error) {
      if (importNote) {
        importNote.classList.remove("hidden");
        importNote.textContent = error.message || "Не удалось скачать файл.";
      }
    }
  });
}

bindExport("export-csv", "/api/teacher/export.csv", "attempts.csv");
bindExport("export-json", "/api/teacher/export.json", "attempts.json");
bindExport("backup-json", "/api/teacher/backup.json", "backup.json");

boot();
