// A classroom browser can forbid access entirely, or allow reads but reject
// writes. Keep failed edits in this tab, ahead of any older on-disk value.
function pageStorage(name) {
  const pending = new Map();
  function write(key, value) {
    try {
      if (value === null) window[name].removeItem(key);
      else window[name].setItem(key, value);
      pending.delete(key);
      return true;
    } catch {
      pending.set(key, value);
      return false;
    }
  }
  return {
    getItem(key) {
      if (pending.has(key)) return pending.get(key);
      try { return window[name].getItem(key); } catch { return null; }
    },
    setItem: (key, value) => write(key, String(value)),
    removeItem: key => write(key, null),
  };
}

const localCache = pageStorage("localStorage");
const sessionCache = pageStorage("sessionStorage");

// A retry in another tab can clear the shared marker even if this tab
// still has a failed localStorage write in its in-memory draft cache.
function sharedLogoutPending(key) {
  if (document.cookie.split(";").some(part => part.trim() === key + "=1")) return true;
  try { return window.localStorage.getItem(key) === "1"; } catch { return false; }
}

function watchSessionChanges(channel, check) {
  const visible = () => { if (!document.hidden) check(); };
  document.addEventListener("visibilitychange", visible);
  window.addEventListener("focus", visible);
  // Two browser windows can be visible together. Check local markers only.
  if (!channel && window.setInterval) window.setInterval(visible, 2000);
}

// Password changes and journal restores on another computer leave the local
// cookies unchanged. A failed connection is not proof of a revoked session.
function watchRemoteSession(url, currentKey, onExpired) {
  let pending = false;
  async function check() {
    const key = currentKey();
    if (!key || pending || document.hidden) return;
    pending = true;
    try {
      const response = await fetch(url, { cache: "no-store", signal: window.AbortSignal?.timeout?.(8000) });
      if (!response.ok) return;
      const data = await response.json();
      if (currentKey() !== key) return;
      if (data?.ok === false || (data?.ok === true && data.student_id && data.student_id !== key)) onExpired();
    } catch {
      // Keep local work available while offline. Retry on reconnect or return.
    } finally {
      pending = false;
    }
  }
  document.addEventListener("visibilitychange", check);
  window.addEventListener("focus", check);
  window.addEventListener("online", check);
  // Spread requests from an entire classroom. Hidden or signed-out tabs skip them.
  window.setInterval?.(check, 45000 + Math.floor(Math.random() * 15000));
}

// Only the server decides access. Other tabs can request a fresh check.
function watchPractice(update, withAssist = () => false) {
  let generation = 0;
  async function check() {
    if (document.hidden || window.studentAccount?.closing?.()) return;
    const request = ++generation;
    let data;
    try {
      const response = await fetch(withAssist() ? "/api/site?assist=1" : "/api/site", {
        cache: "no-store", signal: window.AbortSignal?.timeout?.(6000),
      });
      data = response.ok && await response.json();
    } catch { return false; }
    if (request !== generation || window.studentAccount?.closing?.()) return;
    if (typeof data?.practice !== "boolean") return false;
    update(data);
    return true;
  }
  if (typeof BroadcastChannel === "function") {
    const channel = new BroadcastChannel("checker-practice");
    channel.onmessage = check;
  }
  document.addEventListener("visibilitychange", check);
  window.addEventListener("focus", check);
  window.addEventListener("online", check);
  window.addEventListener("pageshow", check);
  window.setInterval?.(check, 7000 + Math.floor(Math.random() * 3000));
  return check;
}

function watchPracticePage(editor, update, withAssist) {
  const main = document.getElementById("main");
  const notice = document.createElement("section");
  notice.className = "panel login-panel practice-notice";
  notice.hidden = true;
  notice.innerHTML = `<h2 tabindex="-1">Тренировка приостановлена</h2>
    <p>Сейчас открыта только контрольная. Код останется в редакторе, пока вкладка открыта и ты не сменишь аккаунт.</p>
    <div class="practice-actions">
      <a class="primary" href="/control" target="_blank" rel="noopener">К контрольной <span aria-hidden="true">↗</span><span class="sr-only">в новой вкладке</span></a>
      <button class="ghost-link" type="button">Проверить доступ</button>
    </div>
    <p class="muted" role="status"></p>`;
  main.before(notice);
  const status = notice.querySelector('[role="status"]');
  const retry = notice.querySelector("button");
  const check = watchPractice(data => {
    const changed = data.practice !== notice.hidden;
    if (changed) {
      const moveFocus = !data.practice && !document.querySelector("dialog[open]");
      editor?.setOption("readOnly", !data.practice);
      main.hidden = !data.practice;
      document.body.classList.toggle("practice-paused", !data.practice);
      notice.hidden = data.practice;
      if (!data.practice && !window.studentAccount?.loggedIn()) {
        notice.querySelector("p").textContent = "Сейчас открыта только контрольная. Гостевой код останется здесь до закрытия вкладки или входа в аккаунт.";
      }
      status.textContent = "";
      if (moveFocus) notice.querySelector("h2").focus();
      if (data.practice) editor?.refresh();
    }
    update(data, changed);
  }, withAssist);
  retry.onclick = async () => {
    retry.disabled = true;
    status.textContent = "Проверяю доступ…";
    const ok = await check();
    retry.disabled = false;
    status.textContent = ok === false ? "Не удалось связаться с сервером. Попробуй ещё раз." : "Тренировка пока закрыта.";
  };
  return check;
}

// A draft can be open in two editors. Compare with the last version this
// editor actually saw, including on browsers that delay storage events.
function studentDrafts(warning, replaceCode) {
  const pending = new Map();
  const notice = document.createElement("div");
  notice.className = "banner warn draft-choice";
  notice.hidden = true;
  notice.setAttribute("role", "status");
  notice.innerHTML = `<p>В другой вкладке сохранён другой код. Эта версия пока только здесь.</p>
    <button type="button" class="ghost-link" data-use-draft>Открыть сохранённое</button>
    <button type="button" class="ghost-link" data-keep-draft>Сохранить мою версию</button>`;
  warning.after(notice);
  let active;

  // Only edits that could not be committed to the shared draft belong here.
  // The key already includes the account, workspace and task (or playground).
  const recoveryKey = key => "unsaved:" + key;
  const validCode = value => value === null || typeof value === "string";
  function recover(key) {
    if (pending.has(key)) return pending.get(key);
    const raw = sessionCache.getItem(recoveryKey(key));
    if (raw === null) return;
    try {
      const { base, value } = JSON.parse(raw);
      if (validCode(base) && validCode(value)) {
        const draft = { key, base, value, backedUp: true };
        pending.set(key, draft);
        return draft;
      }
    } catch { /* A damaged copy must not hide a readable shared draft. */ }
    sessionCache.removeItem(recoveryKey(key));
  }
  function remember() {
    const { key, base, value } = active;
    pending.set(key, active);
    active.backedUp = sessionCache.setItem(recoveryKey(key), JSON.stringify({ base, value }));
    // A full store may still contain an older version of this edit.
    if (!active.backedUp) sessionCache.removeItem(recoveryKey(key));
  }
  function resolved() {
    if (pending.delete(active.key)) sessionCache.removeItem(recoveryKey(active.key));
  }

  function stored(key) {
    try { return window.localStorage.getItem(key); } catch { return undefined; }
  }
  function refresh() {
    const disk = active && stored(active.key);
    if (active && disk !== undefined && disk === active.value) {
      active.base = disk;
      resolved();
    }
    notice.hidden = !active || disk === undefined || disk === active.base;
    warning.hidden = !active || !notice.hidden || !pending.has(active.key);
    if (!notice.hidden) {
      notice.querySelector("p").textContent = pending.has(active.key) && !active.backedUp
        ? "В другой вкладке сохранён другой код. Скопируй свою версию до обновления страницы."
        : "В другой вкладке сохранён другой код. Выбери версию перед закрытием вкладки.";
    }
    if (!warning.hidden) {
      warning.textContent = active.backedUp
        ? "Код сохранён только в этой вкладке. Скопируй его перед закрытием."
        : "Не удалось сохранить код. Скопируй его перед обновлением или закрытием страницы.";
    }
    return disk;
  }
  function write(force) {
    const disk = refresh();
    if (disk === active.value) return;
    if (disk !== undefined && (notice.hidden || force)) {
      try {
        if (active.value === null) window.localStorage.removeItem(active.key);
        else window.localStorage.setItem(active.key, active.value);
        active.base = active.value;
        resolved();
        refresh();
        return;
      } catch { /* Quota or restricted storage. Keep the edit in this tab. */ }
    }
    remember();
    refresh();
  }
  notice.querySelector("[data-use-draft]").onclick = () => {
    if (!active) return;
    const disk = refresh();
    if (disk === undefined) return;
    resolved();
    active.value = active.base = disk;
    refresh();
    replaceCode(disk);
  };
  notice.querySelector("[data-keep-draft]").onclick = () => {
    if (!active || !confirm("Заменить код из другой вкладки текстом из этого редактора?")) return;
    write(true);
  };
  window.addEventListener("storage", event => {
    if (active && (!event.key || event.key === active.key)) refresh();
  });
  return {
    open(key, editedWhileLoading) {
      const base = stored(key) ?? null;
      active = recover(key) || { key, base, value: base };
      if (editedWhileLoading !== undefined) {
        active.base = null;
        active.value = editedWhileLoading;
        write(false);
      }
      refresh();
      return active.value;
    },
    close() {
      active = null;
      refresh();
    },
    read(key) {
      const draft = recover(key);
      return draft ? draft.value : stored(key);
    },
    save(key, value) {
      if (active?.key !== key || value === active.value) return;
      active.value = value;
      write(false);
    },
    current(key) {
      if (active?.key !== key) return false;
      const disk = refresh();
      return disk === undefined || disk === active.value;
    },
  };
}
