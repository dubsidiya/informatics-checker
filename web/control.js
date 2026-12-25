const els = {
  student: document.getElementById("student"),
  start: document.getElementById("start"),
  status: document.getElementById("status"),
  localDraftLink: document.getElementById("local-draft-link"),
  clock: document.getElementById("clock"),
  filled: document.getElementById("filled"),
  checkFields: document.getElementById("check-fields"),
  fieldReview: document.getElementById("field-review"),
  fieldNote: document.getElementById("field-note"),
  fieldItems: document.getElementById("field-items"),
  draftStatus: document.getElementById("draft-status"),
  retrySave: document.getElementById("retry-save"),
  choice: document.getElementById("paper-choice"),
  codeLimit: document.getElementById("code-limit"),
  inputLimit: document.getElementById("input-limit"),
  paper: document.getElementById("paper"),
  switcher: document.getElementById("task-switch"),
  taskView: document.getElementById("task-view"),
  stdin: document.getElementById("stdin"),
  fileNote: document.getElementById("file-note"),
  output: document.getElementById("output"),
  run: document.getElementById("run"),
  stop: document.getElementById("stop-run"),
  timer: document.getElementById("timer"),
  prev: document.getElementById("prev"),
  next: document.getElementById("next"),
  result: document.getElementById("result"),
  tasksLink: document.getElementById("tasks-link"),
  handIn: document.getElementById("hand-in"),
};

let tokenKey = "";

let csrf = "";
let token = "";
let tasks = [];
let limits = { field: 200, code: 30000, stdin: 8000 };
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
let practiceOpen = true;
let runner = null;
const fileCache = new Map();
const assessmentChannel = typeof BroadcastChannel === "function" ? new BroadcastChannel("checker-assessment") : null;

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
    const stored = JSON.parse(localCache.getItem(draftStorageKey()) || "{}");
    return stored && typeof stored === "object" ? stored : {};
  } catch (error) {
    return {};
  }
}

function storedToken() {
  return sessionCache.getItem(tokenKey) || localCache.getItem(tokenKey) || "";
}

function loadAnswers() {
  try {
    const stored = JSON.parse(localCache.getItem(answerStorageKey()) || "{}");
    return stored && typeof stored === "object" ? stored : {};
  } catch (error) {
    return {};
  }
}

let progressTimer = null;
let pendingProgress = null;
let sendingProgress = null;
let lastEditAt = 0;
let editedAt = {};
const myEdits = new Set();
const unsent = new Set();
const alternatives = new Map();
let draftLocation = "";
let gradeUnconfirmed = false;
let fieldCheck = null;

function draftStatus(message, warning = false, retry = false) {
  if (els.draftStatus.textContent !== message) els.draftStatus.textContent = message;
  els.draftStatus.className = warning ? "warn" : "";
  els.retrySave.hidden = !retry;
}

function resetProgress() {
  clearFieldCheck();
  clearTimeout(progressTimer);
  progressTimer = pendingProgress = sendingProgress = null;
  lastEditAt = 0;
  editedAt = {};
  myEdits.clear();
  unsent.clear();
  alternatives.clear();
  showChoice();
  draftLocation = "";
  gradeUnconfirmed = false;
  draftStatus("");
}

function readProgress(cache) {
  try {
    const stored = JSON.parse(cache.getItem(progressStorageKey()) || "null");
    if (stored && typeof stored === "object" && !Array.isArray(stored)) return stored;
  } catch { /* The other store may still have the paper. */ }
  return null;
}

// A timestamp belongs to the whole solution of one question. Switching tabs,
// loading the starter code and moving between questions are not edits.
function questionTimes(progress) {
  const stamps = {};
  const at = Number(progress?.savedAt);
  if (!Number.isSafeInteger(at) || at < 0 || at > Date.now() + clockOffset + 60000) return stamps;
  for (const { id } of tasks) {
    if (progress.answers?.[id] == null && progress.drafts?.[id] == null) continue;
    const stamp = progress.editedAt == null ? at : progress.editedAt[id];
    if (Number.isSafeInteger(stamp) && stamp >= 0 && stamp <= at) stamps[id] = stamp;
  }
  return stamps;
}

function combineProgress(base, extra) {
  const result = {
    answers: { ...base?.answers }, drafts: { ...base?.drafts }, editedAt: questionTimes(base),
    current: base?.current || 0, savedAt: Number(base?.savedAt) || 0,
  };
  for (const [id, stamp] of Object.entries(questionTimes(extra))) {
    if (stamp <= (result.editedAt[id] ?? -1)) continue;
    for (const field of ["answers", "drafts"]) {
      if (extra[field]?.[id] != null) result[field][id] = extra[field][id];
      else delete result[field][id];
    }
    result.editedAt[id] = stamp;
    if (stamp > result.savedAt) {
      result.current = extra.current || 0;
      result.savedAt = stamp;
    }
  }
  return result;
}

function solutionText(task, answer, draft) {
  const lines = task.parts?.length
    ? task.parts.map(part => "Ответ № " + part.key + ": " + (answer?.[part.key] || "—"))
    : ["Ответ: " + (answer || "—")];
  return [...lines, "Ввод: " + (draft?.stdin || "—"), "", draft?.code || "Код не написан"].join("\n");
}

function sameSolution(task, a, b) {
  const keys = task.parts?.map(part => part.key);
  const equalAnswers = keys?.length
    ? keys.every(key => (a.answer?.[key] ?? "") === (b.answer?.[key] ?? ""))
    : (a.answer ?? "") === (b.answer ?? "");
  return equalAnswers && (a.draft?.code ?? "") === (b.draft?.code ?? "")
    && (a.draft?.stdin ?? "") === (b.draft?.stdin ?? "");
}

function mySolution(id) {
  return { answer: answers[id], draft: drafts[id], editedAt: editedAt[id] };
}

function rememberChoices() {
  const key = "control-choices:" + token;
  if (!alternatives.size) {
    sessionCache.removeItem(key);
    return;
  }
  const pairs = {};
  for (const [id, other] of alternatives) pairs[id] = [mySolution(id), other];
  if (!sessionCache.setItem(key, JSON.stringify(pairs))) {
    draftStatus("Выбери решение до обновления страницы.", true);
  }
}

function savedChoices() {
  try { return JSON.parse(sessionCache.getItem("control-choices:" + token)) || {}; }
  catch { return {}; }
}

// A suspended tab may miss the storage event announcing a competing edit.
// Only compare this tab's unconfirmed changes, never an old shared snapshot.
function unsentSolutions() {
  const tab = readProgress(sessionCache);
  const result = {};
  if (tab?.ownEdits !== true) return result;
  for (const [id, stamp] of Object.entries(questionTimes(tab))) {
    result[id] = { answer: tab.answers?.[id], draft: tab.drafts?.[id], editedAt: stamp };
  }
  return result;
}

function restoreChoices() {
  const saved = savedChoices();
  const pending = unsentSolutions();
  for (const task of tasks) {
    const id = task.id;
    let [mine, other] = Array.isArray(saved[id]) ? saved[id] : [];
    if (pending[id] && (!mine || pending[id].editedAt > mine.editedAt)) {
      mine = pending[id];
      other = mySolution(id);
      if (pendingProgress && mine.editedAt === other.editedAt) {
        unsent.add(id);
        myEdits.add(id);
      }
    }
    if (!mine) continue;
    if (![mine, other].every(item => Number.isSafeInteger(item?.editedAt)
        && item.editedAt >= 0 && item.editedAt <= Date.now() + clockOffset + 60000)) continue;
    const latest = (editedAt[id] ?? -1) >= other.editedAt ? mySolution(id) : other;
    if (sameSolution(task, mine, latest)) continue;
    answers[id] = mine.answer;
    drafts[id] = mine.draft;
    editedAt[id] = mine.editedAt;
    lastEditAt = Math.max(lastEditAt, latest.editedAt);
    myEdits.add(id);
    alternatives.set(id, latest);
  }
  if (alternatives.size) {
    showChoice();
    rememberChoices();
  } else if (!pendingProgress) {
    sessionCache.removeItem(progressStorageKey());
    sessionCache.removeItem("control-choices:" + token);
  }
}

function showChoice() {
  const [id, other] = alternatives.entries().next().value || [];
  const index = tasks.findIndex(task => task.id === id);
  els.choice.hidden = index < 0;
  const mine = document.getElementById("choice-local");
  const theirs = document.getElementById("choice-other");
  if (index < 0) {
    mine.textContent = theirs.textContent = "";
    return;
  }
  const task = tasks[index];
  document.getElementById("choice-title").textContent = "Задача " + (index + 1) + " · Два решения";
  mine.textContent = solutionText(task, answers[id], drafts[id]);
  theirs.textContent = solutionText(task, other.answer, other.draft);
}

function reviewChoices() {
  if (!alternatives.size || remainingMs() <= 0) return false;
  if (finishing) setStatus("");
  els.choice.focus();
  els.choice.scrollIntoView({ block: "nearest" });
  draftStatus("Перед сдачей выбери версию решения.", true);
  return true;
}

function chooseSolution(useOther) {
  if (locked || finished || !alternatives.size) return;
  const [id, other] = alternatives.entries().next().value;
  alternatives.delete(id);
  if (useOther) {
    answers[id] = other.answer ?? "";
    drafts[id] = other.draft ?? {};
  }
  const index = tasks.findIndex(task => task.id === id);
  if (current === index) renderTask();
  else showTask(index);
  showChoice();
  persistProgress();
  rememberChoices();
  if (!alternatives.size) els.switcher.querySelector('[aria-pressed="true"]')?.focus();
}

document.getElementById("choice-use").addEventListener("click", () => chooseSolution(true));
document.getElementById("choice-keep").addEventListener("click", () => chooseSolution(false));

function receiveChanges(updates, fromServer = false) {
  if (!updates || !token || finished) return false;
  let changed = false;
  let redraw = false;
  for (const task of tasks) {
    const id = task.id;
    const other = updates[id];
    if (!other || !Number.isSafeInteger(other.editedAt) || other.editedAt < 0) continue;
    const stamp = other.editedAt;
    const seen = alternatives.get(id)?.editedAt ?? editedAt[id] ?? -1;
    if (stamp < seen || (!fromServer && stamp === seen)) continue;
    lastEditAt = Math.max(lastEditAt, stamp);
    if (sameSolution(task, mySolution(id), other)) {
      editedAt[id] = stamp;
      if (alternatives.delete(id)) {
        changed = true;
        if (id === tasks[current]?.id) redraw = true;
      }
      continue;
    }
    if (myEdits.has(id)) {
      alternatives.set(id, other);
    } else {
      answers[id] = other.answer ?? "";
      drafts[id] = other.draft ?? {};
      editedAt[id] = stamp;
    }
    changed = true;
    if (id === tasks[current]?.id) redraw = true;
  }
  if (!changed) return false;
  clearFieldCheck();
  showChoice();
  rememberChoices();
  if (redraw) renderTask();
  else renderTabs();
  return true;
}

window.addEventListener("storage", event => {
  if (!token || locked || finished || event.key !== progressStorageKey() || !event.newValue) return;
  let peer;
  try { peer = JSON.parse(event.newValue); } catch { return; }
  const updates = {};
  for (const [id, stamp] of Object.entries(questionTimes(peer))) {
    updates[id] = { editedAt: stamp, answer: peer.answers?.[id], draft: peer.drafts?.[id] };
  }
  if (receiveChanges(updates) && !pendingProgress) {
    draftStatus(alternatives.size ? "Выбери одно из двух решений." : "Обновлено из другой вкладки.", !!alternatives.size);
  }
});

function loadProgressBlob() {
  const shared = readProgress(localCache);
  const tab = readProgress(sessionCache);
  const validTime = draft => {
    const time = Number(draft?.savedAt);
    return time > 0 && time <= Date.now() + clockOffset + 60000 ? time : 0;
  };
  if (tab && shared && (tab.editedAt || shared.editedAt)) {
    return { progress: combineProgress(shared, tab), location: "tab" };
  }
  if (tab && (!shared || validTime(tab) > validTime(shared))) return { progress: tab, location: "tab" };
  const progress = shared || { answers: loadAnswers(), drafts: loadDrafts(), current: 0, savedAt: 0 };
  return { progress, location: "browser" };
}

function saveLocalProgress(progress) {
  const key = progressStorageKey();
  // A tab can write before its queued storage event has been delivered.
  const shared = readProgress(localCache);
  const value = JSON.stringify(shared?.editedAt ? combineProgress(progress, shared) : progress);
  const inBrowser = localCache.setItem(key, value);
  // Another tab can overwrite the shared key before our request reaches
  // the server. Keep just the questions edited here until acknowledgement.
  const tab = { ownEdits: true, answers: {}, drafts: {}, editedAt: {},
    current: progress.current, savedAt: progress.savedAt };
  for (const id of unsent) {
    tab.answers[id] = progress.answers[id];
    tab.drafts[id] = progress.drafts[id];
    tab.editedAt[id] = progress.editedAt[id];
  }
  const inTab = sessionCache.setItem(key, JSON.stringify(tab));
  return inBrowser ? "browser" : inTab ? "tab" : "";
}

function warnUnsaved() {
  const message = draftLocation === "browser" ? "Копия только в этом браузере. Повторю отправку."
    : draftLocation === "tab" ? "Копия только в этой вкладке. Не закрывай её до сохранения на сервере."
    : "Не удалось сохранить. Не закрывай вкладку.";
  draftStatus(message, true, true);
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
  if (!silent) rememberDraft();
  return {
    answers: { ...answers },
    drafts: { ...drafts },
    editedAt: { ...editedAt },
    current,
    savedAt: lastEditAt,
  };
}

function postProgress(progress, keepalive = false) {
  return fetch("/api/control/progress", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify(Object.assign({ token }, progress)),
    keepalive,
    signal: keepalive ? undefined : window.AbortSignal?.timeout?.(8000),
  });
}

function scheduleProgress(delay) {
  if (progressTimer === null) progressTimer = setTimeout(() => sendProgress(), delay);
}

async function sendProgress(keepalive = false) {
  const progress = pendingProgress;
  if (!token || locked || finished || !progress || sendingProgress === progress) return;
  clearTimeout(progressTimer);
  progressTimer = null;
  sendingProgress = progress;
  try {
    const response = await postProgress(progress, keepalive);
    const data = await response.json();
    if (pendingProgress !== progress || locked || finished) return;
    if (response.ok && data.ok === true && data.state === "saved" && data.expired === false) {
      const changed = receiveChanges(data.updates, true);
      pendingProgress = null;
      unsent.clear();
      sessionCache.removeItem(progressStorageKey());
      if (alternatives.size) draftStatus("Выбери одно из двух решений.", true);
      else if (gradeUnconfirmed) draftStatus("Черновик сохранён. Чтобы сдать работу, повтори отправку.", true);
      else if (changed) draftStatus("Черновик сохранён. Добавлены правки из другой вкладки.");
      else draftStatus("Черновик сохранён");
    } else if (data.expired) {
      finishByTimer();
    } else if (data.state === "finished") {
      pendingProgress = null;
      draftStatus("Работа уже сдана. Загружаю результат…");
      await loadVariant(false, false);
      if (!finished) draftStatus("Работа сдана. Обнови страницу, чтобы увидеть результат.", true);
    } else if (data.state === "stale") {
      pendingProgress = null;
      draftStatus("Есть более свежий черновик. Обнови страницу перед продолжением.", true);
    } else if (data.state === "missing" || response.status === 401 || response.status === 403) {
      draftStatus("Не удалось сохранить. Проверь вход в аккаунт и обнови страницу.", true);
    } else if (response.status === 413) {
      draftStatus("Черновик слишком большой. Сократи код или данные для ввода.", true);
    } else if (response.status === 400 && data.detail) {
      draftStatus("Не сохранено. " + data.detail, true);
    } else {
      throw new Error("Save failed");
    }
  } catch {
    if (pendingProgress !== progress || locked || finished) return;
    warnUnsaved();
    scheduleProgress(10000);
  } finally {
    if (sendingProgress === progress) sendingProgress = null;
  }
}

function persistProgress() {
  if (!token || locked || finished) return;
  clearFieldCheck();
  lastEditAt = Math.max(lastEditAt + 1, Math.floor(Date.now() + clockOffset));
  editedAt[tasks[current].id] = lastEditAt;
  myEdits.add(tasks[current].id);
  unsent.add(tasks[current].id);
  pendingProgress = snapshotProgress();
  draftLocation = saveLocalProgress(pendingProgress);
  if (els.retrySave.hidden) draftStatus("Сохраняю…");
  else warnUnsaved();
  scheduleProgress(2000);
}

function flushProgress() {
  sendProgress(true);
}

els.retrySave.addEventListener("click", () => sendProgress());
window.addEventListener("online", () => gradeUnconfirmed && locked ? submitGrade() : sendProgress());

function pickProgress(remote) {
  const { progress: local, location } = loadProgressBlob();
  const previous = questionTimes(remote);
  const merged = combineProgress(remote, local);
  const remoteAt = remote && Number(remote.savedAt) || 0;
  const serverNow = Date.now() + clockOffset;
  lastEditAt = Math.max(remoteAt, Math.min(merged.savedAt, serverNow));
  editedAt = { ...merged.editedAt };
  if (Object.keys(editedAt).some(id => editedAt[id] > (previous[id] ?? -1))) {
    // restoreChoices may show an older personal edit in the live editor.
    // Keep each queued solution paired with its own timestamp.
    pendingProgress = { ...merged, answers: { ...merged.answers }, drafts: { ...merged.drafts }, savedAt: lastEditAt };
    draftLocation = location;
    draftStatus("Отправляю черновик из браузера…");
    scheduleProgress(2000);
  }
  return merged;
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
  if (!finished && !finishing) clockHandle = setInterval(renderClock, 250);
}

// Match Python's character count, including characters outside the BMP.
function withinLimit(text, max) {
  if (text.length <= max) return true;
  return text.length <= 2 * max && Array.from(text).length <= max;
}

function acceptEdit(text, kind, notice) {
  const max = limits[kind];
  const valid = withinLimit(text, max) && !/[\u0000\ud800-\udfff]/u.test(text);
  notice.hidden = valid;
  if (!valid) {
    const label = { code: "В программе", field: "В поле ответа", stdin: "Во вводе для программы" }[kind];
    notice.textContent = withinLimit(text, max)
      ? "Изменение отменено. В тексте есть недопустимый символ."
      : `Изменение отменено. ${label} может быть до ${max.toLocaleString("ru-RU")} символов.`;
  }
  return valid;
}

function ensureEditor() {
  if (editor) {
    editor.refresh();
    return;
  }
  editor = PythonEditor.create(document.getElementById("code"), {
    executionHeaders: () => ({ "X-Control-Token": token }),
    debugInput: async () => ({ stdin: els.stdin.value, ...await taskFile(tasks[current]) }),
    files: () => [tasks[current]?.file],
  });
  runner = PythonEditor.bindRunner(editor, {
    ...els,
    canRun: () => !locked && !!tasks[current],
    beforeRun: rememberDraft,
    readFile: signal => taskFile(tasks[current], signal),
  });
  editor.on("beforeChange", (cm, change) => {
    if (silent || locked || !tasks[current]) return;
    const previous = cm.getValue();
    const from = cm.indexFromPos(change.from);
    const to = cm.indexFromPos(change.to);
    const next = previous.slice(0, from) + change.text.join("\n") + previous.slice(to);
    // Let pupils shorten an oversized draft left by an older browser.
    if (next.length < previous.length && !withinLimit(previous, limits.code)) return;
    if (!acceptEdit(next, "code", els.codeLimit)) change.cancel();
  });
  editor.on("change", () => {
    if (silent || !tasks[current]) return;
    persistProgress();
  });
}

function starter(task) {
  if (task.file) {
    return `# Напиши решение на Python.\n# Файл задачи уже лежит рядом: open("${task.file}")\n\n`;
  }
  return "# Напиши решение на Python.\n\n";
}

function rememberDraft() {
  const task = tasks[current];
  if (!task || !editor) return;
  drafts[task.id] = { code: editor.getValue(), stdin: els.stdin.value };
}

function applyDraft(task) {
  const saved = drafts[task.id] || {};
  silent = true;
  editor.loadDraft(`${token}:${task.id}`, typeof saved.code === "string" ? saved.code : starter(task));
  silent = false;
  els.stdin.value = typeof saved.stdin === "string" ? saved.stdin : "";
  runner.reset();
  els.fileNote.textContent = task.file
    ? `При запуске файл задачи доступен как open("${task.file}").`
    : "К этой задаче файла нет. Можно читать данные через input().";
}

function answerFilled(task) {
  const value = answers[task.id];
  if (Array.isArray(task.parts) && task.parts.length) {
    if (!value || typeof value !== "object") return false;
    return task.parts.every((part) => String(value[part.key] ?? "").trim());
  }
  return String(value ?? "").trim().length > 0;
}

function filledCount() {
  return tasks.filter(answerFilled).length;
}

function clearFieldCheck() {
  if (!fieldCheck) return;
  fieldCheck.abort();
  fieldCheck = null;
  els.fieldReview.hidden = true;
  els.fieldItems.replaceChildren();
  els.checkFields.disabled = false;
  els.checkFields.setAttribute("aria-expanded", "false");
}

function goToIssue(index, issue) {
  if (locked || finished) return;
  clearFieldCheck();
  showTask(index);
  if (issue.field === "code") {
    editor.getWrapperElement().scrollIntoView({ block: "center" });
    editor.focus();
    if (issue.line) editor.setCursor(Math.max(0, issue.line - 1), 0);
    return;
  }
  const field = [...els.taskView.querySelectorAll("input[name]")].find(input =>
    (input.dataset.part || "value") === issue.field);
  field?.focus();
  field?.scrollIntoView({ block: "center" });
}

function showFieldIssues(issues) {
  const reasons = {
    empty: "Заполни ответ", integer: "Нужно одно целое число", pair: "Нужны два целых числа",
    order: "Укажи числа по возрастанию", missing: "Добавь код решения", syntax: "Ошибка синтаксиса",
  };
  els.fieldNote.textContent = issues.length
    ? "Выбери замечание, чтобы перейти к полю или коду. Правильность ответов проверяется при сдаче."
    : "Поля заполнены, синтаксических ошибок не найдено. Правильность ответов проверяется при сдаче.";
  const blank = document.createElement("div");
  blank.className = "unanswered";
  const caption = document.createElement("strong");
  caption.textContent = "Без ответа";
  blank.append(caption);
  tasks.forEach((task, index) => {
    const items = issues.filter(issue => issue.id === task.id);
    if (!items.length) return;
    if (items.length === (task.parts?.length || 1) && items.every(i => i.reason === "empty")) {
      const link = document.createElement("button");
      link.type = "button";
      link.textContent = index + 1;
      link.setAttribute("aria-label", `Задача ${index + 1} без ответа`);
      link.onclick = () => goToIssue(index, items[0]);
      blank.append(link);
      return;
    }
    const group = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = `Задача ${index + 1}`;
    group.append(title);
    for (const issue of items) {
      const link = document.createElement("button");
      link.type = "button";
      const part = task.parts?.find(item => item.key === issue.field);
      const prefix = part ? `№ ${part.key} · ` : "";
      const line = issue.line ? ` · строка ${issue.line}` : "";
      link.textContent = prefix + reasons[issue.reason] + line;
      link.setAttribute("aria-label", title.textContent + ". " + link.textContent);
      link.onclick = () => goToIssue(index, issue);
      group.append(link);
    }
    els.fieldItems.append(group);
  });
  if (blank.childElementCount > 1) els.fieldItems.append(blank);
}

async function checkFields() {
  if (locked || finished || !token || reviewChoices()) return;
  clearFieldCheck();
  const check = fieldCheck = new AbortController();
  els.checkFields.disabled = true;
  els.checkFields.setAttribute("aria-expanded", "true");
  els.fieldReview.hidden = false;
  els.fieldNote.textContent = "Проверяю заполнение полей и синтаксис Python…";
  const timeout = setTimeout(() => check.abort(), 12000);
  try {
    const response = await fetch("/api/control/validate", {
      method: "POST", headers: headers(), signal: check.signal,
      body: JSON.stringify({ token, ...snapshotProgress() }),
    });
    const data = await response.json();
    if (fieldCheck !== check) return;
    if (!response.ok || !Array.isArray(data?.issues)) {
      els.fieldNote.textContent = data?.detail || "Не удалось проверить поля. Повтори попытку.";
      return;
    }
    showFieldIssues(data.issues);
  } catch {
    if (fieldCheck === check) els.fieldNote.textContent = "Не удалось проверить поля. Проверь связь и повтори попытку.";
  } finally {
    clearTimeout(timeout);
    if (fieldCheck === check) els.checkFields.disabled = false;
  }
}

els.checkFields.addEventListener("click", checkFields);
document.getElementById("close-review").addEventListener("click", () => {
  clearFieldCheck();
  els.checkFields.focus();
});

function renderTabs() {
  els.switcher.innerHTML = tasks.map((task, index) => {
    const mark = marks[task.id];
    const filled = !mark && answerFilled(task);
    const partial = !mark && !filled && task.parts?.filter(part => String(answers[task.id]?.[part.key] ?? "").trim()).length;
    const state = mark ? (mark.ok ? "is-right" : "is-wrong") : filled ? "is-filled" : partial ? "is-partial" : "";
    const note = mark ? (mark.ok ? "верно" : "не засчитано") : filled ? "ответ есть"
      : partial ? `заполнено ${partial} из ${task.parts.length} полей` : "ответ пуст";
    const label = `Задача ${index + 1}, ${note}. ${escapeHtml(task.title)}`;
    return `<button type="button" class="control-tab ${state}" data-index="${index}" aria-pressed="${index === current}" title="${label}" aria-label="${label}">${index + 1}</button>`;
  }).join("");
  if (els.filled) {
    els.filled.textContent = tasks.length ? `Заполнено ${filledCount()} из ${tasks.length}` : "";
  }
  els.prev.disabled = current === 0;
  els.checkFields.hidden = locked || finished;
  els.next.disabled = current === tasks.length - 1;
  runner?.sync();
  if (editor) editor.setOption("readOnly", locked || alternatives.has(tasks[current]?.id));
  if (els.handIn) {
    els.handIn.disabled = finished || finishing || (locked && !gradeUnconfirmed);
    els.handIn.textContent = finished ? "Работа сдана" : finishing ? "Сдаю работу…"
      : gradeUnconfirmed && locked ? "Повторить отправку" : "Сдать контрольную";
  }
}

function renderTask() {
  const task = tasks[current];
  const readOnly = locked || alternatives.has(task.id);
  els.codeLimit.hidden = els.inputLimit.hidden = true;
  els.stdin.disabled = readOnly;
  const mark = marks[task.id];
  const taskOk = mark && mark.ok === true;
  const taskBad = mark && mark.ok === false;
  const reason = mark?.code_issue === "syntax" ? "Ошибка синтаксиса" : mark?.needs_code ? "Нужен код" : "Неверно";
  const file = task.file
    ? `<p><a href="${escapeHtml(taskFileUrl(task))}" download="${escapeHtml(task.file)}">Скачать файл к задаче</a></p>`
    : "";
  const saved = answers[task.id];
  const fields = Array.isArray(task.parts) && task.parts.length
    ? task.parts.map((part, index) => {
      const partOk = mark && Array.isArray(mark.parts) ? mark.parts[index] : null;
      const state = partOk === true ? " is-right" : partOk === false ? " is-wrong" : "";
      const value = saved && typeof saved === "object" ? saved[part.key] ?? "" : "";
      const partMark = partOk === true ? "Верно" : partOk === false ? reason : "";
      return `<label class="control-field${state}">
        <span>${escapeHtml(part.label)}. ${escapeHtml(part.hint)}</span>
        <div class="control-prompt">${escapeHtml(part.prompt)}</div>
        <input name="${escapeHtml(task.id)}" data-part="${escapeHtml(part.key)}" type="text" inputmode="text" autocomplete="off" spellcheck="false" value="${escapeHtml(value)}"${locked ? " disabled" : ""}>
        <p class="control-mark"${partMark ? "" : " hidden"}>${partMark}</p>
      </label>`;
    }).join("")
    : `<label class="control-field${taskOk ? " is-right" : ""}${taskBad ? " is-wrong" : ""}">
        <span>${escapeHtml(task.hint)}. Это поле идёт в зачёт</span>
        <input name="${escapeHtml(task.id)}" type="text" inputmode="text" autocomplete="off" spellcheck="false" value="${escapeHtml(typeof saved === "string" || Number.isInteger(saved) ? saved : "")}"${locked ? " disabled" : ""}>
        <p class="control-mark"${mark ? "" : " hidden"}>${taskOk ? "Верно" : reason}</p>
      </label>`;
  els.taskView.className = `panel control-task${taskOk ? " is-right" : ""}${taskBad ? " is-wrong" : ""}`;
  els.taskView.innerHTML = `
    <p class="eyebrow">${escapeHtml(task.topic)} · задача ${current + 1} из ${tasks.length}</p>
    <h2>${escapeHtml(task.title)}</h2>
    <div class="control-statement">${escapeHtml(task.statement)}</div>
    ${file}
    ${fields}
    <p class="banner warn" id="field-limit" role="alert" hidden></p>`;
  applyDraft(task);
  if (readOnly) els.taskView.querySelectorAll("input[name]").forEach(field => { field.disabled = true; });
  renderTabs();
  editor.refresh();
}

function showTask(index) {
  if (!tasks.length) return;
  const next = Math.max(0, Math.min(tasks.length - 1, index));
  if (next === current) return;
  rememberDraft();
  readAnswerFields();
  current = next;
  renderTask();
  // Browsing an older tab must not turn its answers into the latest edit.
  if (!locked && pendingProgress) pendingProgress.current = current;
}

async function ensureSession() {
  if (window.studentAccount) await window.studentAccount.ready;
  if (window.studentAccount && window.studentAccount.loggedIn()) {
    csrf = window.studentAccount.csrf();
    return true;
  }
  setStatus("Сначала войди в аккаунт.");
  if (window.studentAccount) window.studentAccount.focus();
  return false;
}

function draftDifferences(questions, local, accepted) {
  if (!local || !accepted) return [];
  // Only include the pupil's fields. Never serialize the whole draft or the paper token.
  function fields(task, progress) {
    const text = value => typeof value === "string" || Number.isInteger(value) ? String(value) : "";
    const answer = progress.answers?.[task.id];
    const draft = progress.drafts?.[task.id];
    const code = text(draft?.code);
    return [
      ...(task.parts?.length
        ? task.parts.map(part => [`Ответ № ${part.key}`, text(answer?.[part.key])])
        : [["Ответ", text(answer)]]),
      ["Ввод", text(draft?.stdin)],
      ["Код", code === starter(task) ? "" : code],
    ];
  }
  const rows = [];
  const choices = savedChoices();
  const pending = unsentSolutions();
  questions.forEach((task, index) => {
    const prior = choices[task.id]?.[0] ?? pending[task.id];
    const mine = fields(task, prior ? {
      answers: { [task.id]: prior.answer }, drafts: { [task.id]: prior.draft },
    } : local);
    const used = fields(task, accepted);
    if (!mine.some(([, value], i) => value && value !== used[i][1])) return;
    const content = mine.filter(([, value]) => value).map(([label, value]) => label + "\n" + value).join("\n\n");
    rows.push({ title: `Задача ${index + 1} · ${task.title}`, content });
  });
  return rows;
}

function showLocalDraft(rows) {
  const paperToken = token;
  const box = document.createElement("section");
  box.id = "local-draft";
  box.tabIndex = -1;
  box.innerHTML = `
    <h3>Другой черновик на этом устройстве</h3>
    <p>В редакторе показана проверенная работа. Здесь можно посмотреть свои правки, которые в неё не вошли. Оценка не изменится.</p>
    <button type="button" class="ghost-btn">Скачать черновик (.txt)</button>`;
  for (const row of rows) {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    const pre = document.createElement("pre");
    summary.textContent = row.title;
    pre.textContent = row.content;
    details.append(summary, pre);
    box.append(details);
  }
  box.querySelector("button").addEventListener("click", () => {
    if (!finished || token !== paperToken || !window.studentAccount.loggedIn()) return;
    const text = ["Черновик контрольной. Эти правки не вошли в проверенную работу.",
      ...rows.map(row => row.title + "\n\n" + row.content)].join("\n\n");
    downloadBlob(new Blob([text], {type: "text/plain;charset=utf-8"}), "Черновик контрольной.txt");
  });
  els.result.append(box);
  els.localDraftLink.hidden = false;
}

function showScore(data) {
  document.body.classList.add("paper-done");
  els.start.textContent = "Собрать новый вариант";
  const verdict = data.passed ? "Сдал" : "Не сдал";
  els.result.className = `panel result ${data.passed ? "is-pass" : "is-fail"}`;
  els.result.innerHTML = `
      <p class="verdict">${verdict}</p>
      <div class="control-score">
        <p><span>Балл</span><strong>${data.score} из ${data.total}</strong></p>
        <p><span>Верных задач</span><strong>${data.percent}%</strong></p>
      </div>
      <p class="muted">${data.expired ? "Время вышло, работа проверена." : "Зачёт ставится от 80%. Для каждого ответа нужен код без синтаксических ошибок."}</p>`;
  if (data.report_status) {
    const note = document.createElement("p");
    const queued = data.report_status === "queued";
    note.className = queued && data.saved_to ? "muted" : "banner warn";
    const copy = data.saved_to ? "Файл работы на рабочем столе. " : "Не удалось записать файл на рабочий стол. ";
    const delivery = queued ? "Копия поставлена в очередь на отправку. Уточни у учителя, получил ли он её."
      : data.saved_to ? "Автоматической отправки не будет. Передай файл учителю."
      : "Покажи учителю результат и код до начала новой работы.";
    note.textContent = copy + delivery;
    els.result.appendChild(note);
  }
}

function showVariant(data) {
  clockOffset = Number(data.now || Date.now()) - Date.now();
  const same = token && token === data.token;
  token = data.token;
  tasks = data.tasks || [];
  if (data.limits) limits = data.limits;
  // A late submission or another tab can leave a different program in this browser.
  // Capture it before resetting the editor. Only the server copy gets the marks.
  const differences = data.finished
    ? draftDifferences(tasks, (same && pendingProgress) || loadProgressBlob().progress, data.progress)
    : [];
  els.localDraftLink.hidden = true;
  if (!same || data.finished) {
    resetProgress();
    const progress = data.finished ? (data.progress || {}) : pickProgress(data.progress);
    answers = progress.answers && typeof progress.answers === "object" ? progress.answers : {};
    drafts = progress.drafts && typeof progress.drafts === "object" ? progress.drafts : {};
    current = Math.max(0, Math.min(Math.max(tasks.length - 1, 0), Math.trunc(Number(progress.current)) || 0));
    if (!data.finished) restoreChoices();
    marks = {};
    finished = false;
    locked = false;
  }
  if (localCache.setItem(tokenKey, token)) sessionCache.removeItem(tokenKey);
  else sessionCache.setItem(tokenKey, token);
  assessmentChannel?.postMessage(window.studentAccount.session().student_id);
  els.paper.classList.remove("hidden");
  document.body.classList.add("paper-open");
  ensureEditor();
  if (data.finished && Array.isArray(data.results)) {
    finished = true;
    locked = true;
    marks = {};
    data.results.forEach((item) => {
      marks[item.id] = item;
    });
    renderTask();
    showScore(data);
    if (differences.length) showLocalDraft(differences);
    stopClock();
    renderClock();
    setStatus("Контрольная уже сдана. Можно собрать новый вариант.");
    return;
  }
  document.body.classList.remove("paper-done");
  els.result.classList.add("hidden");
  els.result.replaceChildren();
  els.start.textContent = "Собрать вариант";
  renderTask();
  setStatus("");
  armTimer(data);
}

function confirmedScore(data, questions) {
  if (data?.finished !== true || typeof data.passed !== "boolean" || data.total !== questions.length ||
      !Array.isArray(data.results) || data.results.length !== questions.length) return false;
  const marks = new Map(data.results.map(item => [item?.id, item]));
  if (!questions.every(task => typeof marks.get(task.id)?.ok === "boolean")) return false;
  const correct = data.results.filter(item => item.ok).length;
  return data.score === correct && data.percent === Math.floor(100 * correct / data.total);
}

function validVariant(data, requestedToken) {
  if (typeof data?.token !== "string" || !data.token || (requestedToken && requestedToken !== data.token) ||
      !Number.isFinite(data.deadline) || !Number.isFinite(data.now) ||
      !Array.isArray(data.tasks) || data.tasks.length !== 10) return false;
  if (!data.tasks.every(task => typeof task?.id === "string" && task.id &&
      typeof task.title === "string" && typeof task.statement === "string" &&
      (!task.parts || (Array.isArray(task.parts) && task.parts.every(part => typeof part?.key === "string"))))) {
    return false;
  }
  if (new Set(data.tasks.map(task => task.id)).size !== data.tasks.length) return false;
  return data.finished ? confirmedScore(data, data.tasks) : !data.results;
}

async function loadVariant(fresh, restart) {
  if (!(await ensureSession())) return;
  els.start.disabled = true;
  setStatus(fresh ? "Собираю вариант…" : "Открываю вариант…");
  const path = fresh ? "/api/control/start" : "/api/control/resume";
  const body = fresh ? { restart: Boolean(restart) } : { token: token || storedToken() };
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: headers(),
      body: JSON.stringify(body),
      signal: window.AbortSignal?.timeout?.(20000),
    });
    const data = await response.json().catch(() => ({}));
    if (allowLeave) return;
    if (!response.ok) {
      if (!fresh && response.status === 400 && data?.detail) {
        for (const cache of [sessionCache, localCache]) {
          if (cache.getItem(tokenKey) === body.token) cache.removeItem(tokenKey);
        }
      }
      setStatus(data?.detail || "Не удалось открыть вариант. Повтори попытку.");
      return;
    }
    if (!validVariant(data, body.token)) {
      setStatus("Сервер не вернул полный вариант. Повтори попытку.");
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
    payload[task.id] = answers[task.id] ?? (task.parts ? {} : "");
  });
  return payload;
}

els.paper.addEventListener("input", (event) => {
  const field = event.target;
  if (locked || !field.name) return;
  if (!acceptEdit(field.value, "field", document.getElementById("field-limit"))) {
    const old = answers[field.name];
    field.value = (field.dataset.part ? old?.[field.dataset.part] : old) ?? "";
    return;
  }
  readAnswerFields();
  renderTabs();
  persistProgress();
});
els.stdin.addEventListener("input", () => {
  if (locked) return;
  if (!acceptEdit(els.stdin.value, "stdin", els.inputLimit)) {
    els.stdin.value = drafts[tasks[current].id]?.stdin ?? "";
    return;
  }
  persistProgress();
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
  if (reviewChoices()) return false;
  clearFieldCheck();
  runner?.reset();
  finishing = true;
  clearTimeout(progressTimer);
  progressTimer = null;
  const progress = snapshotProgress();
  const submittedToken = token;
  locked = true;
  stopClock();
  renderTask();
  const button = els.handIn;
  if (button) button.disabled = true;
  setStatus("Проверяю ответы…");
  draftStatus("Сдаю работу…");
  try {
    if (!(await ensureSession())) {
      draftStatus("Сначала войди в аккаунт.", true);
      return false;
    }
    // Keepalive has a small shared byte budget in browsers. Reserve it for
    // pagehide, since the combined drafts can easily exceed that budget.
    let acknowledgement;
    try {
      // After the deadline only the hand-in can still use the grace period.
      const saved = deadline && remainingMs() <= 0 ? null : await postProgress(progress);
      acknowledgement = saved?.ok && await saved.json();
    } catch (error) {
      /* grade still sends the code that was in the editor */
    }
    if (submittedToken !== token) return false;
    if (acknowledgement?.state === "finished") {
      await loadVariant(false, false);
      if (!finished) draftStatus("Работа сдана. Обнови страницу, чтобы увидеть результат.", true);
      return finished;
    }
    if (acknowledgement?.state === "saved" && acknowledgement.ok === true) {
      receiveChanges(acknowledgement.updates, true);
      if (reviewChoices()) return false;
    }
    const response = await fetch("/api/control/grade", {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({
        token, ...progress, answers: collectAnswers(), sync_submission: true,
      }),
      signal: window.AbortSignal?.timeout?.(30000),
    });
    const data = await response.json().catch(() => ({}));
    if (submittedToken !== token) return false;
    if (!response.ok || !confirmedScore(data, tasks)) {
      const message = data?.detail || "Нет подтверждения сдачи. Повтори отправку.";
      setStatus(message);
      draftStatus(message, true);
      return false;
    }
    if (data.progress) {
      // Another tab or the deadline may have submitted a different revision.
      // Display marks only alongside the actual program the teacher received.
      showVariant({ ...data, token, tasks });
    } else {
      finished = true;
      resetProgress();
      assessmentChannel?.postMessage(window.studentAccount.session().student_id);
      stopClock();
      renderClock();
      paint(data.results);
      showScore(data);
    }
    if (data.saved_to) {
      setStatus((data.expired ? "Время вышло. " : "") + "Работа сохранена: " + data.saved_to);
    } else if (data.save_error) {
      setStatus(data.save_error);
    } else {
      setStatus(data.expired ? "Время вышло." : data.progress && !data.submitted ? "Открыта уже сданная работа." : "");
    }
    els.result.scrollIntoView({ behavior: "smooth", block: "nearest" });
    if (data.expired && !data.progress) await loadVariant(false, false);
    return true;
  } catch (error) {
    setStatus("Нет подтверждения сдачи. Проверь связь и повтори отправку.");
    draftStatus(els.status.textContent, true);
    return false;
  } finally {
    finishing = false;
    if (!finished && token === submittedToken) {
      gradeUnconfirmed = !alternatives.size || remainingMs() <= 0;
      locked = remainingMs() <= 0;
      renderTask();
      if (!locked) {
        armTimer({ now: Date.now() + clockOffset, deadline });
        if (pendingProgress) scheduleProgress(2000);
      }
      if (button) button.disabled = false;
    }
  }
}

function finishByTimer() {
  if (finished || finishing) return;
  setStatus("Время вышло. Проверяю ответы.");
  submitGrade();
}

els.paper.addEventListener("submit", (event) => {
  event.preventDefault();
});
if (els.handIn) {
  els.handIn.addEventListener("click", () => {
    if (finished || finishing) return;
    if (reviewChoices()) return;
    readAnswerFields();
    const blank = tasks.length - filledCount();
    if (!locked && blank > 0 && !window.confirm(`В ${blank} из ${tasks.length} задач остались пустые поля. Сдать работу как есть?`)) return;
    submitGrade();
  });
}
document.addEventListener("keydown", (event) => {
  if (event.altKey && (event.key === "ArrowLeft" || event.key === "ArrowRight") && token && !finished) {
    const target = event.target;
    if (!(target instanceof Element) || !target.closest("input, textarea, .CodeMirror")) {
      event.preventDefault();
      showTask(current + (event.key === "ArrowRight" ? 1 : -1));
      return;
    }
  }
  if (event.key !== "Enter" || event.isComposing) return;
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  const target = event.target;
  if (!(target instanceof Element)) return;
  if (target.closest("textarea, .CodeMirror, .editor-wrap")) return;
  if (target.id === "hand-in") return;
  if (!target.closest("#paper")) return;
  if (target.closest("button, a")) return;
  event.preventDefault();
}, true);

function taskFileUrl(task) {
  const version = task.file_version ? "?v=" + encodeURIComponent(task.file_version) : "";
  return "/api/control/file/" + encodeURIComponent(task.file) + version;
}

async function taskFile(task, signal) {
  if (!task.file) return { filename: "", file: "" };
  const url = taskFileUrl(task);
  if (fileCache.has(url)) return fileCache.get(url);
  const response = await fetch(url, { signal });
  if (response.status === 404) throw new Error("Файл этого варианта недоступен. Сообщи учителю.");
  if (!response.ok) throw new Error("Не удалось подставить файл задачи.");
  const packed = { filename: task.file, file: await response.text() };
  fileCache.set(url, packed);
  return packed;
}

els.start.addEventListener("click", () => loadVariant(true, finished));

const leaveDialog = document.getElementById("leave");
const leaveStay = document.getElementById("leave-stay");
let allowLeave = false;

function examLive() {
  return Boolean(token) && !finished && tasks.length > 0;
}

function askLeave() {
  leaveDialog.classList.remove("hidden");
  leaveStay.focus();
}

function hideLeave() {
  leaveDialog.classList.add("hidden");
}

leaveStay.addEventListener("click", hideLeave);
leaveDialog.addEventListener("keydown", (event) => {
  if (event.key === "Escape") hideLeave();
});
async function downloadTaskFile(url, name) {
  const response = await fetch(url);
  if (!response.ok) {
    setStatus("Не удалось скачать файл.");
    return;
  }
  downloadBlob(await response.blob(), name);
}

function downloadBlob(blob, name) {
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

document.addEventListener("click", (event) => {
  const link = event.target.closest("a[href]");
  if (!link || !examLive() || allowLeave) return;
  const url = new URL(link.href, location.href);
  if (!practiceOpen && url.pathname === "/") return;
  if (url.origin === location.origin && url.pathname.startsWith("/api/control/file/")) {
    event.preventDefault();
    const name = decodeURIComponent(url.pathname.split("/").pop() || "");
    downloadTaskFile(url.href, name).catch(() => setStatus("Не удалось скачать файл. Проверь связь и повтори попытку."));
    return;
  }
  if (link.target === "_blank" || link.hasAttribute("download")) return;
  if (url.origin === location.origin && url.pathname === "/control") return;
  event.preventDefault();
  askLeave(url.href);
});
window.addEventListener("beforeunload", (event) => {
  if (!examLive() || allowLeave) return;
  flushProgress();
  event.preventDefault();
  event.returnValue = "";
});

watchPractice(data => {
  practiceOpen = data.practice;
  if (els.tasksLink) els.tasksLink.hidden = !practiceOpen;
});

csrf = readCookie("student_csrf");
window.addEventListener("beforestudentlogout", event => {
  if (token && pendingProgress && !locked && !finished) {
    // Await a normal request while this session is still valid. Keepalive
    // would silently drop a full paper over the browser's 64 KiB budget.
    event.detail.waitUntil(postProgress(pendingProgress));
  }
});
window.addEventListener("accountreset", () => {
  allowLeave = true;
  locked = true;
  token = "";
  els.localDraftLink.hidden = true;
  els.result.replaceChildren();
  resetProgress();
  stopClock();
  runner?.reset();
});
window.addEventListener("pagehide", flushProgress);
(async () => {
  const me = await window.studentAccount.ready;
  if (!me?.ok) return;
  tokenKey = "control-token:" + me.student_id;
  if (storedToken()) loadVariant(false, false);
})();
