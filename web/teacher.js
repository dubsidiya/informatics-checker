const loginPanel = document.getElementById("login-panel");
const board = document.getElementById("board");
const stats = document.getElementById("stats");
const grid = document.getElementById("grid");
const attemptBox = document.getElementById("attempt");
const drawer = document.getElementById("teacher-drawer");
const logout = document.getElementById("logout");
const retryLogout = document.getElementById("retry-logout");
const teacherChannel = typeof BroadcastChannel === "function" ? new BroadcastChannel("checker-teacher") : null;
const logoutKey = "teacher-logout-pending";
let sessionGeneration = 0;
let signingOut = false;
const loginForm = document.getElementById("login-form");
const loginSubmit = document.getElementById("login-submit");
const journalStatus = document.getElementById("journal-status");
const journalMessage = document.getElementById("journal-message");
const journalRetry = document.getElementById("journal-retry");
const loginError = document.getElementById("login-error");
const pin = document.getElementById("pin");
const boardSearch = document.getElementById("board-search");
const boardTopic = document.getElementById("board-topic");
const boardCols = document.getElementById("board-cols");
const boardPeriod = document.getElementById("board-period");
const boardSort = document.getElementById("board-sort");
const boardAuto = document.getElementById("board-auto");
const boardRefresh = document.getElementById("board-refresh");
const boardUpdated = document.getElementById("board-updated");
const practiceText = document.getElementById("practice-lock-text");
const practiceToggle = document.getElementById("practice-lock-toggle");
const importInput = document.getElementById("board-import");
const boardNote = document.getElementById("board-note");
const importNote = document.getElementById("import-note");
const importOpen = document.getElementById("import-open");
const importLogins = document.getElementById("import-logins");
const importFields = document.getElementById("import-fields");
const restoreNote = document.getElementById("restore-note");

const EMPTY_SUMMARY = {
  students: [],
  total_attempts: 0,
  total_students: 0,
  stuck: [],
  topics: [],
  hard_tasks: [],
  inactive: [],
  exams: { live: [], recent: [] },
  solution_views: [],
  controls: { latest: [], live: [] },
  recent: [],
  discussions: [],
};

let teacherCsrf = "";
let problems = [];
let summary = { ...EMPTY_SUMMARY };
let solutionViews = [];
let discussionIds = new Set();
let topicFilter = "все";
let colMode = "attempted";
let period = "all";
let sortMode = "recent";
let query = "";
let view = "now";
let openCell = null;
let reviewRun = null;
let openStudent = "";
let openStudentId = "";
let refreshTimer = 0;
let countdownTimer = 0;
let lastLoadedAt = 0;
let summaryGeneration = 0;
let practiceGeneration = 0;
let loadedSince = 0;
let loadingSummary = false;
let accountsCache = [];
let accountsGeneration = 0;
let savingAccount = false;

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function when(ts) {
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleString("ru-RU", { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" });
}

function ruPlural(n, one, few, many) {
  const value = Math.abs(Number(n) || 0);
  const n100 = value % 100;
  const n10 = value % 10;
  const word = n10 === 1 && n100 !== 11 ? one : n10 >= 2 && n10 <= 4 && (n100 < 10 || n100 >= 20) ? few : many;
  return `${value} ${word}`;
}

function triesLabel(count) {
  const n = Number(count) || 0;
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return `${n} попытка`;
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return `${n} попытки`;
  return `${n} попыток`;
}

function ago(ts) {
  if (!ts) return "нет сдач";
  const sec = Math.max(0, Math.round(Date.now() / 1000 - ts));
  if (sec < 45) return "только что";
  if (sec < 3600) return `${Math.max(1, Math.round(sec / 60))} мин назад`;
  if (sec < 86400) return `${Math.round(sec / 3600)} ч назад`;
  return when(ts);
}

function boardTime() {
  const offset = lastLoadedAt && Number.isFinite(summary.now) ? summary.now - lastLoadedAt : 0;
  return Date.now() + offset;
}

function clockLeft(deadline, now = boardTime()) {
  const sec = Math.max(0, Math.ceil((deadline * 1000 - now) / 1000));
  return [Math.floor(sec / 3600), Math.floor(sec / 60) % 60, sec % 60]
    .map(part => String(part).padStart(2, "0")).join(":");
}

function controlClock(deadline) {
  if (!Number.isFinite(deadline)) return "—";
  return `<span data-control-deadline="${deadline}">${clockLeft(deadline)}</span>`;
}

// Keep both views in sync without reloading the journal or disturbing focus.
function syncCountdowns() {
  clearInterval(countdownTimer);
  countdownTimer = 0;
  if (document.hidden) return;
  const clocks = document.querySelectorAll("[data-control-deadline]");
  if (!clocks.length) return;
  function tick() {
    const now = boardTime();
    for (const clock of clocks) {
      const time = clockLeft(Number(clock.dataset.controlDeadline), now);
      if (clock.textContent !== time) clock.textContent = time;
    }
  }
  tick();
  countdownTimer = setInterval(tick, 1000);
}

function periodStart(value = period) {
  if (value === "all") return 0;
  if (value === "lesson") return Date.now() / 1000 - 45 * 60;
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  return start.getTime() / 1000;
}

function inPeriod(ts) {
  if (period === "all") return true;
  if (!ts) return false;
  return ts >= loadedSince;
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

function note(text) {
  if (!boardNote) return;
  boardNote.classList.remove("hidden");
  boardNote.textContent = text || "";
}

function archiveNote(text, failed = false, button = importOpen) {
  if (!importNote) return;
  const row = button.closest?.(".archive-row");
  if (row && row !== importNote.parentElement) row.append(importNote);
  importNote.classList.remove("hidden", "bad");
  if (failed) importNote.classList.add("bad");
  importNote.textContent = text || "";
  if (view === "archive") importNote.scrollIntoView?.({block: "nearest"});
}

function clearNote() {
  for (const element of [boardNote, importNote]) {
    if (!element) continue;
    element.classList.add("hidden");
    element.textContent = "";
  }
}

function savePrefs() {
  try {
    sessionStorage.setItem("teacher-view", view);
    sessionStorage.setItem("teacher-period", period);
    sessionStorage.setItem("teacher-sort", sortMode);
    sessionStorage.setItem("teacher-cols", colMode);
    sessionStorage.setItem("teacher-topic", topicFilter);
    localStorage.setItem("teacher-auto", boardAuto && boardAuto.checked ? "1" : "0");
  } catch {
    /* private mode */
  }
}

function loadPrefs() {
  try {
    view = sessionStorage.getItem("teacher-view") || "now";
    period = sessionStorage.getItem("teacher-period") || "all";
    sortMode = sessionStorage.getItem("teacher-sort") || "recent";
    colMode = sessionStorage.getItem("teacher-cols") || "attempted";
    topicFilter = sessionStorage.getItem("teacher-topic") || "все";
    const auto = localStorage.getItem("teacher-auto");
    if (boardAuto) boardAuto.checked = auto !== "0";
  } catch {
    view = "now";
  }
  if (!["now", "journal", "discuss", "controls", "analytics", "accounts", "archive"].includes(view)) view = "now";
  if (boardPeriod) boardPeriod.value = period;
  if (boardSort) boardSort.value = sortMode;
  if (boardCols) boardCols.value = colMode;
}

function closeDrawer() {
  reviewRun?.abort();
  openCell = null;
  openStudent = "";
  openStudentId = "";
  if (drawer) {
    drawer.classList.add("hidden");
    drawer.hidden = true;
  }
  if (attemptBox) attemptBox.innerHTML = "";
  document.body.classList.remove("teacher-drawer-open");
}

function openDrawer() {
  reviewRun?.abort();
  if (!drawer) return;
  drawer.classList.remove("hidden");
  drawer.hidden = false;
  document.body.classList.add("teacher-drawer-open");
  if (attemptBox) {
    attemptBox.scrollTop = 0;
    attemptBox.focus({ preventScroll: true });
  }
}

function clearTeacherState() {
  clearInterval(countdownTimer);
  countdownTimer = 0;
  sessionGeneration += 1;
  summaryGeneration += 1;
  practiceGeneration += 1;
  practiceToggle.disabled = false;
  lastLoadedAt = 0;
  loadingSummary = false;
  board.removeAttribute("aria-busy");
  boardPeriod.value = period;
  loadedSince = 0;
  solutionViews = [];
  discussionIds.clear();
  document.getElementById("discuss-count").hidden = true;
  teacherCsrf = "";
  loginSubmit.disabled = false;
  pin.value = "";
  loginError.textContent = "";
  loginError.classList.add("hidden");
  accountsCache = [];
  accountsGeneration += 1;
  savingAccount = false;
  accountCreate.reset();
  accountCreate.querySelector('button[type="submit"]').disabled = false;
  restoreNote.hidden = true;
  restoreNote.textContent = "";
  if (importLogins.open) importLogins.close("cancel");
  importOpen.disabled = false;
  summary = { ...EMPTY_SUMMARY, exams: { live: [], recent: [] }, controls: { latest: [], live: [] } };
  query = "";
  if (boardSearch) boardSearch.value = "";
  closeDrawer();
  if (grid) grid.innerHTML = "";
  if (stats) stats.innerHTML = "";
  for (const id of ["now", "analytics", "discuss-list", "discuss-count", "controls-board", "account-list", "account-note"]) {
    const box = document.getElementById(id);
    if (box) box.innerHTML = "";
  }
  if (boardUpdated) boardUpdated.textContent = "";
  clearNote();
}

async function api(url, options) {
  const session = sessionGeneration;
  const opts = options || {};
  if (opts.method && opts.method !== "GET") {
    opts.headers = csrfHeaders(opts.headers);
  } else if (!opts.signal) {
    opts.signal = window.AbortSignal?.timeout?.(20000);
  }
  const response = await fetch(url, opts);
  const data = await response.json().catch(() => null);
  if (session !== sessionGeneration) throw new Error("Сеанс завершён");
  if (response.status === 401) {
    endTeacherSession();
  }
  if (!response.ok) {
    const error = new Error(data?.detail || "Ошибка запроса");
    error.status = response.status;
    if (response.status === 409 && Array.isArray(data?.conflicts)) error.conflicts = data.conflicts;
    throw error;
  }
  if (!data || typeof data !== "object") throw new Error("Сервер не вернул данные журнала.");
  return data;
}

async function boot() {
  loadPrefs();
  if (sharedLogoutPending(logoutKey)) {
    showPendingLogout();
    return;
  }
  teacherCsrf = readCookie("teacher_csrf");
  const session = sessionGeneration;
  try {
    const me = await api("/api/teacher/me");
    if (session !== sessionGeneration) return;
    if (me.ok) {
      await showBoard(me);
      return;
    }
  } catch {
    if (session !== sessionGeneration) return;
    if (teacherCsrf) showJournalStatus(true);
    else showLogin();
    return;
  }
  showLogin();
}

function renderPractice(open) {
  if (!practiceText || !practiceToggle) return;
  const message = open
    ? "Задачи, песочница и разборы открыты."
    : "Сейчас у учеников открыта только контрольная. Задачи, песочница и готовые решения выключены.";
  if (message === practiceText.textContent) return;
  practiceText.textContent = message;
  practiceToggle.textContent = open ? "Оставить только контрольную" : "Включить задачи обратно";
  practiceToggle.dataset.open = open ? "1" : "0";
}

function fillTopicFilter() {
  const topics = ["все", ...[...new Set(problems.map((item) => item.topic))]];
  boardTopic.innerHTML = topics.map((topic) => `<option value="${escapeHtml(topic)}">${escapeHtml(topic)}</option>`).join("");
  if (![...boardTopic.options].some((item) => item.value === topicFilter)) topicFilter = "все";
  boardTopic.value = topicFilter;
}

function showLogin() {
  stopAuto();
  journalStatus.hidden = true;
  loginPanel.classList.remove("hidden");
  board.classList.add("hidden");
  logout.classList.add("hidden");
}

function endTeacherSession(broadcast = true) {
  if (broadcast) {
    document.cookie = `${logoutKey}=; Path=/teacher; SameSite=Lax; Max-Age=0`;
    localCache.removeItem(logoutKey);
  }
  clearTeacherState();
  showLogin();
  loginForm.hidden = false;
  retryLogout.hidden = true;
  if (broadcast) teacherChannel?.postMessage("ended");
}

function showPendingLogout() {
  clearTeacherState();
  showLogin();
  loginForm.hidden = true;
  retryLogout.hidden = false;
  retryLogout.disabled = signingOut;
  loginError.textContent = signingOut ? "Завершаю сеанс…"
    : "Выход не подтверждён. Не оставляйте компьютер без присмотра. Проверьте соединение и повторите выход.";
  loginError.classList.remove("hidden");
}

async function signOut() {
  if (signingOut) return;
  signingOut = true;
  // Only the initiating tab writes this marker. A delayed message from
  // another tab cannot put it back after the server has confirmed logout.
  if (!localCache.setItem(logoutKey, "1")) {
    document.cookie = `${logoutKey}=1; Path=/teacher; SameSite=Lax`;
  }
  showPendingLogout();
  teacherChannel?.postMessage("pending");
  const session = sessionGeneration;
  try {
    const response = await fetch("/api/teacher/logout", {
      method: "POST", headers: csrfHeaders(), signal: window.AbortSignal?.timeout?.(10000),
    });
    const data = await response.json();
    if (!response.ok || data.ok !== true) throw new Error("Logout not confirmed");
    endTeacherSession();
  } catch {
    if (session === sessionGeneration) {
      signingOut = false;
      showPendingLogout();
      retryLogout.focus();
    }
  } finally {
    signingOut = false;
    retryLogout.disabled = false;
  }
}

function syncTeacherSession() {
  if (signingOut) return;
  if (sharedLogoutPending(logoutKey)) {
    if (retryLogout.hidden) showPendingLogout();
    return;
  }
  const csrf = readCookie("teacher_csrf");
  if ((!retryLogout.hidden && !csrf) || (teacherCsrf && csrf !== teacherCsrf)) {
    endTeacherSession(false);
  }
}

watchSessionChanges(teacherChannel, syncTeacherSession);
watchRemoteSession("/api/teacher/me",
  () => !signingOut && !board.classList.contains("hidden") && teacherCsrf,
  () => endTeacherSession(false));
if (teacherChannel) teacherChannel.onmessage = ({ data }) => {
  if (data === "pending" && !signingOut) showPendingLogout();
  if (data === "ended" && !sharedLogoutPending(logoutKey)) endTeacherSession(false);
};
else window.addEventListener("storage", event => {
  if (event.key === logoutKey) syncTeacherSession();
});
window.addEventListener("pageshow", event => {
  if (event.persisted) {
    clearTeacherState();
    showLogin();
    location.reload();
  }
});

function showJournalStatus(failed = false) {
  loginPanel.classList.add("hidden");
  board.classList.add("hidden");
  logout.classList.remove("hidden");
  journalStatus.hidden = false;
  journalRetry.hidden = !failed;
  journalMessage.textContent = failed
    ? "Не удалось загрузить журнал. Проверьте соединение и повторите загрузку или выйдите из кабинета."
    : "Загружаю журнал…";
  if (failed) journalRetry.focus();
}

async function showBoard(knownSession) {
  const session = sessionGeneration;
  showJournalStatus();
  try {
    const me = knownSession || await api("/api/teacher/me");
    if (session !== sessionGeneration) return;
    if (me.ok === false) {
      endTeacherSession();
      return;
    }
    if (me.ok !== true) throw new Error("Не удалось проверить вход.");
    const catalog = await api("/api/problems");
    if (session !== sessionGeneration) return;
    if (!Array.isArray(catalog)) throw new Error("Не удалось загрузить задачи.");
    problems = catalog;
    fillTopicFilter();
    renderPractice(me.practice !== false);
    await loadSummary();
    if (session !== sessionGeneration) return;
    journalStatus.hidden = true;
    board.classList.remove("hidden");
    setView(view, false);
    if (boardAuto && boardAuto.checked) startAuto();
    boardSearch.focus();
  } catch {
    if (session === sessionGeneration) showJournalStatus(true);
  }
}

async function loadSummary() {
  const generation = ++summaryGeneration;
  const practiceAtStart = practiceGeneration;
  const requestedPeriod = boardPeriod.value || "all";
  const since = periodStart(requestedPeriod);
  loadingSummary = true;
  board.setAttribute("aria-busy", "true");
  try {
    const data = await api(since ? `/api/teacher/summary?since=${since}` : "/api/teacher/summary");
    if (generation !== summaryGeneration) return;
    if (!Array.isArray(data.students)) throw new Error("Сервер не вернул список учеников.");
    // A summary requested before or during a switch can carry the old mode.
    if (practiceAtStart === practiceGeneration && !practiceToggle.disabled && typeof data.practice === "boolean") {
      renderPractice(data.practice);
    }
    if (period !== requestedPeriod) {
      closeDrawer();
      period = requestedPeriod;
      savePrefs();
    }
    loadedSince = since;
    summary = data;
    discussionIds = new Set((summary.discussions || []).map(item => item.id));
    const hadArchive = problems.some(item => item.archived);
    problems = problems.filter(item => !item.archived);
    for (const item of summary.archived_problems || []) {
      problems.push({ ...item, title: item.title + " · архив", topic: "Архив" });
    }
    if (hadArchive !== Boolean(summary.archived_problems?.length)) fillTopicFilter();
    solutionViews = summary.solution_views || [];
    lastLoadedAt = Date.now();
    renderAll();
    if (boardUpdated) boardUpdated.textContent = `Обновлено ${when(lastLoadedAt / 1000)}`;
  } catch (error) {
    if (generation !== summaryGeneration) return;
    boardPeriod.value = period;
    throw error;
  } finally {
    if (generation === summaryGeneration) {
      loadingSummary = false;
      board.removeAttribute("aria-busy");
    }
  }
}

function problemById(id) {
  return problems.find((item) => item.id === id);
}

function problemTitle(id, fallback = id) {
  if (id === "control") return "Контрольная";
  return problemById(id)?.title || fallback;
}

function topicProblems() {
  return topicFilter === "все" ? problems : problems.filter((item) => item.topic === topicFilter);
}

function cellInSlice(cell) {
  return cell && inPeriod(cell.ts);
}

function studentInPeriod(student) {
  if (period === "all") return true;
  if (inPeriod(student.last_ts)) return true;
  return Object.values(student.problems || {}).some((cell) => inPeriod(cell.ts));
}

function queryText() {
  return query.trim().toLowerCase();
}

function nameHits(students) {
  const q = queryText();
  if (!q) return [];
  return students.filter((item) => item.name.toLowerCase().includes(q));
}

function problemHits() {
  const q = queryText();
  if (!q) return [];
  return problems.filter((problem) => problem.title.toLowerCase().includes(q) || problem.id.toLowerCase().includes(q));
}

function queryStudentNames() {
  const names = nameHits(summary.students.filter(studentInPeriod));
  return names.length ? new Set(names.map((item) => item.name)) : null;
}

function queryProblemIds() {
  const hits = problemHits();
  return hits.length ? new Set(hits.map((item) => item.id)) : null;
}

function matchesQuery(student, problemId) {
  const names = queryStudentNames();
  if (names && !names.has(student)) return false;
  const ids = queryProblemIds();
  if (ids && problemId && problemId !== "control" && !ids.has(problemId)) return false;
  if (!names && !ids && queryText() && student && !student.toLowerCase().includes(queryText())) return false;
  return true;
}

function roster() {
  const students = summary.students.filter(studentInPeriod);
  const names = nameHits(students);
  if (names.length) return sortStudents(names);
  return sortStudents(students);
}

function helpCount(student) {
  return topicProblems().filter((problem) => {
    const cell = student.problems?.[problem.id];
    return cellInSlice(cell) && cell.best_status !== "ok";
  }).length;
}

function sliceSolved(student) {
  return topicProblems().filter((problem) => {
    const cell = student.problems?.[problem.id];
    return cellInSlice(cell) && cell.best_status === "ok";
  }).length;
}

function sortStudents(students) {
  const copy = [...students];
  copy.sort((a, b) => {
    if (sortMode === "name") return a.name.localeCompare(b.name, "ru");
    if (sortMode === "help") return helpCount(b) - helpCount(a) || (b.last_ts || 0) - (a.last_ts || 0);
    if (sortMode === "solved") return sliceSolved(b) - sliceSolved(a) || b.attempts - a.attempts || a.name.localeCompare(b.name, "ru");
    return (b.last_ts || 0) - (a.last_ts || 0) || a.name.localeCompare(b.name, "ru");
  });
  return copy;
}

function visibleProblems() {
  const students = roster();
  const attempted = new Set();
  for (const student of students) {
    for (const [id, cell] of Object.entries(student.problems || {})) {
      if (cellInSlice(cell) || period === "all") attempted.add(id);
    }
  }
  const names = nameHits(students);
  const hits = problemHits();
  return topicProblems().filter((problem) => {
    if (colMode === "attempted" && !attempted.has(problem.id) && problem.id !== "control") return false;
    if (colMode === "help" && !students.some((student) => {
      const cell = student.problems?.[problem.id];
      return cellInSlice(cell) && cell.best_status !== "ok";
    })) return false;
    if (!queryText()) return true;
    if (hits.some((item) => item.id === problem.id)) return true;
    if (names.length) return true;
    return false;
  });
}

function sliceStats() {
  const students = roster();
  const attempted = new Set();
  let solved = 0;
  let attempts = 0;
  let help = 0;
  for (const student of students) {
    help += helpCount(student) ? 1 : 0;
    for (const problem of topicProblems()) {
      const cell = student.problems?.[problem.id];
      if (!cellInSlice(cell) && period !== "all") continue;
      if (!cell) continue;
      if (period !== "all" && !inPeriod(cell.ts)) continue;
      attempted.add(problem.id);
      attempts += cell.attempts || 0;
      if (cell.best_status === "ok") solved += 1;
    }
  }
  return { students: students.length, solved, attempted: attempted.size, attempts, help };
}

function renderStats() {
  const slice = sliceStats();
  const liveControls = ((summary.controls && summary.controls.live) || []).length;
  const liveExams = ((summary.exams && summary.exams.live) || []).length;
  stats.innerHTML = `
    <article class="stat"><b>${slice.students}</b><span>учеников в срезе</span></article>
    <article class="stat"><b>${slice.solved}</b><span>сдач задач</span></article>
    <article class="stat"><b>${slice.help}</b><span>нужна помощь</span></article>
    <article class="stat"><b>${liveControls + liveExams}</b><span>пишут сейчас</span></article>
  `;
}

function topicScore(student) {
  const solved = sliceSolved(student);
  const help = helpCount(student);
  const helpBit = help ? ` · помощь ${help}` : "";
  return `${solved} сдано${helpBit} · ${ago(student.last_ts)}`;
}

function setView(next, persist) {
  view = next;
  document.getElementById("board-filters").hidden = view === "archive";
  stats.hidden = view === "archive" || view === "discuss";
  boardCols.hidden = boardSort.hidden = view === "discuss";
  for (const tab of document.querySelectorAll(".teacher-tab")) {
    const on = tab.dataset.view === view;
    tab.setAttribute("aria-selected", on ? "true" : "false");
    tab.classList.toggle("active", on);
  }
  for (const panel of document.querySelectorAll(".teacher-view")) {
    panel.classList.toggle("hidden", panel.id !== `view-${view}`);
  }
  const journalOnly = view !== "journal";
  if (boardCols) boardCols.disabled = journalOnly;
  if (boardSort) boardSort.disabled = journalOnly;
  if (view === "accounts") loadAccounts();
  if (persist !== false) savePrefs();
}

const accountList = document.getElementById("account-list");
const accountNote = document.getElementById("account-note");
const accountCreate = document.getElementById("account-create");

async function loadAccounts() {
  if (!accountList || savingAccount) return;
  const generation = ++accountsGeneration;
  try {
    const data = await api("/api/teacher/accounts");
    if (generation !== accountsGeneration) return;
    if (!Array.isArray(data.accounts) || data.accounts.some(item => !item.student_id)) {
      throw new Error("Список аккаунтов устарел. Обновите страницу.");
    }
    accountsCache = data.accounts;
    renderAccounts(accountsCache);
  } catch (error) {
    if (generation !== accountsGeneration) return;
    accountsCache = [];
    accountList.innerHTML = `<p class="banner bad">${escapeHtml(error.message || "Не удалось загрузить аккаунты.")}</p>`;
  }
}

function renderAccounts(accounts) {
  const needle = (query || "").trim().toLocaleLowerCase("ru");
  const rows = accounts.filter(item => !needle || (item.label || item.name).toLocaleLowerCase("ru").includes(needle));
  if (!rows.length) {
    accountList.innerHTML = accounts.length
      ? '<p class="muted">По этому запросу учеников нет. Измените поиск.</p>'
      : '<p class="muted">Здесь появятся созданные аккаунты. Ученики также могут зарегистрироваться сами.</p>';
    return;
  }
  const help = rows.some(item => item.duplicate)
    ? '<p class="muted">Есть ученики с одинаковым именем. Сверьте номер в журнале и последнюю сдачу. Для смены пароля укажите отдельное имя для входа. Все работы сохранятся.</p>'
    : "";
  accountList.innerHTML = `${help}<table class="board-table"><thead><tr><th>Ученик</th><th>Пароль</th><th>Сдачи</th><th>Данные для входа</th></tr></thead><tbody>${
    rows.map(item => {
      const label = escapeHtml(item.label || item.name);
      return `<tr>
        <td>${label}</td>
        <td><span class="account-caption">Пароль </span>${item.has_password ? "задан" : "не задан"}</td>
        <td>${ruPlural(item.attempts || 0, "сдача", "сдачи", "сдач")}${item.last_ts ? `<small>${when(item.last_ts)}</small>` : ""}</td>
        <td>
          <form class="account-reset" data-account-reset="${escapeHtml(item.name)}" data-student-id="${escapeHtml(item.student_id)}">
            ${item.duplicate ? `<input name="new_name" type="text" required maxlength="80" placeholder="Новое имя для входа" autocomplete="off" aria-label="Новое имя для ${label}">` : ""}
            <input name="password" type="password" required minlength="4" maxlength="72" placeholder="Новый пароль" autocomplete="new-password" aria-label="Новый пароль для ${label}">
            <button type="submit" class="ghost-link">${item.has_password ? "Сменить пароль" : "Задать пароль"}</button>
          </form>
        </td>
      </tr>`;
    }).join("")
  }</tbody></table>`;
}

async function saveAccount(form, details) {
  if (savingAccount) return;
  const session = sessionGeneration;
  ++accountsGeneration;
  savingAccount = true;
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  accountNote.textContent = "Сохраняю…";
  try {
    const data = await api("/api/teacher/accounts", {
      method: "POST",
      body: JSON.stringify(details),
    });
    if (session !== sessionGeneration) return;
    if (!data.ok || !Array.isArray(data.accounts)) throw new Error("Проверьте результат, обновив список.");
    form.reset();
    accountsCache = data.accounts;
    renderAccounts(accountsCache);
    accountNote.textContent = data.created
      ? `Аккаунт «${data.student}» создан.`
      : `Пароль для «${data.student}» обновлён. Предыдущие сеансы закрыты.`;
    if (details.new_name) {
      closeDrawer();
      try {
        await loadSummary();
      } catch {
        if (session === sessionGeneration) accountNote.textContent += " Обновите журнал, чтобы увидеть новое имя.";
      }
    }
  } catch (error) {
    if (session === sessionGeneration) accountNote.textContent = error.message || "Не удалось сохранить аккаунт.";
  } finally {
    if (session === sessionGeneration) {
      savingAccount = false;
      button.disabled = false;
      if (view === "accounts" && accountNote.getBoundingClientRect().bottom < 0) {
        accountNote.scrollIntoView({ block: "nearest" });
      }
    }
  }
}

function renderAll() {
  renderStats();
  renderNow();
  renderDiscussions();
  renderGrid();
  renderControls();
  syncCountdowns();
  renderAnalytics();
}

function listOrEmpty(items, empty, render) {
  return items.length ? `<ul>${items.map(render).join("")}</ul>` : `<p class="muted">${empty}</p>`;
}

function discussionMark(id) {
  return discussionIds.has(id) ? ' <span class="discussion-mark">Обсудить</span>' : "";
}

function renderDiscussions() {
  const count = document.getElementById("discuss-count");
  const box = document.getElementById("discuss-list");
  const q = queryText();
  const topics = topicFilter === "все" ? null : new Set(topicProblems().map(problem => problem.id));
  const rows = (summary.discussions || []).filter(item =>
    inPeriod(item.ts) && (!topics || topics.has(item.problem_id))
    && (!q || [item.student, problemTitle(item.problem_id), item.problem_id].some(value => value.toLowerCase().includes(q)))
  );
  count.hidden = !rows.length;
  count.textContent = rows.length || "";
  box.innerHTML = rows.length ? `<ul class="discussion-list">${rows.map(item =>
    `<li><button type="button" class="discussion-row" data-attempt="${item.id}" data-student="${escapeHtml(item.student)}"
        data-student-id="${escapeHtml(item.student_id)}" data-problem="${escapeHtml(item.problem_id)}">
      <strong>${escapeHtml(item.student)}</strong><span>${escapeHtml(problemTitle(item.problem_id))}</span>
      <span class="discussion-mark">${escapeHtml(item.label)}</span><time>${when(item.ts)}</time>
    </button></li>`
  ).join("")}</ul>` : '<p class="muted">По выбранным фильтрам нет отмеченных попыток.</p>';
}

function renderNow() {
  const box = document.getElementById("now");
  if (!box) return;
  const liveControls = ((summary.controls && summary.controls.live) || []).filter((item) => matchesQuery(item.student, "control"));
  const examQuery = queryText();
  const matchedIds = queryProblemIds();
  const examMatches = item => !examQuery || item.student.toLowerCase().includes(examQuery)
    || item.topic.toLowerCase().includes(examQuery) || item.problem_ids?.some(id => matchedIds?.has(id));
  const liveExams = (summary.exams?.live || []).filter(examMatches);
  const recentExams = (summary.exams?.recent || []).filter(item => inPeriod(item.updated) && examMatches(item)).slice(0, 5);
  const stuck = (summary.stuck || []).filter((item) => inPeriod(item.ts) && matchesQuery(item.student, item.problem_id)).slice(0, 12);
  const recent = (summary.recent || []).filter((item) => inPeriod(item.ts) && matchesQuery(item.student, item.problem_id)).slice(0, 16);
  const views = solutionViews.filter((item) => inPeriod(item.ts) && matchesQuery(item.student, item.problem_id)).slice(0, 10);
  const quietAfter = period === "lesson" ? 15 * 60 : 45 * 60;
  const quiet = roster()
    .filter((item) => item.last_ts && Date.now() / 1000 - item.last_ts > quietAfter && matchesQuery(item.name))
    .slice(0, 10);

  const liveControlHtml = listOrEmpty(
    liveControls,
    "Сейчас никто не пишет контрольную.",
    (item) => `<li><button type="button" class="ghost-link" data-student-card="${escapeHtml(item.student)}" data-student-id="${escapeHtml(item.student_id || "")}">${escapeHtml(item.student)}</button> · осталось ${controlClock(item.deadline)}</li>`,
  );
  const examRow = item => {
    const state = item.status === "left" ? "прерван" : item.solved === item.total && item.total > 0 ? "сдан" : "завершён";
    const note = item.status === "live"
      ? (item.skipped ? ` · пропущено ${Number(item.skipped)}` : "")
      : ` · ${state} · ${ago(item.updated)}`;
    return `<li><button type="button" class="ghost-link" data-student-card="${escapeHtml(item.student)}" data-student-id="${escapeHtml(item.student_id || "")}">${escapeHtml(item.student)}</button> · ${escapeHtml(item.topic)} · ${Number(item.solved)}/${Number(item.total)}${note}</li>`;
  };
  const stuckHtml = listOrEmpty(
    stuck,
    "Нет учеников с тремя и больше неудачами на одной задаче.",
    (item) => `<li><button type="button" class="ghost-link" data-open-cell="${escapeHtml(item.student)}" data-student-id="${escapeHtml(item.student_id || "")}" data-problem="${escapeHtml(item.problem_id)}">${escapeHtml(item.student)}</button> · ${escapeHtml(problemTitle(item.problem_id))} · ${triesLabel(item.attempts)}</li>`,
  );
  const recentHtml = recent.length
    ? `<ol class="activity-list">${recent.map((item) => {
      const klass = item.status === "ok" ? "ok" : item.status === "syntax" ? "warn" : "bad";
      const mark = item.status === "ok" ? "сдано" : `${item.passed}/${item.total}`;
      return `<li class="${klass}"><button type="button" class="ghost-link" data-attempt="${item.id}" data-student="${escapeHtml(item.student)}" data-student-id="${escapeHtml(item.student_id || "")}" data-problem="${escapeHtml(item.problem_id)}">${escapeHtml(item.student)}</button> · ${escapeHtml(problemTitle(item.problem_id))} · ${mark} · ${ago(item.ts)}${discussionMark(item.id)}</li>`;
    }).join("")}</ol>`
    : `<p class="muted">В этом срезе ещё нет сдач.</p>`;
  const viewsHtml = listOrEmpty(
    views,
    "Пока никто не открывал подробное решение.",
    (item) => `<li><button type="button" class="ghost-link" data-open-cell="${escapeHtml(item.student)}" data-student-id="${escapeHtml(item.student_id || "")}" data-problem="${escapeHtml(item.problem_id)}">${escapeHtml(item.student)}</button> · ${escapeHtml(problemTitle(item.problem_id))} · ${ago(item.ts)}</li>`,
  );
  const quietHtml = listOrEmpty(
    quiet,
    period === "all" ? "Все недавно были в журнале." : "В этом срезе никто не затих.",
    (item) => `<li><button type="button" class="ghost-link" data-student-card="${escapeHtml(item.name)}" data-student-id="${escapeHtml(item.id || "")}">${escapeHtml(item.name)}</button> · ${ago(item.last_ts)}</li>`,
  );

  box.innerHTML = `
    <article class="classroom-card help-card">
      <h3>Нужна помощь</h3>
      ${stuckHtml}
    </article>
    <article class="classroom-card">
      <h3>Пишут контрольную</h3>
      ${liveControlHtml}
    </article>
    <article class="classroom-card" id="now-exams">
      <h3>Пишут зачёт</h3>
      ${listOrEmpty(liveExams, "Сейчас никто не пишет зачёт.", examRow)}
      ${recentExams.length ? `<h4>Последние зачёты</h4><ul>${recentExams.map(examRow).join("")}</ul>` : ""}
    </article>
    <article class="classroom-card">
      <h3>Затихли</h3>
      ${quietHtml}
    </article>
    <article class="classroom-card activity-card">
      <h3>Последние сдачи</h3>
      ${recentHtml}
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

function renderControls() {
  const box = document.getElementById("controls-board");
  if (!box) return;
  const controls = summary.controls || { latest: [], live: [] };
  const controlRows = (controls.latest || []).filter((item) => inPeriod(item.ts) && matchesQuery(item.student, "control"));
  const controlLive = (controls.live || []).filter((item) => matchesQuery(item.student, "control"));
  const handed = controlRows.filter((item) => item.status === "ok").length;
  const shown = [...controlRows].sort((a, b) => a.percent - b.percent || a.passed - b.passed);
  const liveTable = controlLive.length
    ? `<table class="board-table control-board control-live">
        <thead><tr><th>Ученик</th><th>Начал</th><th>Осталось</th></tr></thead>
        <tbody>${controlLive.map((item) => `<tr>
          <td><button type="button" class="ghost-link" data-student-card="${escapeHtml(item.student)}" data-student-id="${escapeHtml(item.student_id || "")}">${escapeHtml(item.student)}</button></td>
          <td><span class="control-caption" aria-hidden="true">Начало</span>${when(item.started)}</td>
          <td><span class="control-caption" aria-hidden="true">Осталось</span>${controlClock(item.deadline)}</td>
        </tr>`).join("")}</tbody>
      </table>`
    : `<p class="muted">Сейчас никто не пишет контрольную.</p>`;
  const table = shown.length
    ? `<table class="board-table control-board control-submitted">
        <thead><tr><th>Ученик</th><th>Результат</th><th>Балл</th><th>Процент</th><th>Когда</th></tr></thead>
        <tbody>${shown.map((item) => {
          const passed = item.status === "ok";
          return `<tr>
            <td><button type="button" class="ghost-link" data-control="${item.id}" data-student="${escapeHtml(item.student)}" data-student-id="${escapeHtml(item.student_id || "")}">${escapeHtml(item.student)}</button></td>
            <td class="${passed ? "ok" : "bad"}">${passed ? "Сдал" : "Не сдал"}${discussionMark(item.id)}</td>
            <td>${item.passed} из ${item.total}</td>
            <td>${item.percent}%</td>
            <td>${when(item.ts)}${item.attempts > 1 ? ` · ${ruPlural(item.attempts, "сдача", "сдачи", "сдач")}` : ""}</td>
          </tr>`;
        }).join("")}</tbody>
      </table>`
    : `<p class="muted">Пока никто не сдавал контрольную в этом срезе.</p>`;
  const misses = controlDifficulty(controlRows);
  const missList = misses.length
    ? `<ul class="control-misses">${misses.slice(0, 16).map((item) => `<li><b>${item.ok} из ${item.total}</b> верно · ${escapeHtml(item.label)}</li>`).join("")}</ul>${misses.length > 16 ? `<p class="muted">Ещё ${misses.length - 16} задач, где были ошибки.</p>` : ""}`
    : (controlRows.length ? `<p class="muted">В этих работах нет задач с ошибкой.</p>` : "");
  box.innerHTML = `
    <article class="classroom-card controls-card">
      <div class="control-tools">
        <h3>Сейчас пишут</h3>
      </div>
      ${liveTable}
    </article>
    <article class="classroom-card controls-card">
      <div class="control-tools">
        <h3>Сданные работы</h3>
        <button type="button" class="ghost-link" data-export-controls="1">Скачать работы</button>
      </div>
      ${controlRows.length ? `<p class="muted">С зачётом — ${handed} из ${controlRows.length}. Нажмите на имя, чтобы посмотреть ответы и код.</p>` : ""}
      ${table}
      ${missList ? `<h3>Где ошиблись</h3>${missList}` : ""}
    </article>
  `;
}

function periodTopicStats() {
  const map = new Map();
  const selected = topicProblems();
  for (const problem of selected) {
    map.set(problem.topic, { topic: problem.topic, attempted: 0, solved: 0, attempts: 0 });
  }
  for (const student of roster()) {
    for (const problem of selected) {
      const cell = student.problems?.[problem.id];
      if (!cell) continue;
      if (period !== "all" && !inPeriod(cell.ts)) continue;
      const stat = map.get(problem.topic) || { topic: problem.topic, attempted: 0, solved: 0, attempts: 0 };
      stat.attempted += 1;
      stat.attempts += cell.attempts || 0;
      if (cell.best_status === "ok") stat.solved += 1;
      map.set(problem.topic, stat);
    }
  }
  return [...map.values()]
    .filter((item) => item.attempts)
    .map((item) => ({ ...item, success_rate: item.attempted ? Math.round(item.solved / item.attempted * 100) : 0 }))
    .sort((a, b) => b.attempts - a.attempts || a.topic.localeCompare(b.topic, "ru"));
}

function periodHardTasks() {
  const rows = [];
  const students = roster();
  for (const problem of topicProblems()) {
    let attempts = 0;
    let fails = 0;
    for (const student of students) {
      const cell = student.problems?.[problem.id];
      if (!cell) continue;
      if (period !== "all" && !inPeriod(cell.ts)) continue;
      attempts += cell.attempts || 0;
      fails += cell.failures;
    }
    if (!attempts) continue;
    rows.push({
      problem_id: problem.id,
      title: problem.title,
      attempts,
      fails,
      success_rate: Math.round(100 * (attempts - fails) / attempts),
    });
  }
  return rows.sort((a, b) => b.fails - a.fails || a.success_rate - b.success_rate || b.attempts - a.attempts).slice(0, 10);
}

function renderAnalytics() {
  const box = document.getElementById("analytics");
  if (!box) return;
  const topics = periodTopicStats();
  const hardTasks = periodHardTasks();
  const quiet = roster()
    .filter((item) => item.last_ts && Date.now() / 1000 - item.last_ts > 45 * 60)
    .slice(0, 10);
  box.innerHTML = `
    <article class="classroom-card">
      <h3>Темы класса</h3>
      ${topics.length ? `<ul>${topics.slice(0, 10).map((item) => `<li><b>${escapeHtml(item.topic)}</b> · ${item.solved}/${item.attempted} сдано · ${item.success_rate}% успеха</li>`).join("")}</ul>` : `<p class="muted">Пока нет данных по темам.</p>`}
    </article>
    <article class="classroom-card">
      <h3>Самые сложные задачи</h3>
      ${hardTasks.length ? `<ul>${hardTasks.map((item) => `<li><button type="button" class="ghost-link" data-find-problem="${escapeHtml(item.problem_id)}">${escapeHtml(item.title)}</button> · успешных попыток ${item.attempts - item.fails} из ${item.attempts} (${item.success_rate}%) · ${ruPlural(item.fails, "ошибка", "ошибки", "ошибок")}</li>`).join("")}</ul>` : `<p class="muted">Пока недостаточно попыток.</p>`}
    </article>
    <article class="classroom-card">
      <h3>Нет активности 45+ минут</h3>
      ${quiet.length ? `<ul>${quiet.map((item) => `<li><button type="button" class="ghost-link" data-student-card="${escapeHtml(item.name)}" data-student-id="${escapeHtml(item.id || "")}">${escapeHtml(item.name)}</button></li>`).join("")}</ul>` : `<p class="muted">Все ученики активны.</p>`}
    </article>
  `;
}

function renderGrid() {
  if (!grid) return;
  const wrap = grid;
  const top = wrap.scrollTop;
  const left = wrap.scrollLeft;
  const rowsData = roster();
  if (!summary.students.length && period === "all") {
    wrap.innerHTML = `<p class="muted">Пока никто не отправлял решения. Пусть ученики укажут имя и нажмут «Проверить».</p>`;
    return;
  }
  if (!rowsData.length) {
    wrap.innerHTML = `<p class="muted">В этом периоде никого нет. Переключи «Всё время», если журнал за сегодня пуст.</p>`;
    return;
  }
  const cols = visibleProblems();
  if (!cols.length) {
    wrap.innerHTML = `<p class="muted">Нет задач в этом фильтре. Переключи «Все задачи» или сбрось поиск.</p>`;
    return;
  }
  const head = cols.map((problem) => `<th title="${escapeHtml(problem.topic)} · ${escapeHtml(problem.title)}"><button type="button" class="col-head" data-find-problem="${escapeHtml(problem.id)}">${escapeHtml(problem.title)}</button><small>${escapeHtml(problem.topic)}</small></th>`).join("");
  const rows = rowsData.map((student) => {
    const cells = cols.map((problem) => {
      const cell = student.problems[problem.id];
      const visible = cell && (period === "all" || inPeriod(cell.ts));
      if (!visible || (colMode === "help" && cell.best_status === "ok")) {
        return `<td class="cell empty">—</td>`;
      }
      const klass = cell.best_status === "ok" ? "ok" : cell.best_status === "syntax" ? "warn" : "bad";
      const label = cell.best_status === "ok" ? "сдано" : `${cell.passed}/${cell.total}`;
      const attemptId = cell.best_attempt_id || cell.attempt_id;
      const views = cell.solution_views || 0;
      const viewMark = views ? `<small class="solution-view-mark">решение ×${views}</small>` : "";
      const identity = `data-student="${escapeHtml(student.name)}" data-student-id="${escapeHtml(student.id || "")}" data-problem="${escapeHtml(problem.id)}"`;
      const result = `${label}<small>${triesLabel(cell.attempts)}</small>${viewMark}`;
      if (cell.discussion_id) {
        // The flagged submission and the best result can belong to different attempts.
        return `<td class="cell ${klass} discussion-cell">
          <button type="button" class="cell-result" ${identity} data-attempt="${attemptId}">${result}</button>
          <button type="button" class="discussion-mark" ${identity} data-attempt="${cell.discussion_id}">Обсудить</button>
        </td>`;
      }
      return `<td class="cell ${klass}" tabindex="0" role="button" ${identity} data-id="${attemptId}">${result}</td>`;
    }).join("");
    return `<tr>
      <th class="name-col" tabindex="0" data-student-card="${escapeHtml(student.name)}" data-student-id="${escapeHtml(student.id || "")}" title="Открыть карточку ученика">${escapeHtml(student.name)}<small>${topicScore(student)}</small></th>
      ${cells}
    </tr>`;
  }).join("");
  wrap.innerHTML = `
    <table class="board-table">
      <thead><tr><th>Ученик</th>${head}</tr></thead>
      <tbody>${rows}</tbody>
    </table>
  `;
  wrap.scrollTop = top;
  wrap.scrollLeft = left;
}

function showStudent(name, studentId) {
  const student = summary.students.find((item) => studentId ? item.id === studentId : item.name === name);
  openStudent = student ? student.name : name;
  openStudentId = student ? (student.id || "") : (studentId || "");
  openCell = null;
  openDrawer();
  if (!student) {
    attemptBox.innerHTML = `<div class="teacher-drawer-head"><h2>${escapeHtml(name)}</h2><button type="button" class="ghost-link" data-close-drawer="1">Закрыть</button></div><p class="muted">Этого ученика нет в журнале.</p>`;
    return;
  }
  const rows = topicProblems()
    .map((problem) => ({ problem, cell: student.problems?.[problem.id] }))
    .filter((item) => item.cell && (period === "all" || inPeriod(item.cell.ts)))
    .sort((a, b) => (b.cell.ts || 0) - (a.cell.ts || 0));
  const list = rows.length
    ? `<ul class="student-task-list">${rows.map(({ problem, cell }) => {
      const klass = cell.best_status === "ok" ? "ok" : cell.best_status === "syntax" ? "warn" : "bad";
      const label = cell.best_status === "ok" ? "сдано" : `${cell.passed}/${cell.total}`;
      return `<li><button type="button" class="history-item ${klass}" data-id="${cell.best_attempt_id || cell.attempt_id}" data-student="${escapeHtml(student.name)}" data-student-id="${escapeHtml(student.id || "")}" data-problem="${escapeHtml(problem.id)}">${escapeHtml(problem.title)} · ${label} · ${triesLabel(cell.attempts)}</button>${cell.discussion_id ? ` <button type="button" class="discussion-mark" data-attempt="${cell.discussion_id}" data-student="${escapeHtml(student.name)}" data-student-id="${escapeHtml(student.id || "")}" data-problem="${escapeHtml(problem.id)}">Обсудить</button>` : ""}</li>`;
    }).join("")}</ul>`
    : `<p class="muted">В этом срезе у ученика нет сдач.</p>`;
  const control = (summary.controls?.latest || []).find((item) =>
    inPeriod(item.ts) && (item.student_id ? item.student_id === student.id : item.student === student.name)
  );
  const controlHtml = control
    ? `<p><button type="button" class="ghost-link" data-control="${control.id}" data-student="${escapeHtml(name)}" data-student-id="${escapeHtml(control.student_id || "")}">Контрольная · ${control.passed} из ${control.total}${discussionMark(control.id)}</button></p>`
    : "";
  attemptBox.innerHTML = `
    <div class="teacher-drawer-head">
      <div>
        <p class="eyebrow">Ученик</p>
        <h2>${escapeHtml(student.name)}</h2>
      </div>
      <button type="button" class="ghost-link" data-close-drawer="1">Закрыть</button>
    </div>
    <p class="muted">${student.solved} сдано за выбранный период · ${triesLabel(student.attempts)} · ${ago(student.last_ts)}</p>
    ${controlHtml}
    <h3>Задачи в срезе</h3>
    ${list}
  `;
}

// A game has one program for three answers. The first row can be correct
// even when the teacher needs the program to discuss the second or third.
function controlReviewGroups(review, notes = []) {
  const groups = [];
  const games = new Map();
  for (const [index, row] of review.entries()) {
    if (!row || typeof row !== "object") continue;
    const shared = row.part && row.id;
    let group = shared && games.get(row.id);
    if (!group) {
      const title = String(row.title || "");
      group = {
        title: shared ? title.replace(/ · Задание (19|20|21)$/, "") : title,
        topic: row.topic || "", rows: [], ok: true,
      };
      groups.push(group);
      if (shared) games.set(row.id, group);
    }
    group.rows.push(row);
    const note = notes.find(item => item.row === index);
    if (note) group.discussion = note;
    if (!row.ok) group.ok = false;
    if (typeof row.code === "string" && !group.code) group.code = row.code;
  }
  return groups;
}

// The imported sheets wrap prose at 60+ characters. Keep shorter lines,
// paragraphs, indentation and list markers as they appear in the task.
function reviewText(text) {
  return String(text).replace(/^(\S.{58,}[а-яё,]) *\n(?=[а-яё][а-яё ])/gm, "$1 ");
}

function practiceQuestionHtml(problem) {
  if (!problem?.statement) return '<p class="muted">Условие этой задачи не найдено в банке.</p>';
  const files = problem.files?.length ? `<div class="file-box">${problemFilesHtml(problem, { review: true })}</div>` : "";
  const input = problem.input_format && !/^Ввода нет[.:]/i.test(problem.input_format)
    ? `<p><strong>Ввод</strong> ${escapeHtml(problem.input_format)}</p>` : "";
  const output = problem.output_format
    ? `<p><strong>Вывод</strong> ${escapeHtml(problem.output_format)}</p>` : "";
  const examples = problem.examples?.length
    ? `<h3>Примеры</h3><div class="examples">${problemExamplesHtml(problem.examples)}</div>` : "";
  return `<details class="practice-question" open>
    <summary>Условие задачи</summary>
    <div class="review-statement"></div>${files}
    ${input}${output}${examples}
    <button class="ghost-btn" type="button" data-copy-task="${escapeHtml(problem.id)}">Скопировать ссылку на задачу</button>
  </details>`;
}

function controlQuestionHtml(question, archived, open) {
  if (!question?.statement) return "";
  const prompts = (question.parts || []).map(part =>
    `<div><strong>${escapeHtml(part.label)}</strong>\n${escapeHtml(part.prompt)}</div>`
  ).join("");
  const version = question.file_version ? "?v=" + encodeURIComponent(question.file_version) : "";
  const file = question.file
    ? `<a href="/api/control/file/${encodeURIComponent(question.file)}${version}" download="${escapeHtml(question.file)}">Скачать ${escapeHtml(question.file)}</a>`
    : "";
  return `<details class="control-question"${open ? " open" : ""}>
    <summary>${archived ? "Условие при сдаче" : "Условие из текущего банка"}</summary>
    <div>${escapeHtml(reviewText(question.statement))}</div>${prompts}${file}
  </details>`;
}

function discussionHtml(note) {
  if (!note) return "";
  return `<aside class="discussion-note">
    <strong>Обсудить с учеником${note.line ? ` · строка ${Number(note.line)}` : ""}</strong>
    <p>${escapeHtml(note.reason)}</p>
    <p><b>Спросите ученика</b> «${escapeHtml(note.question)}»</p>
    <small>Это повод уточнить ход решения. Отметка не доказывает использование ИИ и не влияет на балл.</small>
  </aside>`;
}

function discussedCode(code, note) {
  if (!note?.line) return escapeHtml(code);
  return code.split("\n").map((line, i) => i + 1 === note.line
    ? `<mark>${escapeHtml(line)}</mark>` : escapeHtml(line)).join("\n");
}

function controlReviewHtml(group, attemptId) {
  const title = escapeHtml(group.title);
  const { stdin, id, question, archived } = group.rows[0];
  const input = typeof stdin === "string" && stdin
    ? `<details class="control-input"><summary>Ввод для input()</summary><pre class="snippet"><code>${escapeHtml(stdin)}</code></pre></details>`
    : "";
  const code = group.code === undefined ? "" : group.code.trim()
    ? `<pre class="snippet control-code" data-title="${title}"><code>${discussedCode(group.code, group.discussion)}</code></pre>`
    : `<p class="muted">В редакторе кода не было.</p>`;
  const canRun = archived && question && (!question.file || question.file_version) && typeof stdin === "string";
  const check = !group.code?.trim() ? "" : canRun
    ? `<div class="control-check">
        <button type="button" class="ghost-link" data-check-output="${escapeHtml(id)}" data-paper="${escapeHtml(attemptId)}">Сверить вывод</button>
        <span role="status"></span>
        <pre class="snippet" hidden></pre>
      </div>`
    : `<p class="muted">Для запуска не хватает данных, сохранённых при сдаче.</p>`;
  const lines = group.rows.map(entry => {
    const mark = entry.ok ? "верно" : entry.code_issue === "syntax" ? "ошибка синтаксиса" : entry.needs_code ? "не засчитано, нет кода" : "неверно";
    const label = entry.archived ? "Верный ответ" : "Ответ в текущем банке";
    const right = entry.expected
      ? `<span class="control-right">${label} — ${escapeHtml(entry.expected)}</span>`
      : "";
    const part = entry.part ? `№ ${escapeHtml(entry.part)}` : "";
    const answer = String(entry.answer ?? "").trim() || "пусто";
    return `<p class="control-answer ${entry.ok ? "ok" : "bad"}">${part}<span>Ответ ученика — ${escapeHtml(answer)} · ${mark}</span>${right}</p>`;
  }).join("");
  return `<li class="${group.ok ? "ok" : "bad"}">
    <b>${escapeHtml(group.topic)} · ${title}</b>
    <div class="review-pair">
      ${controlQuestionHtml(question, archived, group.code?.trim())}
      <div>${discussionHtml(group.discussion)}${lines}${input}${code}${check}</div>
    </div>
  </li>`;
}

function comparisonMessage(result) {
  if (result.ok === false && result.detail) throw Error(result.detail);
  if (result.ok !== true || typeof result.stdout !== "string" || typeof result.stderr !== "string") {
    throw Error("Сервер не подтвердил запуск. Повторите сверку.");
  }
  if (result.status === "timeout") return "Время запуска истекло.";
  if (result.status === "error") return result.line ? `Ошибка в строке ${result.line}.` : "Ошибка при запуске.";
  const messages = new Map([
    ["match", "Вывод совпал с ответом ученика."],
    ["different", "Вывод отличается от ответа ученика."],
    ["manual", "В выводе есть текст. Сверьте числа вручную."],
    ["incomplete", "Проверьте заполнение полей ответа."],
    ["empty", "Программа ничего не вывела."],
  ]);
  if (result.status !== "ok" || !messages.has(result.comparison)) {
    throw Error("Сверка не завершена. Повторите запуск.");
  }
  return messages.get(result.comparison);
}

async function checkControlOutput(button) {
  const stop = button === reviewRun?.button;
  reviewRun?.abort();
  if (stop) return;
  const box = button.closest(".control-check");
  const status = box.querySelector("[role=status]");
  const output = box.querySelector("pre");
  const controller = new AbortController();
  // Stop immediately, even if a slow response settles after another run.
  const job = { button, abort: () => {
    controller.abort();
    reviewRun = null;
    status.textContent = "Запуск остановлен.";
    button.textContent = "Сверить вывод";
  } };
  reviewRun = job;
  const timer = setTimeout(() => controller.abort("timeout"), 20000);
  button.textContent = "Остановить";
  status.textContent = "Запуск…";
  status.className = "";
  output.hidden = true;
  output.textContent = "";
  try {
    const result = await api("/api/teacher/control-run", {
      method: "POST",
      signal: controller.signal,
      body: JSON.stringify({ attempt_id: Number(button.dataset.paper), task_id: button.dataset.checkOutput }),
    });
    if (reviewRun !== job) return;
    if (controller.signal.aborted) throw Error();
    status.textContent = comparisonMessage(result);
    if (result.comparison !== "match") status.className = "attention";
    output.textContent = [result.stdout, result.translation || result.detail || result.stderr].filter(Boolean).join("\n");
    output.hidden = !output.textContent.trim();
  } catch (error) {
    if (reviewRun !== job) return;
    status.className = "attention";
    if (controller.signal.aborted) {
      status.textContent = "Сервер не ответил вовремя.";
    } else {
      status.textContent = error instanceof TypeError ? "Проверьте соединение и повторите запуск." : error.message;
    }
  } finally {
    clearTimeout(timer);
    if (reviewRun === job) {
      button.textContent = "Сверить вывод";
      reviewRun = null;
    }
  }
}

async function openAttempt(student, problemId, attemptId, studentId) {
  const requested = { student, problemId, attemptId, studentId };
  openCell = requested;
  openStudent = "";
  openStudentId = "";
  attemptBox.classList.remove("only-wrong");
  openDrawer();
  attemptBox.innerHTML = `<div class="teacher-drawer-head"><h2>Попытка</h2><button type="button" class="ghost-link" data-close-drawer="1">Закрыть</button></div><p class="muted">Загружаю попытку…</p>`;
  try {
    const identity = studentId
      ? `student_id=${encodeURIComponent(studentId)}`
      : `student=${encodeURIComponent(student)}`;
    const [item, history] = await Promise.all([
      attemptId
        ? api(`/api/teacher/attempts/${attemptId}`)
        : api(`/api/teacher/latest?${identity}&problem_id=${encodeURIComponent(problemId)}`),
      api(`/api/teacher/attempts?${identity}&problem_id=${encodeURIComponent(problemId)}&brief=1`),
    ]);
    if (openCell !== requested) return;
    const displayName = summary.students.find((s) => item.student_id && s.id === item.student_id)?.name || item.student;
    const isControl = item.problem_id === "control";
    let review = [];
    if (isControl) {
      try {
        const parsed = JSON.parse(item.code || "[]");
        review = Array.isArray(parsed) ? parsed : [];
      } catch {
        review = [];
      }
    }
    const groups = controlReviewGroups(review, item.discussion);
    const marked = groups.filter(group => group.discussion);
    const prompt = isControl
      ? marked.map((group, i) => `<button type="button" class="discussion-mark" data-show-discussion="${i}">Обсудить · ${escapeHtml(group.title || group.topic || "Задание")}</button>`).join(" ")
      : discussionHtml(item.discussion?.[0]);
    const wrongCount = groups.filter(group => !group.ok).length;
    const onlyWrong = wrongCount && groups.some(group => group.rows.some(row => row.ok))
      ? `<button type="button" class="ghost-btn" data-only-wrong="1" aria-pressed="false">Только ошибки · ${wrongCount}</button>`
      : "";
    const answersHtml = groups.map(group => controlReviewHtml(group, item.id)).join("");
    const checkNote = groups.some(group => group.code?.trim() && typeof group.rows[0].stdin === "string")
      ? '<p class="muted">«Сверить вывод» запустит одну программу с данными при сдаче. Балл не изменится.</p>' : "";
    const currentId = String(item.id);
    const historyHtml = (history || []).filter((entry) => inPeriod(entry.ts)).map((entry) => {
      const klass = entry.status === "ok" ? "ok" : entry.status === "syntax" ? "warn" : "bad";
      const active = String(entry.id) === currentId ? " active" : "";
      return `<button type="button" class="history-item ${klass}${active}" data-id="${entry.id}" data-student="${escapeHtml(entry.student)}" data-student-id="${escapeHtml(entry.student_id || studentId || "")}" data-problem="${escapeHtml(entry.problem_id)}">${when(entry.ts)} · ${entry.status === "ok" ? "сдано" : `${entry.passed}/${entry.total}`}${discussionMark(entry.id)}${item.discussion?.[0]?.previous_id === entry.id ? " · до замены" : ""}</button>`;
    }).join("");
    const historyPanel = isControl && history?.length <= 1 ? "" : `<h3>История попыток</h3>
      <div class="history-list">${historyHtml || "<p class='muted'>Других попыток нет.</p>"}</div>`;
    const copyButton = '<button type="button" class="ghost-btn" data-copy-code="1">Копировать код</button>';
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
      <div class="teacher-drawer-head">
        <div>
          <p class="eyebrow">${escapeHtml(displayName)}</p>
          <h2>${escapeHtml(problemTitle(item.problem_id, item.problem?.title))}</h2>
        </div>
        <div class="teacher-drawer-actions">
          <button type="button" class="ghost-link" data-student-card="${escapeHtml(displayName)}" data-student-id="${escapeHtml(item.student_id || studentId || "")}">К ученику</button>
          <button type="button" class="ghost-link" data-close-drawer="1">Закрыть</button>
        </div>
      </div>
      <div class="banner ${item.status === "ok" ? "ok" : item.status === "syntax" ? "warn" : "bad"}">
        ${escapeHtml(item.message)}
      </div>
      <p class="muted">${when(item.ts)} · ${ago(item.ts)}${isControl ? "" : ` · тесты ${item.passed} / ${item.total}`}</p>
      ${isControl ? `
        ${prompt}
        ${historyPanel}
        <div class="editor-actions spacing">${copyButton}</div>
        <div class="control-tools"><h3>Ответы</h3>${onlyWrong}</div>${checkNote}
        ${answersHtml ? `<ul class="control-review">${answersHtml}</ul>` : `<p class="muted">Ответы не сохранились.</p>`}` : `
        <div class="review-pair practice-review">
          ${practiceQuestionHtml(item.problem)}
          <div>
            <div class="review-code-head"><h3>Код ученика</h3>${copyButton}</div>
            <pre class="snippet" id="attempt-code">${discussedCode(item.code || "", item.discussion?.[0])}</pre>
            ${prompt}${historyPanel}${explanationHtml}
          </div>
        </div>`}
    `;
    if (item.problem?.statement) {
      renderProblemStatement(attemptBox.querySelector(".review-statement"), {
        ...item.problem, statement: reviewText(item.problem.statement),
      });
    }
  } catch (error) {
    if (openCell !== requested) return;
    attemptBox.innerHTML = `<div class="banner bad">${escapeHtml(error.message)}</div><button type="button" class="ghost-link" data-close-drawer="1">Закрыть</button>`;
  }
}

async function doLogin(event) {
  if (event) event.preventDefault();
  if (loginForm.hidden || loginSubmit.disabled || loginPanel.classList.contains("hidden")) return;
  // A slow /me from boot belongs to the session before this login.
  const session = ++sessionGeneration;
  loginSubmit.disabled = true;
  restoreNote.hidden = true;
  loginError.classList.add("hidden");
  try {
    const data = await api("/api/teacher/login", {
      method: "POST",
      signal: window.AbortSignal?.timeout?.(20000),
      body: JSON.stringify({ pin: pin.value }),
    });
    if (session !== sessionGeneration) return;
    if (data.ok !== true) throw new Error("Вход не подтверждён.");
    teacherCsrf = data.csrf || readCookie("teacher_csrf");
    pin.value = "";
    await showBoard();
  } catch (error) {
    if (session !== sessionGeneration) return;
    loginError.textContent = error.status ? error.message : "Не удалось подтвердить вход. Проверьте связь и повторите попытку.";
    loginError.classList.remove("hidden");
    pin.focus();
    pin.select();
  } finally {
    if (session === sessionGeneration) loginSubmit.disabled = false;
  }
}

function stopAuto() {
  clearInterval(refreshTimer);
  refreshTimer = 0;
}

function refreshVisibleBoard() {
  if (!refreshTimer || document.hidden || loadingSummary) return;
  loadSummary().catch((error) => {
    note(error.message || "Автообновление не удалось.");
  });
}

document.addEventListener("visibilitychange", () => {
  syncCountdowns();
  if (Date.now() - lastLoadedAt >= 12000) refreshVisibleBoard();
});

function startAuto() {
  stopAuto();
  refreshTimer = setInterval(refreshVisibleBoard, 12000);
}

function applySearch() {
  query = boardSearch.value || "";
  renderAll();
  if (view === "accounts") renderAccounts(accountsCache);
}

function findProblem(problemId) {
  const problem = problemById(problemId);
  query = problem ? problem.title : problemId;
  boardSearch.value = query;
  boardCols.value = "all";
  colMode = "all";
  setView("journal");
  renderAll();
}

loginForm.addEventListener("submit", doLogin);
journalRetry.addEventListener("click", () => {
  if (!journalRetry.hidden && !journalStatus.hidden) showBoard();
});

if (practiceToggle) {
  practiceToggle.addEventListener("click", async () => {
    const generation = ++practiceGeneration;
    practiceToggle.disabled = true;
    try {
      const data = await api("/api/teacher/practice", {
        method: "POST",
        signal: window.AbortSignal?.timeout?.(15000),
        body: JSON.stringify({ open: practiceToggle.dataset.open !== "1" }),
      });
      if (generation !== practiceGeneration) return;
      if (data.ok !== true || typeof data.practice !== "boolean") throw new Error("unconfirmed");
      renderPractice(data.practice);
      if (typeof BroadcastChannel === "function") {
        const channel = new BroadcastChannel("checker-practice");
        channel.postMessage("refresh");
        channel.close();
      }
    } catch (error) {
      if (generation === practiceGeneration) {
        practiceText.textContent = error.status ? error.message : "Не удалось подтвердить режим. Обновите журнал.";
      }
    } finally {
      if (generation === practiceGeneration) {
        practiceGeneration += 1;
        practiceToggle.disabled = false;
      }
    }
  });
}

logout.addEventListener("click", signOut);
retryLogout.addEventListener("click", signOut);

document.querySelector(".teacher-tabs")?.addEventListener("click", (event) => {
  const tab = event.target.closest(".teacher-tab[data-view]");
  if (!tab) return;
  setView(tab.dataset.view);
});

accountCreate.addEventListener("submit", event => {
  event.preventDefault();
  saveAccount(accountCreate, {
    action: "create",
    student: document.getElementById("account-create-name").value.trim(),
    password: document.getElementById("account-create-password").value,
  });
});

accountList.addEventListener("submit", event => {
  const form = event.target.closest("[data-account-reset]");
  if (!form) return;
  event.preventDefault();
  const item = accountsCache.find(row => row.student_id === form.dataset.studentId);
  if (!item || item.name !== form.dataset.accountReset) {
    accountNote.textContent = "Обновите список и выберите ученика снова.";
    return;
  }
  const newName = form.elements.namedItem("new_name")?.value.trim() || "";
  if (item.duplicate && !newName) {
    accountNote.textContent = "Укажите отдельное имя для входа.";
    return;
  }
  if (newName && !window.confirm(`Ученик «${item.label}» будет входить как «${newName}». Работы сохранятся, текущие сеансы закроются. Продолжить?`)) return;
  saveAccount(form, {
    action: "reset",
    student_id: item.student_id,
    student: item.name,
    new_name: newName,
    password: form.elements.namedItem("password").value,
  });
});

if (grid) {
  grid.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    const name = event.target.closest("[data-student-card]");
    if (name) {
      event.preventDefault();
      showStudent(name.dataset.studentCard, name.dataset.studentId);
      return;
    }
    const cell = event.target.closest("td.cell[data-student]");
    if (!cell) return;
    event.preventDefault();
    openAttempt(cell.dataset.student, cell.dataset.problem, cell.dataset.id, cell.dataset.studentId);
  });

  grid.addEventListener("click", (event) => {
    const problem = event.target.closest("[data-find-problem]");
    if (problem) {
      findProblem(problem.dataset.findProblem);
      return;
    }
    const name = event.target.closest("[data-student-card]");
    if (name) {
      showStudent(name.dataset.studentCard, name.dataset.studentId);
      return;
    }
    const cell = event.target.closest("td.cell[data-student]");
    if (!cell) return;
    openAttempt(cell.dataset.student, cell.dataset.problem, cell.dataset.id, cell.dataset.studentId);
  });
}

document.addEventListener("click", async (event) => {
  if (event.target.closest("[data-close-drawer]")) {
    closeDrawer();
    return;
  }
  const studentCard = event.target.closest("[data-student-card]");
  if (studentCard && !studentCard.closest("#grid")) {
    showStudent(studentCard.dataset.studentCard, studentCard.dataset.studentId);
    return;
  }
  const openCellBtn = event.target.closest("[data-open-cell]");
  if (openCellBtn) {
    const student = openCellBtn.dataset.openCell;
    const problemId = openCellBtn.dataset.problem;
    const studentId = openCellBtn.dataset.studentId;
    const pupil = summary.students.find((item) => studentId ? item.id === studentId : item.name === student);
    const cell = pupil?.problems?.[problemId];
    openAttempt(student, problemId, cell?.best_attempt_id || cell?.attempt_id || "", studentId);
    return;
  }
  const recent = event.target.closest("[data-attempt]");
  if (recent) {
    openAttempt(recent.dataset.student, recent.dataset.problem, recent.dataset.attempt, recent.dataset.studentId);
    return;
  }
  const problemBtn = event.target.closest("[data-find-problem]");
  if (problemBtn && !problemBtn.closest("#grid")) {
    findProblem(problemBtn.dataset.findProblem);
    return;
  }
  if (event.target.closest("[data-export-controls]")) {
    const since = loadedSince;
    downloadExport(`/api/teacher/controls.txt?since=${since}`, "controls.txt").catch((error) => {
      note(error.message || "Не удалось скачать работы.");
    });
    return;
  }
  const control = event.target.closest("[data-control]");
  if (control) {
    openAttempt(control.dataset.student, "control", control.dataset.control, control.dataset.studentId);
  }
});

attemptBox.addEventListener("click", async (event) => {
  const taskLink = event.target.closest("[data-copy-task]");
  if (taskLink) {
    const url = problemUrl(taskLink.dataset.copyTask);
    if (await copyClassroomText(taskLink, url)) {
      taskLink.textContent = "Ссылка скопирована";
    } else {
      window.prompt("Скопируйте ссылку на задачу", url);
    }
    return;
  }
  const jump = event.target.closest("[data-show-discussion]");
  if (jump) {
    if (attemptBox.classList.contains("only-wrong")) attemptBox.querySelector("[data-only-wrong]")?.click();
    const note = attemptBox.querySelectorAll(".discussion-note")[Number(jump.dataset.showDiscussion)];
    note?.scrollIntoView({ block: "center" });
    return;
  }
  const checkOutput = event.target.closest("[data-check-output]");
  if (checkOutput) {
    await checkControlOutput(checkOutput);
    return;
  }
  const onlyWrong = event.target.closest("[data-only-wrong]");
  if (onlyWrong) {
    if (!onlyWrong.dataset.label) onlyWrong.dataset.label = onlyWrong.textContent;
    const on = attemptBox.classList.toggle("only-wrong");
    if (on && reviewRun?.button.closest("li.ok")) reviewRun.abort();
    onlyWrong.textContent = on ? "Показать все ответы" : onlyWrong.dataset.label;
    onlyWrong.setAttribute("aria-pressed", String(on));
    const copy = attemptBox.querySelector("[data-copy-code]");
    copy.textContent = on ? "Копировать код задач с ошибками" : "Копировать код";
    copy.disabled = !attemptBox.querySelector(on ? "li.bad .control-code" : ".control-code");
    return;
  }
  if (event.target.closest("[data-copy-code]")) {
    const code = document.getElementById("attempt-code");
    const selector = attemptBox.classList.contains("only-wrong") ? "li.bad .control-code" : ".control-code";
    const blocks = [...attemptBox.querySelectorAll(selector)];
    const text = code
      ? code.textContent
      : blocks.map((block) => `# ${block.dataset.title || "Задача"}\n${block.textContent}`).join("\n\n");
    if (!text) {
      event.target.textContent = "Нет кода для копирования";
      return;
    }
    event.target.textContent = await copyClassroomText(event.target, text)
      ? "Скопировано" : "Выделите код и скопируйте вручную";
    return;
  }
  const button = event.target.closest("button.history-item[data-id]");
  if (!button) return;
  openAttempt(button.dataset.student, button.dataset.problem, button.dataset.id, button.dataset.studentId);
});

boardSearch.addEventListener("input", applySearch);

boardTopic.addEventListener("change", () => {
  topicFilter = boardTopic.value || "все";
  savePrefs();
  renderAll();
});

boardCols.addEventListener("change", () => {
  colMode = boardCols.value || "attempted";
  savePrefs();
  renderGrid();
});

boardPeriod.addEventListener("change", () => {
  loadSummary().catch((error) => note(error.message || "Не удалось обновить журнал за выбранный период."));
});

if (boardSort) {
  boardSort.addEventListener("change", () => {
    sortMode = boardSort.value || "recent";
    savePrefs();
    renderAll();
  });
}

if (boardAuto) {
  boardAuto.addEventListener("change", () => {
    savePrefs();
    if (boardAuto.checked) startAuto();
    else stopAuto();
  });
}

boardRefresh.addEventListener("click", async () => {
  boardRefresh.disabled = true;
  try {
    await loadSummary();
    if (view === "accounts") await loadAccounts();
    if (openCell) {
      await openAttempt(openCell.student, openCell.problemId, openCell.attemptId, openCell.studentId);
    } else if (openStudent) {
      showStudent(openStudent, openStudentId);
    }
  } catch (error) {
    note(error.message || "Не удалось обновить журнал.");
  } finally {
    boardRefresh.disabled = false;
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && drawer && !drawer.hidden) {
    closeDrawer();
    return;
  }
  if (event.key === "/" && board && !board.classList.contains("hidden")) {
    const tag = (event.target && event.target.tagName) || "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    event.preventDefault();
    if (view === "archive") setView("journal");
    boardSearch.focus();
  }
});

document.getElementById("import-cancel").addEventListener("click", () => importLogins.close("cancel"));

function chooseImportNames(backup, conflicts) {
  const students = new Map(backup.students.map(item => [String(item.id), item]));
  const counts = new Map();
  for (const attempt of backup.attempts || []) {
    const id = String(attempt?.student_id);
    counts.set(id, (counts.get(id) || 0) + 1);
  }
  const rows = conflicts.map(({ id, name }) => {
    const student = students.get(id);
    if (!student) throw new Error("Проверьте список учеников в копии.");
    const label = document.createElement("label");
    label.className = "name-field";
    label.textContent = `${name} · ${triesLabel(counts.get(id))}`;
    const input = document.createElement("input");
    input.autocomplete = "off";
    input.placeholder = "Новое имя для входа";
    input.required = true;
    input.maxLength = 80;
    input.addEventListener("input", () => {
      const current = input.value.trim().replace(/\s+/g, " ").toLocaleLowerCase("ru");
      input.setCustomValidity(!current || current === name.toLocaleLowerCase("ru") ? "Укажите другое имя." : "");
    });
    label.append(input);
    return { label, input, student };
  });
  importFields.replaceChildren(...rows.map(row => row.label));
  importLogins.returnValue = "";
  importLogins.showModal();
  rows[0].input.focus();
  return new Promise(resolve => {
    importLogins.addEventListener("close", () => {
      const apply = importLogins.returnValue === "restore";
      if (apply) {
        // Change only the copy in memory. The server resolves all work by ID.
        for (const { student, input } of rows) student.display_name = input.value.trim();
      }
      importFields.replaceChildren();
      resolve(apply);
    }, { once: true });
  });
}

const journalUploadLimit = 8_000_000;
const fullBackupLimit = 32_000_000;
const transferHelp = "Для переноса такого журнала обратитесь к администратору.";

async function journalBody(text, format, fullCopy) {
  const file = new Blob([text], { type: format === "csv" ? "text/csv" : "application/json" });
  if (file.size <= journalUploadLimit) return file;
  if (!fullCopy) throw new Error("Список попыток больше 8 МБ. " + transferHelp);
  if (file.size > fullBackupLimit) throw new Error("Копия больше 32 МБ. " + transferHelp);
  if (typeof CompressionStream !== "function") {
    throw new Error("Для загрузки копий больше 8 МБ требуется браузер с поддержкой сжатия. Обновите браузер или обратитесь к администратору.");
  }
  archiveNote("Сжимаю копию перед отправкой…");
  const stream = file.stream().pipeThrough(new CompressionStream("gzip"));
  const packed = await new Response(stream).blob();
  if (packed.size > journalUploadLimit) throw new Error("Сжатая копия больше 8 МБ. " + transferHelp);
  return packed.slice(0, packed.size, "application/gzip");
}

async function uploadJournal(text, format, backup, session) {
  while (session === sessionGeneration) {
    const body = await journalBody(text, format, Boolean(backup));
    if (session !== sessionGeneration) return;
    archiveNote("Загружаю журнал…");
    try {
      return await api(backup ? "/api/teacher/restore.json" : `/api/teacher/import?format=${format}`, {
        method: "POST", body, headers: { "Content-Type": body.type },
      });
    } catch (error) {
      if (error.status === 413) throw new Error("Сервер отклонил файл из-за размера. " + transferHelp);
      if (!backup || !error.conflicts?.length || session !== sessionGeneration) throw error;
      archiveNote("До выбора новых имён журнал остаётся без изменений.");
      const accepted = await chooseImportNames(backup, error.conflicts);
      if (session !== sessionGeneration) return;
      if (!accepted) {
        archiveNote("Загрузка отменена. Журнал остался без изменений.");
        return;
      }
      text = JSON.stringify(backup);
    }
  }
}

if (importInput && importOpen) {
  importOpen.addEventListener("click", () => importInput.click());
  importInput.addEventListener("change", async () => {
    const file = importInput.files && importInput.files[0];
    importInput.value = "";
    if (!file || importOpen.disabled) return;
    const format = /\.json$/i.test(file.name) ? "json" : "csv";
    if (file.size > fullBackupLimit || (format === "csv" && file.size > journalUploadLimit)) {
      archiveNote(`Файл больше ${format === "csv" ? 8 : 32} МБ. ${transferHelp}`, true);
      return;
    }
    const session = sessionGeneration;
    importOpen.disabled = true;
    clearNote();
    try {
      const buffer = await file.arrayBuffer();
      if (sessionGeneration !== session || board.classList.contains("hidden")) return;
      let text;
      try {
        text = new TextDecoder("utf-8", { fatal: true }).decode(buffer);
      } catch {
        throw new Error("Не удалось прочитать файл. Сохраните его в кодировке UTF-8. Журнал не изменён.");
      }
      const data = format === "json" ? JSON.parse(text) : null;
      const backup = data?.format === "informatics-checker-backup";
      if (backup) {
        const rows = ["students", "attempts", "exams", "solution_views"];
        if (!rows.some(key => Array.isArray(data[key])) ||
            rows.some(key => key in data && !Array.isArray(data[key]))) {
          throw new Error("В копии повреждены данные журнала.");
        }
        const summary = `Аккаунтов — ${data.students?.length || 0}, попыток — ${data.attempts?.length || 0}, зачётов — ${data.exams?.length || 0}.`;
        if (!confirm(`Добавить записи из файла «${file.name}»?\n${summary}\n\nУченикам и учителю потребуется войти заново. Дождитесь окончания урока перед восстановлением.`)) return;
      }
      const result = await uploadJournal(text, format, backup ? data : null, session);
      if (!result || session !== sessionGeneration) return;
      if (!result.ok) throw new Error("Сервер не подтвердил загрузку журнала.");
      if (result.restored) {
        endTeacherSession();
        const enriched = result.enriched ? ` Дополнено попыток — ${result.enriched}.` : "";
        restoreNote.textContent = `Копия загружена. Добавлено записей — ${result.inserted}, зачётов — ${result.exams_added}.${enriched} Пропущено — ${result.skipped}. Войдите заново.`;
        restoreNote.hidden = false;
        pin.focus();
        return;
      }
      const message = `Добавлено записей — ${result.inserted}. Пропущено — ${result.skipped}.`;
      try {
        await loadSummary();
        if (session === sessionGeneration) archiveNote(message);
      } catch {
        if (session === sessionGeneration) archiveNote(message + " Обновите журнал, чтобы увидеть изменения.");
      }
    } catch (error) {
      if (session !== sessionGeneration) return;
      archiveNote(error instanceof SyntaxError ? "Не удалось прочитать JSON. Проверьте файл." :
        error.message || "Не удалось загрузить журнал.", true);
    } finally {
      if (session === sessionGeneration) importOpen.disabled = false;
    }
  });
}

async function downloadExport(path, filename) {
  const session = sessionGeneration;
  const response = await fetch(path, { method: "POST", headers: csrfHeaders() });
  if (session !== sessionGeneration) return;
  if (response.status === 401) {
    endTeacherSession();
    throw new Error("Нужен вход учителя");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || "Не удалось скачать файл");
  }
  const blob = await response.blob();
  if (session !== sessionGeneration) return;
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
  return blob.size;
}

function bindExport(id, path, filename) {
  const button = document.getElementById(id);
  if (!button) return;
  button.addEventListener("click", async () => {
    try {
      const size = await downloadExport(path, filename);
      if (size === undefined) return;
      let message = `Скачан файл ${filename}.`;
      if (size > journalUploadLimit) {
        message += id === "backup-json" && size <= fullBackupLimit
          ? " При загрузке браузер попробует сжать копию до 8 МБ."
          : " " + transferHelp;
      }
      archiveNote(message, false, button);
    } catch (error) {
      archiveNote(error.message || "Не удалось скачать файл.", true, button);
    }
  });
}

bindExport("export-csv", "/api/teacher/export.csv", "attempts.csv");
bindExport("export-json", "/api/teacher/export.json", "attempts.json");
bindExport("backup-json", "/api/teacher/backup.json", "backup.json");

boot();
