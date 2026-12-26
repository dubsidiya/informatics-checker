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
function watchPractice(update, siteQuery = () => "") {
  let generation = 0;
  async function check() {
    if (document.hidden || window.studentAccount?.closing?.()) return;
    const request = ++generation;
    let data;
    try {
      const response = await fetch("/api/site" + siteQuery(), {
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

function watchPracticePage(editor, update, siteQuery) {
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
  }, siteQuery);
  retry.onclick = async () => {
    retry.disabled = true;
    status.textContent = "Проверяю доступ…";
    const ok = await check();
    retry.disabled = false;
    status.textContent = ok === false ? "Не удалось связаться с сервером. Попробуй ещё раз." : "Тренировка пока закрыта.";
  };
  return check;
}

async function copyClassroomText(button, value) {
  let copied = false;
  try {
    await navigator.clipboard.writeText(value);
    copied = true;
  } catch {
    // Plain HTTP on a classroom network can lack the Clipboard API.
    const temp = document.createElement("textarea");
    temp.className = "sr-only";
    temp.value = value;
    temp.readOnly = true;
    button.after(temp);
    temp.focus({ preventScroll: true });
    temp.select();
    try { copied = document.execCommand("copy"); } catch { /* use manual selection */ }
    temp.remove();
    button.focus({ preventScroll: true });
  }
  return copied;
}

async function copyText(button, value, message = "Скопировано") {
  const copied = await copyClassroomText(button, value);
  const status = document.getElementById("copy-status");
  status.textContent = copied ? message : "Не удалось скопировать. Выдели текст вручную.";
  clearTimeout(copyTimer);
  copyTimer = setTimeout(() => { status.textContent = ""; }, 2000);
  return copied;
}

let copyTimer;

function downloadPythonDraft(code, filename = "draft.py") {
  const link = document.createElement("a");
  const url = URL.createObjectURL(new Blob([code], { type: "text/plain;charset=utf-8" }));
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// A draft can be open in two editors. Compare with the last version this
// editor actually saw, including on browsers that delay storage events.
function studentDrafts(warning, replaceCode) {
  const account = window.accountDrafts;
  const pending = new Map();
  const notice = document.createElement("div");
  notice.className = "banner warn draft-choice";
  notice.hidden = true;
  const download = '<button type="button" class="ghost-link" data-download-draft>Скачать мой код</button>';
  notice.innerHTML = `<p role="status"></p>
    <details><summary>Сохранённый код</summary><pre tabindex="0" aria-label="Сохранённый код"></pre></details>
    <button type="button" class="ghost-link" data-use-draft>Открыть сохранённое</button>
    <button type="button" class="ghost-link" data-keep-draft>Сохранить мою версию</button>
    ${download}`;
  warning.innerHTML = `<p></p><button type="button" class="ghost-link" data-retry-draft>Повторить сохранение</button>
    ${download}`;
  warning.after(notice);
  const preview = notice.querySelector("details");
  const savedCode = notice.querySelector("pre");
  let active, shown;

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
    if (account) return account.saved(key);
    try { return window.localStorage.getItem(key); } catch { return undefined; }
  }
  function showMessage(box, message) {
    const text = box.querySelector("p");
    if (text.textContent !== message) text.textContent = message;
    box.querySelector("[data-download-draft]").hidden = !active.value;
  }
  function renderPreview() {
    const text = !preview.open || shown === undefined ? "" : shown === null
      ? "Вернули заготовку." : shown || "Редактор пуст.";
    if (savedCode.textContent !== text) savedCode.textContent = text;
  }
  preview.ontoggle = renderPreview;
  function refresh() {
    const disk = active && stored(active.key);
    if (active && disk !== undefined && disk === active.value) {
      active.base = disk;
      resolved();
    }
    notice.hidden = !active || disk === undefined || disk === active.base;
    warning.hidden = !active || !notice.hidden || !pending.has(active.key);
    shown = notice.hidden ? undefined : disk;
    if (notice.hidden) preview.open = false;
    else {
      showMessage(notice, pending.has(active.key) && !active.backedUp
        ? "Сохранённый код отличается. Выбери версию до обновления страницы."
        : "Код различается. Выбери версию до закрытия вкладки.");
    }
    renderPreview();
    if (!warning.hidden) {
      showMessage(warning, active.backedUp
        ? "Черновик доступен только в этой вкладке. Повтори сохранение перед закрытием."
        : "Не удалось сохранить код. Скопируй его перед обновлением или закрытием страницы.");
    }
    return disk;
  }
  function write(confirmed) {
    const disk = refresh();
    if (disk === active.value) return;
    if (disk !== undefined && (confirmed === undefined ? notice.hidden : confirmed === disk)) {
      try {
        if (active.value === null) window.localStorage.removeItem(active.key);
        else window.localStorage.setItem(active.key, active.value);
        account?.change(active.key, active.value);
        active.base = active.value;
        resolved();
        refresh();
        return;
      } catch {
        account?.change(active.key, active.value, false);
      }
    }
    remember();
    refresh();
    if (!notice.hidden && confirmed !== undefined) {
      showMessage(notice, confirmed !== disk
        ? "Сохранённая версия снова изменилась. Сверь её перед заменой."
        : "Не удалось заменить сохранённую версию. Попробуй ещё раз.");
    }
  }
  warning.querySelector("[data-retry-draft]").onclick = () => { if (active) write(); };
  for (const box of [notice, warning]) {
    box.querySelector("[data-download-draft]").onclick = () => {
      if (!active?.value || box.hidden) return;
      downloadPythonDraft(active.value);
    };
  }
  notice.querySelector("[data-use-draft]").onclick = () => {
    if (!active) return;
    const expected = shown;
    const disk = refresh();
    if (disk === undefined) return;
    if (expected !== disk) {
      if (!notice.hidden) showMessage(notice, "Код в другой вкладке снова изменился. Проверь его перед открытием.");
      return;
    }
    resolved();
    active.value = active.base = disk;
    refresh();
    replaceCode(disk);
  };
  notice.querySelector("[data-keep-draft]").onclick = () => {
    const confirmed = shown;
    if (!active || confirmed === undefined || !confirm("Заменить сохранённый код текстом из этого редактора?")) return;
    write(confirmed);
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
        write();
      }
      account?.open(key, (previous, next, conflict) => {
        if (active?.key !== key) return;
        if (!conflict && previous !== next && active.value === previous && active.base === previous && !pending.has(key)) {
          active.value = active.base = next;
          replaceCode(next);
        } else if (conflict && active.value !== next) {
          remember();
        }
        refresh();
      });
      refresh();
      return active.value;
    },
    close() {
      account?.close();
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
      write();
    },
    current(key) {
      if (active?.key !== key) return false;
      const disk = refresh();
      return disk === undefined || disk === active.value;
    },
  };
}
