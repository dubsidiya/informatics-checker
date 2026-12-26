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

  function prepare(owner, rows, aliases, saved) {
    const prefix = "student:" + owner + ":";
    return rows.map(({ suffix, code }) => {
      const { id, exam } = describe(suffix);
      const name = aliases.has(id) && !exam ? "practice:draft:" + aliases.get(id) : suffix;
      const local = saved(prefix + name);
      return { key: suffix, code, copy_only: !!exam || (local !== null && local !== code) };
    });
  }

  async function save(session, rows, aliases, active) {
    const sync = window.accountDrafts;
    await sync.flush();
    if (!active() || window.studentAccount.closing()) return;
    const drafts = prepare(session.student_id, rows, aliases, sync.saved);
    const response = await fetch("/api/student/drafts/recover", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": session.csrf },
      body: JSON.stringify({ student_id: session.student_id, drafts }),
      signal: window.AbortSignal?.timeout?.(30000),
    });
    if (!response.ok) throw Error(String(response.status));
    const data = await response.json();
    if (!active() || window.studentAccount.closing()) return;
    const { added, copies, same } = data;
    if (data.student_id !== session.student_id || data.drafts_recovered !== true ||
        ![added, copies, same].every(n => Number.isSafeInteger(n) && n >= 0) ||
        added + copies + same !== rows.length) throw Error("receipt");
    session.drafts_recovered = true;
    const loaded = await sync.pull();
    if (!active() || window.studentAccount.closing()) return;
    return "В редакторе — " + added + ". Отдельных версий — " + copies + ". Уже были — " + same + "." +
      (loaded ? "" : " Всё сохранено в аккаунте. Обнови страницу, чтобы увидеть черновики.");
  }

  function failure(error) {
    if (error.message === "413") return "Не хватает места в аккаунте для всех черновиков. Исходные записи сохранены.";
    if (error.message === "403" || error.message === "401") return "Перенос недоступен. Проверь вход и дождись окончания зачёта или контрольной.";
    return "Не удалось подтвердить перенос. Проверь подключение и повтори попытку. Старые черновики сохранены.";
  }

  const nonce = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), x => x.toString(16).padStart(2, "0")).join("");
  return { maxBytes, describe, parse, prepare, save, failure, nonce };
})();

function offerDraftRecovery(session, aliases) {
  const secure = "https://77.90.25.82";
  const legacy = "http://77.90.25.82";
  const later = "draft-recovery-later:" + session.student_id;
  if (location.origin !== secure || !session.csrf || session.drafts_recovered || sessionCache.getItem(later)) return;
  const el = id => document.getElementById(id);
  const panel = el("draft-offer");
  const button = el("offer-transfer");
  const dismiss = el("offer-later");
  const message = el("offer-message");
  const help = el("offer-help");
  let stop;
  panel.hidden = false;
  function hide() {
    stop?.();
    panel.hidden = true;
  }
  window.addEventListener("pagehide", hide);
  window.addEventListener("accountreset", hide);
  window.addEventListener("draftsrecovered", () => {
    // Another device may have completed the transfer since sign-in.
    if (!session.drafts_recovered) hide();
  });
  dismiss.onclick = () => {
    sessionCache.setItem(later, "1");
    hide();
  };
  function retry(text) {
    message.textContent = text;
    help.hidden = false;
    button.textContent = "Повторить поиск";
    button.disabled = dismiss.disabled = false;
    dismiss.textContent = "Не сейчас";
  }
  const active = () => !panel.hidden && !panel.classList.contains("hidden") && !window.studentAccount.closing();
  button.onclick = () => {
    if (!active() || button.disabled || session.drafts_recovered) return;
    const id = DraftImport.nonce();
    // Open synchronously on the click. Disown the opener before navigation
    // and keep the handle only on the HTTPS side to verify the sender.
    const child = window.open("about:blank", "_blank");
    if (!child) return retry("Браузер не открыл вкладку для поиска. Попробуй ещё раз или выбери файл прогресса.");
    button.disabled = true;
    help.hidden = true;
    dismiss.textContent = "Отменить";
    message.textContent = "Ищу старые черновики в этом браузере…";
    let timer, timeout;
    stop = () => {
      clearInterval(timer);
      clearTimeout(timeout);
      window.removeEventListener("message", receive);
      stop = null;
      child.close();
    };
    async function receive(event) {
      if (event.origin !== legacy || event.source !== child || event.data?.id !== id || !event.data.result) return;
      stop();
      if (panel.hidden) return;
      const data = event.data.result;
      if (data.error) return retry("Браузер не дал прочитать старые записи. Используй файл прогресса.");
      const rows = data.empty ? [] : DraftImport.parse(data, session, false);
      if (!rows) return retry("Не удалось подтвердить, что это твои черновики. Проверь аккаунт.");
      if (!rows.length) return retry("Здесь нет твоих старых черновиков. Попробуй на устройстве и в браузере, где ты писал код.");
      dismiss.disabled = true;
      dismiss.textContent = "Не сейчас";
      message.textContent = "Сохраняю черновики в аккаунте…";
      try {
        const receipt = await DraftImport.save(session, rows, aliases, () => !panel.hidden);
        if (!receipt) return;
        el("offer-title").textContent = "Черновики сохранены в аккаунте";
        message.textContent = receipt;
        button.hidden = true;
        dismiss.disabled = false;
        dismiss.textContent = "Закрыть";
        help.href = "/profile";
        help.textContent = "Посмотреть в кабинете";
        help.hidden = false;
      } catch (error) {
        if (!panel.hidden) retry(DraftImport.failure(error));
      }
    }
    function check() {
      if (child.closed) {
        stop();
        return retry("Вкладка закрыта. Можно повторить поиск или выбрать файл прогресса.");
      }
      try {
        if (child.location.origin === secure) {
          message.textContent = "Браузер сразу открыл HTTPS. Следуй подсказке в новой вкладке или выбери файл прогресса.";
          help.hidden = false;
        }
      } catch {
        // Only this exact HTTP origin can receive the partial, non-login identifier.
        child.postMessage({ id, selector: session.student_id.slice(-16) }, legacy);
      }
    }
    window.addEventListener("message", receive);
    timer = setInterval(check, 350);
    timeout = setTimeout(() => {
      stop();
      retry("Время поиска истекло. Попробуй ещё раз.");
    }, 180000);
    try {
      child.opener = null;
      child.location.replace(legacy + "/static/draft-transfer.html#quick-" + id);
    } catch {
      stop();
      retry("Не удалось открыть старую страницу. Попробуй выбрать файл прогресса.");
    }
  };
}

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
    const id = DraftImport.nonce();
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
      const receipt = await DraftImport.save(session, rows, aliases, () => current === generation && !panel.hidden);
      if (!receipt) return;
      reset();
      status.textContent = receipt;
      refresh();
    } catch (error) {
      if (current === generation) status.textContent = DraftImport.failure(error);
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
