const stdin = document.getElementById("stdin");
const upload = document.getElementById("upload");
const code = PythonEditor.create(document.getElementById("code"), {
  debugInput: async () => ({ stdin: stdin.value, ...await readUpload() }),
  files: () => [upload.files?.[0]?.name],
});
const fileName = document.getElementById("file-name");
const output = document.getElementById("output");
const run = document.getElementById("run");
// The public playground stays usable without sharing the last visitor's code.
const accountChannel = typeof BroadcastChannel === "function" ? new BroadcastChannel("checker-account") : null;
if (accountChannel) accountChannel.onmessage = () => location.reload();
window.addEventListener("pageshow", (event) => {
  if (event.persisted) location.reload();
});
const initialCode = code.getValue();
fetch("/api/student/me").then((response) => response.json()).then((me) => {
  if (!me.ok || !me.student_id) return;
  const key = `student:${me.student_id}:playground`;
  const drafts = studentDrafts(document.getElementById("draft-warning"), value => code.setValue(value ?? initialCode));
  const saved = drafts.open(key, code.getValue() === initialCode ? undefined : code.getValue());
  if (saved != null && code.getValue() === initialCode) {
    code.setValue(saved);
    code.clearHistory();
  }
  code.on("change", () => drafts.save(key, code.getValue()));
}).catch(() => { /* An offline editor still works without autosave. */ });

upload.addEventListener("change", () => {
  const file = upload.files && upload.files[0];
  fileName.textContent = file ? `Будет доступен как open('${file.name}')` : "";
});

async function readUpload() {
  const file = upload.files && upload.files[0];
  if (!file) return { filename: "", file: "" };
  if (file.size > 2_000_000) throw new Error("Файл больше 2 МБ.");
  const text = await file.text();
  if (text.length > 1_500_000) throw new Error("В файле больше 1,5 млн символов.");
  return { filename: file.name, file: text };
}

const timer = document.getElementById("timer");
let timerHandle = null;

function startTimer() {
  const started = performance.now();
  timer.textContent = "Время: 0.0 с";
  timerHandle = setInterval(() => {
    timer.textContent = `Время: ${((performance.now() - started) / 1000).toFixed(1)} с`;
  }, 100);
}

function stopTimer(elapsedMs) {
  clearInterval(timerHandle);
  timerHandle = null;
  timer.textContent = Number.isFinite(elapsedMs)
    ? `Время: ${(elapsedMs / 1000).toFixed(3)} с`
    : "Время: —";
}
run.addEventListener("click", async () => {
  if (run.disabled) return;
  run.disabled = true;
  const source = code.getValue();
  startTimer();
  output.textContent = "Запускаю…";
  try {
    const uploaded = await readUpload();
    const response = await fetch("/api/playground", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: source, stdin: stdin.value, ...uploaded }),
    });
    const data = await response.json();
    if (code.getValue() === source) code.showRunResult(data);
    if (!response.ok || data.ok === false) {
      output.textContent = data.detail || "Не удалось запустить программу.";
      return;
    }
    const parts = [];
    if (data.stdout) parts.push(data.stdout);
    if (data.stderr) parts.push(data.stderr);
    if (data.detail) parts.push(data.detail);
    if (data.status === "timeout" && !data.detail) {
      parts.push("Программа остановлена по ограничению времени.");
    }
    if (data.translation) parts.push(data.translation);
    output.textContent = parts.join("\n") || "Программа завершилась без вывода.";
    stopTimer(data.elapsed_ms);
  } catch (error) {
    output.textContent = error.message || "Не удалось связаться с сервером.";
  } finally {
    if (timerHandle) stopTimer();
    run.disabled = false;
  }
});
