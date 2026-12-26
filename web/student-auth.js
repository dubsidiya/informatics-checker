(function () {
  const form = document.getElementById("account-form");
  const signed = document.getElementById("account-signed");
  const nameInput = document.getElementById("student");
  const passwordInput = document.getElementById("student-password");
  const repeatWrap = document.getElementById("account-repeat");
  const repeatInput = document.getElementById("student-password2");
  const submit = document.getElementById("account-submit");
  const switchBtn = document.getElementById("account-switch");
  const errorBox = document.getElementById("account-error");
  const signedName = document.getElementById("account-name");
  const logoutBtn = document.getElementById("account-logout");
  const hint = document.getElementById("account-hint");
  const dialog = document.getElementById("account-dialog");
  const openButton = document.getElementById("account-open");
  const closeButton = document.getElementById("account-close");
  const title = document.getElementById("account-title");

  function showLogin() {
    if (!dialog || session.ok || closing || reloading || checking?.open) return;
    if (!dialog.open) dialog.showModal();
    nameInput.focus();
  }
  openButton?.addEventListener("click", showLogin);
  closeButton?.addEventListener("click", () => dialog.close());
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && (signingIn || checking?.open)) event.preventDefault();
  });
  dialog?.addEventListener("cancel", event => { if (signingIn) event.preventDefault(); });
  dialog?.addEventListener("close", () => {
    passwordInput.value = "";
    repeatInput.value = "";
    setMode("login");
  });
  let mode = "login";
  let session = { ok: false, student: "", csrf: "" };
  // Reset the whole page, including editor undo stacks, on every account change.
  const channel = typeof BroadcastChannel === "function" ? new BroadcastChannel("checker-account") : null;
  const pendingKey = "checker-student-exit";
  const savingKey = "checker-exit-save:";
  const originalCsrf = readCookie("student_csrf");
  const exitWarning = "Выход не подтверждён. Проверь связь и повтори выход, прежде чем передать компьютер другому ученику.";
  let closing = false;
  let signingIn = false;
  let checking;
  let sending = false;
  let everywhere = false;
  let reloading = false;
  let message, retry;
  const activeSaves = new Set();
  let wakeLogout;
  function noteSave(id, pending) {
    if (pending) activeSaves.add(id);
    else activeSaves.delete(id);
    if (!activeSaves.size) wakeLogout?.();
  }

  function announceSave(id, pending) {
    noteSave(id, pending);
    if (channel) channel.postMessage({ save: id, pending });
    else if (pending) localCache.setItem(savingKey + id, "1");
    else localCache.removeItem(savingKey + id);
  }

  function saveBeforeExit() {
    const saves = [];
    window.dispatchEvent(new CustomEvent("beforestudentlogout", {
      detail: { waitUntil: operation => saves.push(operation) },
    }));
    if (!saves.length) return;
    // Only the lifetime of the request crosses tabs. Work, names and session
    // identifiers stay in the window that is saving the draft.
    const id = Date.now() + "-" + Math.random();
    announceSave(id, true);
    Promise.allSettled(saves).then(() => announceSave(id, false));
  }

  async function waitForDrafts() {
    // Let other open tabs process the exit notification. A sleeping tab or a
    // closed window must never prevent sign-out on a shared computer.
    await new Promise(resolve => setTimeout(resolve, 180));
    if (!activeSaves.size) return;
    await new Promise(resolve => {
      const deadline = setTimeout(resolve, 8200);
      wakeLogout = () => { clearTimeout(deadline); resolve(); };
    });
    wakeLogout = null;
  }

  function resetPage() {
    if (reloading) return;
    reloading = true;
    window.dispatchEvent(new Event("accountreset"));
    document.body.hidden = true;
    location.reload();
  }
  function syncSession() {
    if (reloading || sending) return;
    if (sharedLogoutPending(pendingKey)) {
      lockPage();
    } else if (!signingIn && originalCsrf && readCookie("student_csrf") !== originalCsrf) {
      resetPage();
    }
  }
  watchSessionChanges(channel, syncSession);
  watchRemoteSession("/api/student/me?session_only=1",
    () => !reloading && !closing && session.ok && session.student_id,
    resetPage);
  if (channel) {
    channel.onmessage = ({ data }) => {
      if (data === "pending") lockPage();
      else if (data === "login" || data === "logout") resetPage();
      else if (typeof data?.save === "string") noteSave(data.save, data.pending);
    };
  } else {
    window.addEventListener("storage", event => {
      if (event.key === pendingKey && event.newValue) syncSession();
      else if (event.key === pendingKey || event.key === "checker-student-login") resetPage();
      else if (event.key?.startsWith(savingKey)) noteSave(event.key.slice(savingKey.length), event.newValue);
    });
  }
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) resetPage();
  });

  function readCookie(name) {
    const parts = document.cookie.split(";");
    for (const part of parts) {
      const [key, ...rest] = part.trim().split("=");
      if (key === name) return decodeURIComponent(rest.join("="));
    }
    return "";
  }

  function setError(text) {
    if (!errorBox) return;
    errorBox.textContent = text || "";
    errorBox.classList.toggle("hidden", !text);
  }

  function setMode(next) {
    mode = next;
    title.textContent = mode === "register" ? "Новый аккаунт" : "Вход ученика";
    const registering = mode === "register" || mode === "claim";
    if (repeatWrap) repeatWrap.classList.toggle("hidden", !registering);
    if (submit) {
      submit.textContent = mode === "register" ? "Создать аккаунт" : mode === "claim" ? "Задать пароль" : "Войти";
    }
    if (switchBtn) {
      switchBtn.textContent = mode === "login" ? "Нет аккаунта" : "Уже есть аккаунт";
    }
    if (hint) {
      hint.textContent = mode === "register"
        ? "Имя будет в журнале учителя. Пароль не короче 4 символов."
        : "Войди своим именем и паролем. На общем компьютере после урока нажми «Выйти».";
    }
    passwordInput.autocomplete = registering ? "new-password" : "current-password";
    setError("");
  }

  function paint() {
    if (closing) return;
    const on = Boolean(session.ok && session.student);
    if (signed) signed.classList.toggle("hidden", !on);
    if (signedName) signedName.textContent = session.student || "";
    if (!form) return;
    openButton.hidden = on;
    if (on && dialog.open) dialog.close();
    nameInput.value = session.student || nameInput.value;
    nameInput.readOnly = on;
    nameInput.classList.toggle("missing", !on);
    if (on) {
      passwordInput.value = "";
      if (repeatInput) repeatInput.value = "";
    }
  }

  function identified(data) {
    return data?.ok === true && typeof data.student === "string" && data.student.trim() &&
      typeof data.student_id === "string" && data.student_id.length > 0;
  }

  // Only an explicit signed-out response can invalidate an existing session.
  async function readSession() {
    try {
      const response = await fetch("/api/student/me", {
        cache: "no-store", signal: window.AbortSignal?.timeout?.(8000),
      });
      if (!response.ok) return null;
      const data = await response.json();
      if (data?.ok === false || (identified(data) && readCookie("student_csrf"))) return data;
    } catch { /* The browser may still have the previous pupil's cookies. */ }
    return null;
  }

  async function confirmSession(hasSession) {
    let data = await readSession();
    if (data || closing || reloading || !hasSession) return data;
    checking = document.createElement("dialog");
    checking.id = "session-check";
    checking.className = "account-dialog";
    checking.setAttribute("closedby", "none");
    checking.setAttribute("aria-labelledby", "session-check-title");
    checking.innerHTML = `<section class="panel account-panel">
      <h2 id="session-check-title">Не удалось проверить вход</h2>
      <p role="status">Сеанс мог остаться открытым. Проверь подключение. Если передаёшь компьютер другому ученику, нажми «Выйти».</p>
      <div class="practice-actions">
        <button type="button" class="primary" id="session-retry">Проверить ещё раз</button>
        <button type="button" class="ghost-link" id="session-exit">Выйти</button>
      </div>
    </section>`;
    checking.addEventListener("cancel", event => event.preventDefault());
    checking.querySelector("#session-exit").onclick = logout;
    const again = checking.querySelector("#session-retry");
    const status = checking.querySelector('[role="status"]');
    document.body.append(checking);
    checking.showModal();
    while (!closing && !reloading && !data) {
      await new Promise(resolve => {
        again.onclick = resolve;
        checking.onclose = resolve;
      });
      if (closing || reloading) break;
      again.disabled = true;
      status.textContent = "Проверяю вход…";
      data = await readSession();
      again.disabled = false;
      if (!data) {
        status.textContent = "Ответ не получен. Проверь связь и повтори попытку или выйди из аккаунта.";
        again.focus();
      }
    }
    checking.close();
    checking.remove();
    checking = null;
    return data;
  }

  async function restore() {
    if (closing) return session;
    if (openButton && originalCsrf) openButton.disabled = true;
    const data = await confirmSession(originalCsrf);
    syncSession();
    if (closing || reloading) return session;
    if (openButton) openButton.disabled = false;
    if (identified(data)) {
      session = {
        ok: true,
        student: data.student,
        student_id: data.student_id,
        drafts_recovered: data.drafts_recovered === true,
        csrf: readCookie("student_csrf"),
        progress: data.progress || {},
        exam: data.exam || null,
      };
    }
    paint();
    return session;
  }

  async function submitForm(event) {
    event.preventDefault();
    if (signingIn || closing || reloading || session.ok || checking?.open) return;
    const name = (nameInput.value || "").trim();
    const password = passwordInput.value || "";
    if (!name) {
      setError("Напиши имя, как в журнале.");
      nameInput.focus();
      return;
    }
    if (password.trim().length < 4) {
      setError("Пароль не короче 4 символов.");
      passwordInput.focus();
      return;
    }
    if ((mode === "register" || mode === "claim") && repeatInput && password !== repeatInput.value) {
      setError("Пароли не совпали.");
      repeatInput.focus();
      return;
    }
    const path = mode === "register" ? "/api/student/register" : "/api/student/login";
    signingIn = true;
    dialog.setAttribute("closedby", "none");
    const controls = [nameInput, passwordInput, repeatInput, submit, switchBtn, closeButton].filter(Boolean);
    controls.forEach(control => { control.disabled = true; });
    const label = submit.textContent;
    submit.textContent = "Подожди…";
    setError("");
    try {
      const response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ student: name, password }),
        signal: window.AbortSignal?.timeout?.(12000),
      }).catch(() => null);
      let data = await response?.json().catch(() => null);
      if (closing || reloading) return;
      const csrf = readCookie("student_csrf");
      if (!response?.ok || !identified(data) || !csrf || data.csrf !== csrf) {
        if (!csrf || csrf === originalCsrf) {
          if (data?.code === "taken" && mode === "register") setMode("login");
          if (data?.code === "missing") setMode("register");
          setError(data?.detail || "Не удалось подтвердить вход. Проверь связь и разрешение на сохранение cookie.");
          return;
        }
        // A cookie can arrive even if the body of the login response is lost.
        // Resolve the session with a read, never by resubmitting credentials.
        data = await confirmSession(csrf);
        if (closing || reloading) return;
        if (!identified(data)) {
          setError("Вход не подтверждён. Попробуй ещё раз.");
          return;
        }
      }
      if (readCookie("student_csrf") !== csrf) {
        resetPage();
        return;
      }
      const later = "draft-recovery-later:" + data.student_id;
      if (path === "/api/student/register") sessionCache.setItem(later, "1");
      else sessionCache.removeItem(later);
      if (channel) channel.postMessage("login");
      else localCache.setItem("checker-student-login", Date.now());
      if (name.replace(/\s+/g, " ").toLowerCase() === data.student.toLowerCase()) {
        window.dispatchEvent(new CustomEvent("studentlogin", { detail: data.student_id }));
      }
      resetPage();
    } catch {
      setError("Сервер недоступен. Обнови страницу.");
    } finally {
      signingIn = false;
      dialog.removeAttribute("closedby");
      controls.forEach(control => { control.disabled = false; });
      if (submit.textContent === "Подожди…") submit.textContent = label;
    }
  }

  function lockPage() {
    if (closing) return;
    if (session.ok) saveBeforeExit();
    closing = true;
    session = { ok: false, student: "", csrf: "" };
    checking?.close();
    if (dialog?.open) dialog.close();
    window.dispatchEvent(new Event("accountreset"));
    document.body.classList.remove("editor-full");
    // Hide the entire workspace, including open solutions, files and undo
    // history, before waiting for a network round trip on a shared computer.
    for (const element of document.body.children) {
      if (element.tagName !== "SCRIPT") {
        element.hidden = true;
        element.inert = true;
      }
    }
    const pane = document.createElement("main");
    pane.className = "page";
    pane.innerHTML = `<section class="panel account-panel">
      <h2>Выход из аккаунта</h2>
      <p role="status"></p>
      <button type="button" class="primary" id="retry-student-logout">Повторить выход</button>
    </section>`;
    document.body.append(pane);
    message = pane.querySelector("p");
    message.textContent = exitWarning;
    retry = pane.querySelector("button");
    retry.addEventListener("click", logout);
    retry.focus();
  }

  async function logout() {
    if (sending) return;
    sending = true;
    if (!localCache.setItem(pendingKey, "1")) {
      document.cookie = `${pendingKey}=1; Path=/; SameSite=Lax`;
    }
    lockPage();
    retry.disabled = true;
    message.textContent = "Завершаю сеанс…";
    channel?.postMessage("pending");
    try {
      await waitForDrafts();
      const response = await fetch("/api/student/logout" + (everywhere ? "?all=1" : ""), {
        headers: everywhere ? { "X-CSRF-Token": originalCsrf } : {},
        method: "POST", signal: window.AbortSignal?.timeout?.(10000),
      });
      if (!response.ok || (await response.json()).ok !== true) throw new Error("Unconfirmed logout");
    } catch {
      sending = false;
      message.textContent = exitWarning;
      retry.disabled = false;
      retry.focus();
      return;
    }
    document.cookie = `${pendingKey}=; Path=/; Max-Age=0; SameSite=Lax`;
    localCache.removeItem(pendingKey);
    localCache.removeItem("student");
    history.replaceState(null, "", location.pathname + location.search);
    channel?.postMessage("logout");
    resetPage();
  }

  form?.addEventListener("submit", submitForm);
  if (switchBtn) {
    switchBtn.addEventListener("click", () => {
      setMode(mode === "login" ? "register" : "login");
    });
  }
  if (logoutBtn) logoutBtn.addEventListener("click", logout);
  document.getElementById("logout-everywhere")?.addEventListener("click", () => {
    if (!session.ok || !confirm("Выйти из аккаунта на всех устройствах? Несохранённые правки на других устройствах могут остаться только в их браузерах.")) return;
    everywhere = true;
    logout();
  });

  if (form) setMode("login");
  if (sharedLogoutPending(pendingKey)) lockPage();
  paint();

  window.studentAccount = {
    ready: restore(),
    closing: () => closing,
    loggedIn: () => Boolean(session.ok && session.student),
    csrf: () => closing ? "" : session.csrf || readCookie("student_csrf"),
    session: () => session,
    focus: showLogin,
  };
})();
