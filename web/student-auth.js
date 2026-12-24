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
  if (!form || !nameInput || !passwordInput) {
    window.studentAccount = {
      ready: Promise.resolve({ ok: false }),
      loggedIn: () => false,
      csrf: () => "",
      focus: () => {},
    };
    return;
  }

  const dialog = document.getElementById("account-dialog");
  const openButton = document.getElementById("account-open");
  const title = document.getElementById("account-title");

  function showLogin() {
    if (session.ok) return;
    if (!dialog.open) dialog.showModal();
    nameInput.focus();
  }
  openButton.addEventListener("click", showLogin);
  document.getElementById("account-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    passwordInput.value = "";
    repeatInput.value = "";
    setMode("login");
  });
  let mode = "login";
  let session = { ok: false, student: "", csrf: "" };
  // Reset the whole page, including editor undo stacks, on every account change.
  const channel = typeof BroadcastChannel === "function" ? new BroadcastChannel("checker-account") : null;
  function resetPage() {
    window.dispatchEvent(new Event("accountreset"));
    document.body.hidden = true;
    location.reload();
  }
  if (channel) channel.onmessage = resetPage;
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
    const on = Boolean(session.ok && session.student);
    openButton.hidden = on;
    if (on && dialog.open) dialog.close();
    if (signed) signed.classList.toggle("hidden", !on);
    if (signedName) signedName.textContent = session.student || "";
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
    try {
      const response = await fetch("/api/student/me");
      const data = await response.json().catch(() => ({}));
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
        nameInput.value = "";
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
      if (!response.ok) {
        if (data.code === "taken" && mode === "register") setMode("login");
        if (data.code === "missing") setMode("register");
        setError(data.detail || "Не удалось войти.");
        return;
      }
      channel?.postMessage("login");
      window.dispatchEvent(new CustomEvent("studentlogin", { detail: data.student_id }));
      resetPage();
    } catch {
      setError("Сервер недоступен. Обнови страницу.");
    } finally {
      submit.disabled = false;
    }
  }

  async function logout() {
    logoutBtn.disabled = true;
    try {
      window.dispatchEvent(new Event("beforestudentlogout"));
      const response = await fetch("/api/student/logout", { method: "POST" });
      if (!response.ok) throw new Error();
    } catch {
      logoutBtn.disabled = false;
      logoutBtn.textContent = "Не удалось выйти. Повторить";
      return;
    }
    localStorage.removeItem("student");
    history.replaceState(null, "", location.pathname + location.search);
    channel?.postMessage("logout");
    resetPage();
  }

  form.addEventListener("submit", submitForm);
  nameInput.addEventListener("change", lookup);
  nameInput.addEventListener("blur", lookup);
  if (switchBtn) {
    switchBtn.addEventListener("click", () => {
      setMode(mode === "login" ? "register" : "login");
    });
  }
  if (logoutBtn) logoutBtn.addEventListener("click", logout);

  setMode("login");
  paint();

  window.studentAccount = {
    ready: restore(),
    loggedIn: () => Boolean(session.ok && session.student),
    csrf: () => session.csrf || readCookie("student_csrf"),
    session: () => session,
    focus: showLogin,
  };
})();
