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
PythonEditor.bindRunner(code, {
  stdin, upload, run, output, timer, stop: document.getElementById("stop-run"), readFile: readUpload,
});
