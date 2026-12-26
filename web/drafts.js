// Treat both the legacy origin and a user-selected file as untrusted data.
// Only these suffixes ever enter the signed-in student's workspace.
const DraftImport = (() => {
  const task = /^(practice|exam:[1-9]\d{0,15}):draft:([a-zA-Z0-9_-]{1,128})$/;
  const maxBytes = 16 * 1024 * 1024;
  function describe(suffix) {
    const saved = /^recovered:([1-9]\d*):/.exec(suffix);
    const raw = suffix.slice(saved?.[0].length || 0);
    const copy = saved ? Number(saved[1]) : 0;
    if (raw === "playground") return { id: null, copy };
    const match = task.exec(raw);
    if (!match) return;
    return { id: match[2], exam: match[1].split(":")[1], copy };
  }

  function parse(data, session, fromFile) {
    let drafts;
    if (fromFile) {
      // Old "Скачать мой прогресс" exports contain a display name only.
      if (data?.format !== "informatics-checker-progress") return;
      if (data.student_id !== undefined ? data.student_id !== session.student_id : data.student !== session.student) return;
      if (!data.drafts || typeof data.drafts !== "object" || Array.isArray(data.drafts)) return;
      drafts = Object.entries(data.drafts).map(([id, code]) => ["practice:draft:" + id, code]);
    } else {
      if (data?.owner !== session.student_id) return;
      drafts = data.drafts;
    }
    if (!Array.isArray(drafts) || drafts.length > 10000) return;
    let size = 0;
    const rows = [];
    const seen = new Set();
    for (const pair of drafts) {
      if (!Array.isArray(pair) || pair.length !== 2) return;
      const [suffix, code] = pair;
      if (typeof suffix !== "string" || typeof code !== "string" ||
          suffix.startsWith("recovered:") || !describe(suffix) || seen.has(suffix)) return;
      seen.add(suffix);
      size += suffix.length + code.length;
      if (size > maxBytes) return;
      if (code.trim()) rows.push({ suffix, code });
    }
    return rows;
  }

  function save(disk, owner, rows, aliases, onSaved) {
    const prefix = "student:" + owner + ":";
    const result = { added: 0, copies: 0, same: 0, failed: 0 };
    for (const { suffix, code } of rows) {
      try {
        const { id, exam } = describe(suffix);
        const name = aliases.has(id) && !exam ? "practice:draft:" + aliases.get(id) : suffix;
        // Never restore assessment state. Keep exam work as read-only history.
        let key = prefix + name;
        let copy = 0;
        let current = disk.getItem(key);
        while (current !== code && (current !== null || (exam && !copy))) {
          key = prefix + "recovered:" + (++copy) + ":" + name;
          current = disk.getItem(key);
        }
        if (current === code) {
          result.same++;
          continue;
        }
        disk.setItem(key, code);
        if (disk.getItem(key) !== code) result.failed++;
        else {
          onSaved?.(key);
          if (copy) result.copies++;
          else result.added++;
        }
      } catch {
        result.failed++;
      }
    }
    return result;
  }

  return { maxBytes, describe, parse, save };
})();

function draftRecovery(session, revalidate, refresh) {
  const el = id => document.getElementById(id);
  const panel = el("recover");
  const status = el("recover-status");
  const apply = el("recover-save");
  const file = el("recover-file");
  const lookup = el("recover-browser");
  let generation = 0, channel, timeout, rows;

  function reset() {
    generation++;
    channel?.close();
    clearTimeout(timeout);
    rows = null;
    file.value = status.textContent = "";
    apply.hidden = true;
    apply.disabled = false;
  }
  function stage(data, fromFile) {
    rows = DraftImport.parse(data, session, fromFile);
    apply.hidden = !rows?.length;
    status.textContent = !rows ? "Копия не подходит. Проверь файл и аккаунт ученика."
      : !rows.length ? "Черновиков не найдено. Проверь прежний браузер и аккаунт или выбери файл прогресса."
      : "Найдено черновиков — " + rows.length + ". Существующие версии останутся на месте. Проверь код перед запуском.";
  }

  lookup.hidden = location.origin !== "https://77.90.25.82" || typeof BroadcastChannel !== "function";
  lookup.onclick = () => {
    reset();
    const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), x => x.toString(16).padStart(2, "0")).join("");
    const current = generation;
    channel = new BroadcastChannel("checker-transfer-" + id);
    status.textContent = "В новой вкладке нажми «Передать в кабинет». Если она не открылась, выбери файл прогресса.";
    timeout = setTimeout(() => {
      reset();
      status.textContent = "Время поиска истекло. Попробуй ещё раз.";
    }, 180000);
    channel.onmessage = ({ data }) => {
      if (current !== generation || panel.hidden) return;
      if (data === "ready") {
        // Only a partial, non-login identifier goes to the old origin.
        channel.postMessage({ selector: session.student_id.slice(-16) });
        return;
      }
      channel.postMessage("received");
      reset();
      if (data?.empty) status.textContent = "Здесь нет старых черновиков твоего аккаунта. Проверь прежнее устройство или выбери файл прогресса.";
      else if (data?.error) status.textContent = "Старое хранилище недоступно. Используй файл прогресса.";
      else stage(data, false);
    };
    window.open("http://77.90.25.82/static/draft-transfer.html#" + id, "_blank", "noopener,noreferrer");
  };
  el("recover-select").onclick = () => file.click();
  file.onchange = async () => {
    const selected = file.files[0];
    if (!selected) return;
    reset();
    const current = generation;
    if (selected.size > DraftImport.maxBytes) {
      status.textContent = "Выбери файл прогресса размером до 16 МБ.";
      return;
    }
    try {
      const data = JSON.parse(await selected.text());
      if (current === generation) stage(data, true);
    } catch {
      if (current === generation) status.textContent = "Не удалось прочитать файл. Выбери progress-….json.";
    }
  };
  apply.onclick = async () => {
    if (!rows?.length || apply.disabled || panel.hidden) return;
    const current = generation;
    apply.disabled = true;
    try {
      const aliases = await revalidate();
      if (current !== generation || panel.hidden || !aliases || window.studentAccount.closing()) return;
      const { added, copies, same, failed } = DraftImport.save(
        window.localStorage, session.student_id, rows, aliases, window.accountDrafts?.imported,
      );
      if (!failed) reset();
      status.textContent = "В редакторе — " + added + ". Отдельных версий — " + copies + ". Уже были — " + same + "." +
        (copies ? " Для сравнения открой задачу ниже и выбери «Версия»." : "") +
        (failed ? " Не удалось сохранить — " + failed + ". Проверь свободное место и повтори. Исходные данные сохранены." : "");
      refresh();
    } catch {
      if (current === generation) status.textContent = "Не удалось завершить перенос. Проверь подключение и доступ к хранилищу браузера.";
    } finally {
      if (current === generation) apply.disabled = false;
    }
  };
  return {
    show() {
      panel.hidden = false;
      if (location.hash === "#recover") panel.open = true;
    },
    hide() {
      reset();
      panel.hidden = true;
    },
  };
}
