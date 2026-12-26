(async function () {
  const byId = id => document.getElementById(id);
  const session = await window.studentAccount.ready;
  if (window.studentAccount.closing()) return;
  if (!session.ok) return location.replace("/");
  const sync = window.accountDrafts;
  sync.start(session);

  const works = byId("works");
  const history = byId("history");
  const review = byId("review");
  const version = byId("version");
  const filter = byId("filter");
  const search = byId("search");
  const narrow = matchMedia("(max-width: 760px)");
  const date = new Intl.DateTimeFormat("ru", { day: "numeric", month: "short", year: "numeric" });
  const time = new Intl.DateTimeFormat("ru", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const shortDate = new Intl.DateTimeFormat("ru", { dateStyle: "short", timeStyle: "short" });
  const plural = new Intl.PluralRules("ru");
  const stamp = row => date.format(row.ts * 1000) + " · " + time.format(row.ts * 1000);
  let entries = [];
  let selected;
  let reader;
  let source = "";
  let generation = 0;
  let request = 0;
  let locked = false;
  let latest;
  const recovery = draftRecovery(session, async () => {
    const current = generation;
    const data = await fetchData("/api/student/attempts");
    if (!data || locked || current !== generation) return;
    latest.data = data;
    const aliases = new Map();
    for (const task of [...latest.catalog, ...data.archived]) {
      for (const alias of task.aliases || []) aliases.set(alias, task.id);
    }
    return aliases;
  }, () => {
    sync.scan();
    filter.value = "draft";
    search.value = "";
    history.classList.remove("reading");
    renderHistory();
  });

  function clearSource() {
    ++request;
    source = "";
    byId("program").hidden = true;
    byId("retry").hidden = true;
    byId("copy-status").textContent = "";
    byId("code-message").textContent = "";
    byId("verdict").textContent = "";
    if (reader) {
      reader.setValue("");
      reader.clearHistory();
    } else byId("source").replaceChildren();
  }

  function clearHistory() {
    ++generation;
    recovery.hide();
    byId("draft-sync").hidden = true;
    latest = null;
    clearSource();
    entries = [];
    selected = null;
    version.replaceChildren();
    works.replaceChildren();
    byId("totals").hidden = history.hidden = review.hidden = true;
    history.classList.remove("reading");
    byId("task-name").textContent = byId("topic").textContent = "";
  }

  function notice(message, retry = false, practice = false) {
    byId("notice").hidden = false;
    byId("notice").querySelector("p").textContent = message;
    byId("reload").hidden = !retry;
    byId("to-practice").hidden = !practice;
  }

  function lock() {
    locked = true;
    clearHistory();
    notice("История решений откроется после зачёта или контрольной, когда тренировка будет доступна.");
  }

  async function fetchData(url) {
    const response = await fetch(url, { cache: "no-store", signal: window.AbortSignal?.timeout?.(12000) });
    if (response.status === 401) {
      clearHistory();
      location.replace("/");
      return;
    }
    if (response.status === 403) return lock();
    if (!response.ok) throw Error("history");
    const data = await response.json();
    if (url !== "/api/problems" && data.student_id !== session.student_id) {
      clearHistory();
      location.reload();
      return;
    }
    return data;
  }

  function groupAttempts({ attempts, archived }, catalog) {
    const tasks = new Map();
    for (const task of [...catalog, ...archived]) {
      tasks.set(task.id, task);
      for (const alias of task.aliases || []) tasks.set(alias, task);
    }
    const groups = new Map();
    function group(id) {
      const task = tasks.get(id);
      const key = task?.id || id;
      if (!groups.has(key)) {
        groups.set(key, {
          id: key, title: task?.title || id, topic: task?.topic || "Архив",
          available: !!task, attempts: [], drafts: [], solved: false,
        });
      }
      return groups.get(key);
    }
    for (const row of attempts) {
      if (row.problem_id === "control") {
        groups.set(row.id, {
          title: "Контрольная", topic: stamp(row), control: true, solved: row.status === "ok",
          attempts: [row], drafts: [],
        });
      } else {
        const entry = group(row.problem_id);
        entry.attempts.push(row);
        if (row.status === "ok") entry.solved = true;
      }
    }
    // Keep imported versions separate from the active editor and from grades.
    const prefix = "student:" + session.student_id + ":";
    let keys = [];
    try { keys = Object.keys(localStorage); } catch { /* Still show remote drafts. */ }
    for (const key of new Set([...keys, ...sync.keys()])) {
      if (!key.startsWith(prefix)) continue;
      const draft = DraftImport.describe(key.slice(prefix.length));
      if (!draft || (draft.exam && !draft.copy && !sync.confirmed(key)) || !sync.saved(key)?.trim()) continue;
      const entry = group(draft.id);
      if (draft.id === null) {
        entry.title = "Песочница";
        entry.topic = "Свободный код";
        entry.available = entry.playground = true;
      }
      const label = draft.exam ? "Зачёт №" + draft.exam + (draft.copy ? " · копия " + draft.copy : " · черновик")
        : draft.copy ? "Копия черновика №" + draft.copy
        : "Черновик" + (draft.id !== entry.id ? " · " + draft.id : "");
      entry.drafts.push({ key, label, copy: draft.copy, exam: !!draft.exam });
    }
    for (const entry of groups.values()) entry.drafts.sort((a, b) => Number(a.exam) - Number(b.exam) || a.copy - b.copy);
    return Array.from(groups.values());
  }

  function renderHistory(keepSelection = false) {
    const { data, catalog } = latest;
    entries = groupAttempts(data, catalog);
    const tasks = entries.filter(entry => !entry.control && !entry.playground);
    const solved = tasks.filter(entry => entry.solved).length;
    const papers = entries.filter(entry => entry.control).length;
    byId("solved").textContent = solved;
    byId("started").textContent = tasks.length - solved;
    byId("checks").textContent = data.attempts.length - papers;
    byId("papers").textContent = papers;
    byId("totals").hidden = false;
    if (!entries.length) {
      clearSource();
      history.hidden = review.hidden = true;
      selected = null;
      works.replaceChildren();
      history.classList.remove("reading");
      return notice("Здесь появятся твои черновики и проверенные решения. Открой задачу и напиши первую программу.", false, true);
    }
    byId("notice").hidden = true;
    history.hidden = false;
    renderList(keepSelection);
  }

  async function load() {
    clearHistory();
    const current = generation;
    notice("Загружаю решения…");
    try {
      const [data, catalog] = await Promise.all([fetchData("/api/student/attempts"), fetchData("/api/problems"), sync.pull()]);
      if (current !== generation) return;
      latest = { data, catalog };
      renderHistory();
      recovery.show();
    } catch {
      if (current === generation) notice("Не удалось загрузить решения. Проверь подключение.", true);
    }
  }

  function matches(entry) {
    const term = search.value.toLowerCase().trim().replace(/^№\s*/, "");
    if (term && ![entry.title, entry.topic, entry.id].some(value => value?.toLowerCase().includes(term))) return false;
    switch (filter.value) {
      case "solved": return !entry.control && entry.solved;
      case "unfinished": return !entry.control && !entry.playground && !entry.solved;
      case "draft": return entry.drafts.length > 0;
      case "control": return entry.control;
      default: return true;
    }
  }

  function renderList(keepSelection = false) {
    const items = entries.filter(matches);
    const keep = keepSelection === true && selected && (!narrow.matches || history.classList.contains("reading"));
    const index = keep ? items.findIndex(entry => entry.id === selected.id) : -1;
    const top = works.scrollTop;
    works.replaceChildren();
    byId("no-matches").hidden = !!items.length;
    for (const entry of items) {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "work";
      row.innerHTML = '<span class="work-title"></span><span class="mark"></span><small></small>';
      row.querySelector(".work-title").textContent = entry.title;
      const last = entry.attempts[0];
      const mark = row.querySelector(".mark");
      mark.dataset.state = entry.solved ? "ok" : last ? "fail" : "draft";
      mark.textContent = entry.control ? last.passed + " / " + last.total :
        entry.solved ? "Решено" : last ? "В работе" : "Черновик";
      row.querySelector("small").textContent = entry.control || !last
        ? entry.topic : entry.topic + " · " + date.format(last.ts * 1000);
      if (!entry.control && last) {
        const n = entry.attempts.length;
        const label = { one: "попытка", few: "попытки", many: "попыток" }[plural.select(n)];
        row.querySelector("small").append(" · " + n + " " + label);
      }
      row.onclick = () => select(entry, row, true);
      works.append(row);
    }
    works.scrollTop = keep ? top : 0;
    if (index >= 0) select(items[index], works.children[index], false, version.value);
    else if (items.length && !narrow.matches) select(items[0], works.firstChild);
    else {
      clearSource();
      selected = null;
      history.classList.remove("reading");
      review.hidden = true;
    }
  }

  function select(entry, button, clicked, previous) {
    selected = entry;
    works.querySelector("[aria-current]")?.removeAttribute("aria-current");
    button.setAttribute("aria-current", "true");
    review.hidden = false;
    history.classList.add("reading");
    byId("task-name").textContent = entry.title;
    byId("topic").textContent = entry.topic;
    byId("open-task").hidden = !entry.available;
    if (entry.available) {
      byId("open-task").href = entry.playground ? "/playground" : "/#" + encodeURIComponent(entry.id);
      byId("open-task").firstChild.textContent = entry.playground ? "В песочницу " : "К задаче ";
    }
    byId("version-label").textContent = entry.control ? "Задание" : "Версия";
    version.replaceChildren();
    if (!entry.control) {
      entry.attempts.forEach((row, i) => {
        const label = (row.exam ? "Зачёт " : "") + "№" + (entry.attempts.length - i);
        const result = row.status === "ok" ? "Верно" : "Ошибка";
        const option = new Option(label + " · " + result + " · " + shortDate.format(row.ts * 1000), i);
        option.title = stamp(row);
        version.add(option);
      });
      for (const draft of entry.drafts) {
        version.add(new Option(draft.label, draft.key));
      }
      if (filter.value === "draft") version.selectedIndex = entry.attempts.length;
      if (previous && Array.from(version.options).some(option => option.value === previous)) version.value = previous;
    }
    if (clicked && narrow.matches) byId("task-name").focus();
    showVersion();
  }

  async function showVersion() {
    clearSource();
    const token = request;
    const entry = selected;
    if (!entry || locked) return;
    const row = entry.control ? entry.attempts[0] : entry.attempts[version.selectedIndex];
    const verdict = byId("verdict");
    const message = byId("code-message");
    const result = row && (row.passed + " из " + row.total);
    version.disabled = entry.control && !entry.programs;
    verdict.dataset.state = row?.status || "draft";
    verdict.textContent = !row ? (sync.confirmed(version.value) ? "В аккаунте" : "На устройстве") : entry.control ? "Балл · " + result :
      row.status === "syntax" ? "Ошибка синтаксиса" : "Тесты · " + result;
    message.textContent = "Загружаю код…";
    try {
      if (entry.control) {
        if (!entry.programs) {
          const data = await fetchData("/api/student/attempts/" + row.id);
          if (token !== request) return;
          entry.programs = data.programs;
        }
        if (!version.length) {
          entry.programs.forEach((program, i) => version.add(new Option(program.title, i)));
        }
        version.disabled = !version.length;
        source = entry.programs[version.selectedIndex]?.code || "";
      } else if (row) {
        const data = await fetchData("/api/student/attempts/" + row.id);
        if (token !== request) return;
        source = data.code;
      } else {
        source = sync.saved(version.value) || "";
      }
      if (!source) {
        message.textContent = row ? "В этой работе код не сохранился." : "Черновик удалён в другой вкладке.";
        return;
      }
      message.textContent = "";
      byId("program").hidden = false;
      if (window.CodeMirror) {
        reader ??= CodeMirror(byId("source"), {
          mode: "python", theme: "classroom", readOnly: true, lineNumbers: true, lineWrapping: true,
          tabSize: 4, screenReaderLabel: "Моя программа на Python",
        });
        reader.setValue(source);
        reader.clearHistory();
        reader.scrollTo(0, 0);
        reader.refresh();
      } else {
        byId("source").textContent = source;
      }
    } catch {
      if (token !== request) return;
      message.textContent = "Не удалось открыть код.";
      byId("retry").hidden = false;
    }
  }

  filter.onchange = search.oninput = renderList;
  version.onchange = byId("retry").onclick = showVersion;
  byId("reload").onclick = load;
  byId("copy").onclick = () => copyText(byId("copy"), source);
  byId("download").onclick = () => downloadPythonDraft(source, "solution.py");
  byId("back").onclick = () => {
    history.classList.remove("reading");
    works.querySelector("[aria-current]")?.focus();
  };
  narrow.addEventListener("change", () => {
    if (!narrow.matches && !selected) works.firstChild?.click();
    reader?.refresh();
  });
  window.addEventListener("accountreset", clearHistory);
  window.addEventListener("draftsynced", () => {
    if (latest && !locked && !selected?.control && !window.studentAccount.closing()) renderHistory(true);
  });
  window.addEventListener("pagehide", clearHistory);

  const checkAccess = watchPractice(data => {
    if (!data.practice || data.practice_assist !== true) return lock();
    if (locked) {
      locked = false;
      load();
    }
  }, () => "?assist=1");
  if (typeof BroadcastChannel === "function") {
    const channel = new BroadcastChannel("checker-assessment");
    channel.onmessage = event => {
      if (event.data !== session.student_id) return;
      lock();
      checkAccess();
    };
  }
  load();
})();
