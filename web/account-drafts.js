// One outbox per signed-in page. The draft itself stays in the existing local
// workspace. "!" marks edits still owed to the server, including a reset.
window.accountDrafts = (() => {
  const url = "/api/student/drafts";
  const status = document.getElementById("draft-sync");
  const profile = !!document.getElementById("recover");
  const jobs = new Map();
  const fallback = new Map();
  const reads = new Map();
  const retries = new Map();
  const marker = key => "account-revision:" + key;
  let owner, prefix, csrf, active, stopped = false, exiting = false, scanning = false, rescan = false;
  const valid = key => typeof key === "string" && key.startsWith(prefix) &&
    /^(?:recovered:[1-9]\d{0,5}:)?(?:playground|(?:practice|exam:[1-9]\d{0,15}):draft:[a-zA-Z0-9_-]{1,128})$/.test(key.slice(prefix.length));
  const usable = () => owner && (!stopped || exiting);
  function note(key, message, warn = false) {
    if (!status || stopped || (!profile && key && key !== active?.key)) return;
    if (profile && !warn) {
      if ([...jobs.values()].some(job => job.failures)) {
        message = "Часть черновиков ещё не отправлена. Проверь подключение и доступ к аккаунту.";
        warn = true;
      } else message = jobs.size || retries.size || scanning ? "Сохраняю черновики в аккаунте…" : "Черновики синхронизированы";
    }
    if (status.textContent !== message) status.textContent = message;
    status.hidden = !message;
    status.classList.toggle("warn", warn);
  }
  function disk(key) {
    try { return window.localStorage.getItem(key); } catch { return null; }
  }
  function saved(key) {
    return fallback.has(key) ? fallback.get(key).code : disk(key);
  }
  function revision(key) {
    return fallback.get(key)?.revision ?? disk(marker(key));
  }
  function set(key, value) {
    try {
      if (value === null) window.localStorage.removeItem(key);
      else window.localStorage.setItem(key, value);
      return true;
    } catch { return false; }
  }
  function remember(key, value, revision) {
    if (set(key, value) && set(marker(key), revision)) {
      fallback.delete(key);
    } else {
      fallback.set(key, { code: value, revision });
    }
  }
  function isDraft(item) {
    return item && valid(prefix + item.key) && /^[a-f0-9]{24}$/.test(item.revision) &&
      (typeof item.code === "string" || item.code === null);
  }
  const offline = "Нет связи с аккаунтом. Повторю сохранение автоматически.";
  function schedule(job, delay) {
    clearTimeout(job.timer);
    job.timer = setTimeout(() => send(job), delay);
  }
  function change(key, code, stored = true, delay = 650) {
    if (!usable() || !valid(key)) return;
    clearTimeout(retries.get(key));
    retries.delete(key);
    reads.delete(key);
    const job = jobs.get(key) || { key, since: Date.now(), failures: 0 };
    if (!job.sending) job.base = (revision(key) || "").replace(/^!/, "");
    job.code = code;
    job.stored = stored;
    job.serial = (job.serial || 0) + 1;
    jobs.set(key, job);
    if (stored) {
      fallback.delete(key);
      if (disk(marker(key)) !== "!" + job.base) set(marker(key), "!" + job.base);
    }
    note(key, "Сохраняю в аккаунте…");
    schedule(job, Math.min(delay, Math.max(0, job.since + 3000 - Date.now())));
  }

  // A dirty marker can belong to a live writer in another tab. Don't send
  // its intermediate keystrokes on our pagehide or when switching tasks.
  function resume(key) {
    if (retries.has(key) || jobs.has(key)) return;
    note(key, "Сверяю изменения…");
    const code = disk(key);
    retries.set(key, setTimeout(() => {
      retries.delete(key);
      if (stopped || jobs.has(key)) return;
      if (disk(marker(key))?.startsWith("!")) {
        if (code !== disk(key)) return resume(key);
        change(key, code, true, 0);
      } else if (active?.key === key) pull(key);
    }, 3500));
  }

  async function push(job, leaving) {
    const { key, code, base, serial, stored } = job;
    const body = JSON.stringify({ student_id: owner, key: key.slice(prefix.length), code, revision: base });
    try {
      const response = await fetch(url, {
        method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body, keepalive: new Blob([body]).size < 60000,
        signal: window.AbortSignal?.timeout?.(leaving ? 5500 : 7500),
      });
      if (!usable()) return;
      if (response.status !== 409 && !response.ok) {
        const error = Error("save");
        error.status = response.status;
        throw error;
      }
      const data = await response.json();
      if (!usable() || data.student_id !== owner || !isDraft(data.draft) || prefix + data.draft.key !== key ||
          (response.ok && data.draft.code !== code)) throw Error("unconfirmed");
      const remote = data.draft;
      job.failures = 0;
      if (serial !== job.serial) {
        // Only our own acknowledgement advances the next edit's base.
        if (response.ok) {
          job.base = remote.revision;
          if (job.stored && disk(key) === job.code) set(marker(key), "!" + job.base);
        }
        job.since = Date.now();
        schedule(job, 0);
        return;
      }
      if (response.status === 409 && code !== null &&
          (!isDraft(data.copy) || data.copy.code !== code || !data.copy.key.startsWith("recovered:"))) {
        throw Error("unconfirmed copy");
      }
      jobs.delete(key);
      if (stored && disk(key) !== code) return; // A sibling tab has moved on.
      if (response.status === 409) {
        if (code !== null) {
          const copy = prefix + data.copy.key;
          if (saved(copy) === null || saved(copy) === code) remember(copy, code, data.copy.revision);
        }
        remember(key, remote.code, remote.revision);
        if (active?.key === key) active.receive(code, remote.code, true);
        note(key, "Версии различаются. Выбери, с какой продолжить.", true);
      } else {
        if (!stored || !set(marker(key), remote.revision)) {
          fallback.set(key, { code, revision: remote.revision });
          if (active?.key === key) active.receive(code, code, false);
        }
        note(key, "Сохранено в аккаунте");
      }
      if (!scanning) window.dispatchEvent(new Event("draftsynced"));
      if (job.resumeScan) scan();
    } catch (error) {
      if (!usable()) return;
      job.failures++;
      job.error = error.status;
      const blocked = [400, 401, 403, 413].includes(error.status);
      const message = error.status === 413 ? "Недостаточно места в аккаунте. Сохрани код файлом."
        : blocked ? "Синхронизация приостановлена. Проверь вход и доступ к задаче." : offline;
      note(key, message, true);
      if (!blocked && !exiting) schedule(job, error.status === 429 ? 61000 : Math.min(60000, 1500 * 2 ** Math.min(job.failures, 5)));
    }
  }
  function send(job, leaving = false) {
    if (!usable() || jobs.get(job.key) !== job) return;
    clearTimeout(job.timer);
    if (job.sending) return job.sending;
    if (job.stored && disk(job.key) !== job.code) {
      jobs.delete(job.key);
      return;
    }
    job.sending = push(job, leaving).finally(() => { job.sending = null; });
    return job.sending;
  }
  function merge(item) {
    const key = prefix + item.key;
    if (jobs.has(key)) return;
    const local = saved(key);
    const stamp = revision(key);
    if (local === item.code) {
      if (fallback.has(key) || !set(marker(key), item.revision)) fallback.set(key, item);
    } else if (stamp?.startsWith("!")) {
      resume(key);
      return;
    } else if (!stamp && local !== null && !fallback.has(key)) {
      // Unversioned drafts from before account sync must never replace a newer device.
      change(key, local, true, 0);
      return;
    } else {
      remember(key, item.code, item.revision);
      if (active?.key === key) active.receive(local, item.code, false);
    }
    note(key, "Сохранено в аккаунте");
  }
  async function pull(key) {
    if (!usable() || exiting || (key && (!valid(key) || jobs.has(key)))) return;
    const request = {};
    reads.set(key, request);
    const before = key && revision(key);
    const known = new Map();
    if (!key) {
      try {
        for (const name of Object.keys(localStorage)) {
          if (name.startsWith(marker(prefix))) known.set(name, disk(name));
        }
      } catch { /* In-memory only. */ }
    }
    try {
      const response = await fetch(url + (key ? "?key=" + encodeURIComponent(key.slice(prefix.length)) : ""), {
        cache: "no-store", signal: window.AbortSignal?.timeout?.(7000),
      });
      if (!response.ok) throw Error("read");
      const data = await response.json();
      if (stopped || reads.get(key) !== request || (key && (jobs.has(key) || revision(key) !== before))) return;
      if (data.student_id !== owner || !Array.isArray(data.drafts) ||
          data.drafts.some(item => !isDraft(item) || (key && prefix + item.key !== key))) throw Error("read");
      if (data.drafts_recovered) window.dispatchEvent(new Event("draftsrecovered"));
      for (const item of data.drafts) {
        const name = marker(prefix + item.key);
        if (key || (known.get(name) ?? null) === disk(name)) merge(item);
      }
      if (!key && profile) scan();
      if (key && !data.drafts.length) {
        const value = saved(key);
        if (before?.startsWith("!")) resume(key);
        else if (value !== null) change(key, value, true, 0);
        else note(key, "Автосохранение в аккаунте");
      }
      return true;
    } catch {
      if (!stopped && reads.get(key) === request && !jobs.has(key)) {
        note(key, "Не удалось получить черновики из аккаунта. Повторю при подключении.", true);
      }
      return false;
    }
  }
  async function scan() {
    // Migrate old personal drafts, files restored in the profile and offline edits.
    // Send one at a time so opening a classroom never creates a burst of writes.
    if (!usable() || exiting) return;
    if (scanning) { rescan = true; return; }
    scanning = true;
    let updated = false;
    try {
      const keys = new Set();
      for (const name of Object.keys(localStorage)) {
        const key = name.startsWith(marker(prefix)) ? name.slice(marker("").length) : name;
        if (valid(key) && !key.startsWith(prefix + "exam:")) keys.add(key);
      }
      for (const key of keys) {
        if (stopped || exiting) return;
        if (jobs.has(key) || key === active?.key) continue;
        const stamp = revision(key);
        const code = disk(key);
        if (stamp?.startsWith("!")) {
          resume(key);
          continue;
        }
        if (stamp || code === null) continue;
        change(key, code, true, 0);
        const job = jobs.get(key);
        await send(job);
        updated = true;
        if (job.failures && job.error !== 400) {
          job.resumeScan = true;
          return;
        }
      }
    } catch { /* Local storage may be disabled. Server reads still work. */ }
    finally {
      scanning = false;
      if (profile) note(null, "");
      if (updated && !stopped) window.dispatchEvent(new Event("draftsynced"));
      if (rescan) {
        rescan = false;
        setTimeout(scan, 0);
      }
    }
  }
  async function flush(leaving = false) {
    const batch = [...jobs.values()];
    await Promise.all(batch.map(job => send(job, leaving)));
    if (leaving) await Promise.all(batch.filter(job => !job.failures).map(job => send(job, true)));
  }
  function refresh() {
    if (document.hidden || stopped || !owner) return;
    flush();
    if (active) pull(active.key);
    else if (document.getElementById("recover") && !document.getElementById("recover").hidden) {
      pull().then(ok => { if (ok) window.dispatchEvent(new Event("draftsynced")); });
    }
  }
  window.addEventListener("online", refresh);
  window.addEventListener("focus", refresh);
  window.addEventListener("pagehide", () => flush(true));
  document.addEventListener("visibilitychange", () => document.hidden ? flush(true) : refresh());
  window.addEventListener("beforestudentlogout", event => {
    exiting = true;
    event.detail.waitUntil(flush(true).finally(() => { exiting = false; }));
  });
  window.addEventListener("accountreset", () => {
    stopped = true;
    active = null;
    fallback.clear();
    for (const timer of retries.values()) clearTimeout(timer);
    for (const job of jobs.values()) clearTimeout(job.timer);
  });
  window.setInterval(() => {
    if (!document.hidden && active && !stopped) pull(active.key);
  }, 15000);
  return {
    // The local importer and the guest sign-in flow can write outside
    // the editor, including over a previously synced reset.
    imported(key) {
      const stamp = revision(key);
      if (stamp) set(marker(key), "!" + stamp.replace(/^!/, ""));
      fallback.delete(key);
    },
    start(session) {
      if (owner || stopped || !session?.ok || !session.student_id || !session.csrf) return;
      owner = session.student_id;
      prefix = "student:" + owner + ":";
      csrf = session.csrf;
      if (!session.exam && !profile) setTimeout(scan, 800);
    },
    open(key, receive) {
      if (!usable() || !valid(key)) return;
      active = { key, receive };
      note(key, jobs.has(key) ? "Сохраняю в аккаунте…" : "Сверяю с аккаунтом…");
      pull(key);
    },
    close() {
      if (active && jobs.has(active.key)) send(jobs.get(active.key));
      active = null;
      note(null, "");
    },
    change, scan, pull, flush, saved,
    keys: () => [...fallback.keys()],
    confirmed(key) {
      const stamp = revision(key);
      return !jobs.has(key) && (fallback.has(key) || (!!stamp && !stamp.startsWith("!")));
    },
  };
})();
