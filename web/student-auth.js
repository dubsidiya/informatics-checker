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
  const title = document.getElementById("account-title");

  function showLogin() {
    if (!dialog || session.ok || closing) return;
    if (!dialog.open) dialog.showModal();
    nameInput.focus();
  }
  openButton?.addEventListener("click", showLogin);
  document.getElementById("account-close")?.addEventListener("click", () => dialog.close());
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
  const originalCsrf = readCookie("student_csrf");
  const exitWarning = "Выход не подтверждён. Проверь связь и повтори выход, прежде чем передать компьютер другому ученику.";
  let closing = false;
  let sending = false;
  let reloading = false;
  let message, retry;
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
    } else if (originalCsrf && readCookie("student_csrf") !== originalCsrf) {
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
      else resetPage();
    };
  } else {
    window.addEventListener("storage", event => {
      if (event.key === pendingKey && event.newValue) syncSession();
      else if (event.key === pendingKey || event.key === "checker-student-login") resetPage();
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

  async function lookup() {
    /* Account existence is not exposed anonymously. */
  }

  async function restore() {
    if (closing) return session;
    try {
      const response = await fetch("/api/student/me");
      const data = await response.json().catch(() => ({}));
      syncSession();
      if (closing || reloading) return session;
      if (response.ok && data.ok && data.student) {
        session = {
          ok: true,
          student: data.student,
          student_id: data.student_id,
          csrf: readCookie("student_csrf"),
          progress: data.progress || {},
          exam: data.exam || null,
        };
      } else {
        session = { ok: false, student: "", csrf: "" };
        if (nameInput) nameInput.value = "";
      }
    } catch {
      session = { ok: false, student: "", csrf: "" };
    }
    paint();
    if (!session.ok) await lookup();
    return session;
  }

  async function submitForm(event) {
    event.preventDefault();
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
    submit.disabled = true;
    try {
      const response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ student: name, password }),
      });
      const data = await response.json().catch(() => ({}));
      if (closing) return;
      if (!response.ok || !data.ok || !data.student_id) {
        if (data.code === "taken" && mode === "register") setMode("login");
        if (data.code === "missing") setMode("register");
        setError(data.detail || "Не удалось войти.");
        return;
      }
      if (channel) channel.postMessage("login");
      else localCache.setItem("checker-student-login", Date.now());
      window.dispatchEvent(new CustomEvent("studentlogin", { detail: data.student_id }));
      resetPage();
    } catch {
      setError("Сервер недоступен. Обнови страницу.");
    } finally {
      submit.disabled = false;
    }
  }

  function lockPage() {
    if (closing) return;
    closing = true;
    session = { ok: false, student: "", csrf: "" };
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
    const saves = [];
    if (!closing) {
      window.dispatchEvent(new CustomEvent("beforestudentlogout", {
        detail: { waitUntil: operation => saves.push(operation) },
      }));
    }
    if (!localCache.setItem(pendingKey, "1")) {
      document.cookie = `${pendingKey}=1; Path=/; SameSite=Lax`;
    }
    lockPage();
    retry.disabled = true;
    message.textContent = "Завершаю сеанс…";
    channel?.postMessage("pending");
    try {
      await Promise.allSettled(saves);
      const response = await fetch("/api/student/logout", {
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
  nameInput?.addEventListener("change", lookup);
  nameInput?.addEventListener("blur", lookup);
  if (switchBtn) {
    switchBtn.addEventListener("click", () => {
      setMode(mode === "login" ? "register" : "login");
    });
  }
  if (logoutBtn) logoutBtn.addEventListener("click", logout);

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
