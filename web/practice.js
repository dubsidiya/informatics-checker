// The trial and debugger share one selection. Its input lives in this page
// only, separate from the graded draft and the last confirmed verdict.
function practiceConsole(cm, { allowed, denied }) {
  const part = name => document.getElementById("trial-" + name);
  const buttons = part("buttons"), panel = part("panel"), toggle = part("toggle");
  const run = part("run"), stdin = part("input"), cases = part("cases");
  const expected = part("expected"), comparison = part("comparison");
  const debug = part("debug");
  const shortcut = /Mac/.test(navigator.platform) ? "⌘ + Shift + Enter" : "Ctrl + Shift + Enter";
  let problem = null;
  let index = -1;
  let custom = null;
  const sample = () => problem?.examples[index];
  const canRun = () => !!problem && allowed();

  function selection() {
    return { problem_id: problem.id, ...(sample() ? { example: index } : {}) };
  }
  function show(open) {
    panel.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    if (open) panel.scrollIntoView({ block: "nearest" });
    if (document.body.classList.contains("editor-full")) cm.refresh();
  }
  function clearComparison() {
    comparison.textContent = "";
    delete comparison.dataset.match;
  }
  function symbol(value) {
    if (!value) return "конец вывода";
    if (value === " ") return "пробел";
    if (value === "\n") return "перенос строки";
    if (value === "\t") return "табуляция";
    return "«" + value + "»";
  }
  function result(data) {
    if (data?.practice_assist === false) return denied(data);
    if (!sample() || data?.status !== "ok") return;
    if (typeof data.matches !== "boolean") {
      comparison.textContent = "Не удалось сверить вывод с примером.";
      return;
    }
    comparison.dataset.match = String(data.matches);
    const diff = data.difference;
    comparison.textContent = data.matches ? "Вывод совпал с примером" : diff
      ? `Строка ${diff.line}, столбец ${diff.column}. Ожидалось ${symbol(diff.expected)}, получено ${symbol(diff.got)}.`
      : "Вывод отличается от примера";
  }
  const runner = PythonEditor.bindRunner(cm, {
    endpoint: "/api/practice-run",
    run, stdin, stop: part("stop"), output: part("output"), timer: part("time"),
    readFile: selection, canRun, onResult: result, onReset: clearComparison,
    beforeRun() {
      cm.debugger?.invalidateInput();
      clearComparison();
      show(true);
    },
  });
  function select(next) {
    // Seed from the selected sample only once. Even an intentionally empty
    // edit must survive a round trip through another example.
    if (next === -1 && custom === null) {
      custom = sample()?.file_input ? "" : sample()?.stdin ?? "";
    }
    index = next;
    const example = sample();
    const label = cases.querySelector('[data-case="' + index + '"]');
    for (const button of cases.children) button.setAttribute("aria-pressed", String(button === label));
    run.title = `Запустить без оценки · ${label.textContent} (${shortcut})`;
    stdin.readOnly = !!example;
    stdin.value = example?.stdin ?? custom;
    stdin.placeholder = example ? "Без ввода" : "Данные для input()";
    part("label").textContent = example?.file_input ? "Данные в файле" : "Ввод для input()";
    expected.hidden = !example;
    expected.querySelector("pre").textContent = example?.stdout || "";
    runner.reset();
  }
  function open(task) {
    runner.reset();
    show(false);
    problem = task;
    index = -1;
    custom = null;
    stdin.value = "";
    expected.querySelector("pre").textContent = "";
    buttons.hidden = !problem;
    cases.replaceChildren();
    if (!task) return;
    function add(i, title) {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.case = i;
      button.textContent = title;
      button.onclick = () => {
        if (index !== i) {
          cm.debugger?.invalidateInput();
          cm.clearRunResult();
          select(i);
        }
        if (i === -1) stdin.focus({ preventScroll: true });
      };
      cases.append(button);
    }
    task.examples.forEach((_, i) => add(i, "Пример " + (i + 1)));
    add(-1, task.examples.some(item => item.file_input) ? "Полный файл" : "Свой ввод");
    select(task.examples.length ? 0 : -1);
  }
  function startDebug(i = index) {
    if (!cm.debugger || !canRun()) return;
    cm.debugger.invalidateInput();
    if (i !== index) select(i);
    cm.focus();
    document.querySelector(".dbg-start").click();
  }
  debug.hidden = !cm.debugger;
  debug.onclick = () => startDebug();
  toggle.onclick = () => show(panel.hidden);
  cm.on("debugStart", () => show(false));
  cm.addKeyMap({ "Shift-Ctrl-Enter": () => run.click(), "Shift-Cmd-Enter": () => run.click() });
  stdin.addEventListener("input", () => { if (!sample()) custom = stdin.value; });
  stdin.addEventListener("keydown", event => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      run.click();
    }
  });
  return {
    open, startDebug, sync: runner.sync,
    debugInput() {
      if (!problem) return null;
      return { ...selection(), stdin: sample()?.file_input ? "" : stdin.value };
    },
    beforeCheck() {
      runner.reset();
      show(false);
    },
  };
}
