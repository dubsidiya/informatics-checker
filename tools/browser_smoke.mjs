// Optional, dependency-free Chrome test. All servers are local and disposable.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { setTimeout as pause } from "node:timers/promises";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const temp = mkdtempSync(join(tmpdir(), "checker-browser-"));
const children = [];
let closing = false;
const chrome = process.env.CHROME_BIN || [
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
].find(existsSync);

async function startServer(name) {
  if (closing) throw Error("Browser test is ending");
  const program = `
from http.server import ThreadingHTTPServer
from app import Handler, init_store
init_store()
if ${JSON.stringify(name)} == "mentor":
    from checker import ans_review, tutor_live
    from checker.problems import get_problem
    # Only the external model is simulated. Both replies pass through the
    # usual save/read paths, including the review restored after a reload.
    def outputs(payload):
        test = next(t for t in get_problem(payload["problem_id"]).tests if t.hidden)
        return test.stdout.split()
    def review(attempt_id, payload):
        text = "Ответ должен быть " + ", ".join(outputs(payload)) + "."
        ans_review.save_review({"attempt_id": attempt_id, "review": text})
    def tutor(request_id, payload):
        text = "В ответе запиши " + " и ".join(outputs(payload)) + "."
        if payload["action"] == "next_step":
            text = "Проверь отдельно первую и последнюю пару в файле."
        if payload["action"] == "ask_review" and payload["code"] == "print(-1)" and payload["latest_review"]:
            text = "В проверенной программе выводится постоянное число."
        tutor_live.save_tutor_reply({"request_id": request_id, "reply": text})
    ans_review.enabled = tutor_live.webhook_configured = lambda: True
    ans_review._deliver, tutor_live._deliver = review, tutor
if ${JSON.stringify(name)} == "check-busy":
    # One free slot on the second request. All others time out in the queue.
    from app import _gate
    gate = _gate()
    acquire = gate.acquire
    calls = 0
    def busy(*args, **kwargs):
        global calls
        calls += 1
        return calls == 2 and acquire(*args, **kwargs)
    gate.acquire = busy
if ${JSON.stringify(name)} == "debug-busy":
    # Refuse the first attempt at each command before dispatch. The
    # debugger and its Python process are otherwise the production ones.
    from app import debug_pool
    from unittest.mock import patch
    run_debug = debug_pool.handle
    pending = {"start","continue","inspect","next","input"}
    def busy_once(payload, *args, **kwargs):
        if payload["action"] in pending:
            pending.remove(payload["action"])
            with patch.object(debug_pool.slots, "acquire", return_value=False):
                return run_debug(payload, *args, **kwargs)
        return run_debug(payload, *args, **kwargs)
    debug_pool.handle = busy_once
if ${JSON.stringify(name)} == "target":
    # The receiving classroom no longer has the original files in its bank.
    import app
    app.task_file = lambda name: None
if ${JSON.stringify(name)} == "statements":
    from checker.store import record_attempt
    for pid in ("sum-two", "ege2-283", "ege12-395", "ege1-181", "ege3-153"):
        record_attempt("Ученик", pid, "fail", 0, 1, "Неверный ответ", "print(0)")
    record_attempt("Ученик", "sum-two", "ok", 5, 5, "Все тесты пройдены", "a, b = map(int, input().split())\\nprint(a + b)")
if ${JSON.stringify(name)} == "accounts":
    from checker.store import create_student_session, record_attempt, record_solution_view
    for i, count in enumerate([3, 4]):
        sid = create_student_session("Тёзка")["student_id"]
        for _ in range(count):
            record_attempt("Тёзка", "sum-two", "fail", 0, 2, "no", f"print({501 + i})", student_id=sid)
        for _ in range(201 if i else 1):
            record_solution_view("Тёзка", "sum-two", student_id=sid)
if ${JSON.stringify(name)} == "merge":
    from checker.store import register_student, record_attempt
    sid = register_student("Ученик Б", "test-local")["student_id"]
    record_attempt("Ученик Б", "sum-two", "fail", 0, 2, "no", "print(503)", student_id=sid)
if ${JSON.stringify(name)} == "large":
    from checker.store import create_student_session, record_attempt
    sid = create_student_session("Перенос")["student_id"]
    for i in range(300):
        code = f"# пример {i} " + "x" * 29000 + chr(10) + "print(12)"
        record_attempt("Перенос", "sum-two", "ok", 5, 5, "ok", code, student_id=sid)
server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
print(server.server_port, flush=True)
server.serve_forever()
`;
  const server = spawn(process.env.PYTHON || "python3", ["-c", program], {
    cwd: root,
    env: {
      PATH: process.env.PATH, CHECKER_ENV: "test", CHECKER_RUNNER: "local",
      // The switch for practice is stored beside the database.
      CHECKER_DB: join(mkdtempSync(join(temp, name + "-")), "journal.sqlite3"), TEACHER_PIN: "test-teacher-pin",
      CHECKER_CONTROL_SECONDS: name === "deadline" ? "5" : "",
      CONTROL_MAIL_ENABLE_IN_TEST: "0", PYTHONUTF8: "1",
    },
    stdio: ["ignore", "pipe", "ignore"],
  });
  children.push(server);
  const lines = createInterface({ input: server.stdout });
  const port = await Promise.race([
    once(lines, "line").then(([line]) => Number(line)),
    once(server, "exit").then(() => { throw Error("Test server exited during startup"); }),
  ]);
  assert(Number.isInteger(port) && port > 0 && port < 65536);
  return `http://127.0.0.1:${port}`;
}

// Use a private pipe, with no debugging port or existing browser profile.
function launchChrome() {
  if (!chrome) throw Error("Set CHROME_BIN to a Chrome or Chromium executable.");
  const browser = spawn(chrome, [
    "--headless", "--no-first-run", "--disable-background-networking", "--disable-sync",
    "--no-default-browser-check", "--remote-debugging-pipe", "--user-data-dir=" + mkdtempSync(join(temp, "profile-")),
    "about:blank",
  ], { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"] });
  children.push(browser);
  let serial = 0, buffer = "";
  const pending = new Map();
  function fail(error) {
    for (const request of pending.values()) request.reject(error);
    pending.clear();
  }
  browser.on("error", fail);
  browser.on("exit", () => fail(Error("Chrome closed")));
  browser.stdio[3].on("error", fail);
  browser.stdio[4].setEncoding("utf8").on("data", chunk => {
    buffer += chunk;
    for (let end; (end = buffer.indexOf("\0")) >= 0;) {
      const { id, result, error } = JSON.parse(buffer.slice(0, end));
      buffer = buffer.slice(end + 1);
      const call = pending.get(id);
      if (!call) continue;
      pending.delete(id);
      if (error) call.reject(Error(error.message));
      else call.resolve(result);
    }
  });
  return (method, params = {}, sessionId) => new Promise((resolve, reject) => {
    const id = ++serial;
    pending.set(id, { resolve, reject });
    browser.stdio[3].write(JSON.stringify({ id, method, params, sessionId }) + "\0");
  });
}

async function openTab(send, browserContextId) {
  const { targetId } = await send("Target.createTarget", { url: "about:blank", browserContextId });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  const call = (method, params) => send(method, params, sessionId);
  async function js(expression) {
    const response = await call("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (response.exceptionDetails) throw Error(response.exceptionDetails.exception?.description || expression);
    return response.result.value;
  }
  async function until(expression) {
    let lastError;
    for (let i = 0; i < 120; i++) {
      try {
        if (await js(`Boolean(${expression})`)) return;
        lastError = null;
      } catch (error) {
        lastError = error;
      }
      await pause(100);
    }
    throw Error("Timed out waiting for " + expression, { cause: lastError });
  }
  async function visit(url) {
    await call("Page.navigate", { url });
    await until(`location.href === ${JSON.stringify(url)} && document.readyState === "complete"`);
  }
  async function reload(readyInBackground) {
    await js("window.beforeTestReload = true");
    await call("Page.reload");
    if (readyInBackground) {
      // Chrome can defer the load event for hidden tabs with external SVGs.
      // Require the new page to be usable in the background before showing it.
      await until(`!window.beforeTestReload && document.hidden && document.readyState !== "loading" && (${readyInBackground})`);
      await call("Page.bringToFront");
    }
    await until('!window.beforeTestReload && document.readyState === "complete"');
  }
  return { call, js, until, visit, reload };
}

async function checkBreakpointInput(page, editor, expected) {
  await page.js(`
    window.debugEl = selector => document.querySelector(selector);
    ${editor}.setValue("n = sum(map(int, input().split()))\\nprint(n)");
    ${editor}.setCursor(1, 0);
    ${editor}.focus();
  `);
  const point = () => page.call("Input.dispatchKeyEvent", { type: "keyDown", key: "F8", code: "F8", modifiers: 2 });
  await point();
  await page.js('debugEl(".dbg-start").click()');
  await page.until('debugEl(".dbg-status").textContent.includes("стр. 2") && !debugEl(".dbg-continue").disabled');
  assert.equal(await page.js('debugEl(".dbg-value code").textContent'), String(expected));
  assert(await page.js('debugEl(".dbg-prompt").hidden'));
  await page.js('debugEl(".dbg-continue").click()');
  await page.until('debugEl(".dbg-status").textContent.includes("Завершено")');
  assert.equal(await page.js('debugEl(".dbg-terminal pre").textContent.trim()'), String(expected));
  await page.js(`debugEl(".dbg-close").click(); ${editor}.setCursor(1, 0); ${editor}.focus()`);
  await point();
  assert(!await page.js('debugEl(".dbg-dot")'));
}

async function checkFullscreenTask(page, control = false) {
  const draft = await page.js('editor.getValue()');
  await page.js(`
    window.taskPanel = document.querySelector("[data-editor-task]");
    window.fold = document.getElementById("statement-fold");
    if (fold) fold.open = false;
    document.querySelector("[data-action=expand]").click();
  `);
  for (const [width, height] of [[1280, 740], [568, 320], [360, 740]]) {
    await page.call("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: width < 600 });
    assert(await page.js(`(() => {
      const rect = node => node.getBoundingClientRect();
      const task = rect(taskPanel);
      const text = rect(taskPanel.querySelector("#statement, .control-statement"));
      const code = rect(document.querySelector(".CodeMirror"));
      const run = rect(els.run);
      return taskPanel.contains(document.elementFromPoint(text.left + 5, text.top + 5)) &&
        text.height > 0 && text.top < task.bottom && code.height >= 130 && run.bottom <= innerHeight &&
        (innerWidth === 360 ? task.bottom <= code.top && task.width === innerWidth
                            : task.right <= code.left && task.height === innerHeight);
    })()`), `Task and editor must be visible together at ${width}×${height}`);
  }
  if (control) {
    assert(await page.js('!!document.querySelector(".ide-console #clock") && !!taskPanel.querySelector("input[name]")'));
  } else {
    assert(await page.js(`fold.open && taskPanel.contains(els.examples) &&
      els.statement.textContent === currentProblem.statement`));
    await page.js('taskPanel.scrollTop = taskPanel.scrollHeight');
    assert(await page.js('taskPanel.scrollTop > 0 && els.examples.getBoundingClientRect().top < taskPanel.getBoundingClientRect().bottom && editor.hasFocus()'));
  }
  await page.call("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
  assert(await page.js('!document.body.classList.contains("editor-full") && !fold?.open && !document.querySelector(".ide-console")'));
  if (!control) {
    const scrollY = await page.js('fold.open = true; editor.focus(); document.querySelector(".editor-wrap").scrollIntoView(); scrollY');
    assert(scrollY > 0);
    await page.call("Input.dispatchKeyEvent", { type: "keyDown", key: "F11", code: "F11", windowsVirtualKeyCode: 122 });
    assert(await page.js('document.body.classList.contains("editor-full") && taskPanel.scrollTop === 0 && els.statement.getBoundingClientRect().top > 0'));
    await page.js('document.querySelector("[data-action=expand]").click()');
    assert(await page.js(`fold.open && Math.abs(scrollY - ${scrollY}) < 2`));
  }
  assert.equal(await page.js('editor.getValue()'), draft);
  await page.call("Emulation.clearDeviceMetricsOverride");
  console.log("ok  fullscreen statement on desktop and phone, scroll and exit", control ? "control" : "practice");
}

async function checkConsole(page, site) {
  await page.visit(site + "/#sum-two");
  await page.until('currentProblem?.id === "sum-two" && editor');
  await checkFullscreenTask(page);
  await checkBreakpointInput(page, "editor", 5);
  await page.visit(site + "/playground");
  await page.js('stdin.value = "11 37"; stdin.dispatchEvent(new Event("input"))');
  await checkBreakpointInput(page, "code", 48);
  console.log("ok  first breakpoint uses the practice example and the playground input");
  await page.js('window.findEl = s => document.querySelector(s); window.realFetch = fetch');
  await page.js(`
    window.fetch = async (url, opts) => url === "/api/playground"
      ? Response.json({ok:true,status:"ok"}) : realFetch(url,opts);
    code.setValue("print(91)");
    run.click();
  `);
  await page.until('output.textContent.includes("не подтвердил") && !run.disabled');
  assert.equal(await page.js('code.getValue()'), "print(91)");
  await page.js('window.fetch = realFetch; run.click()');
  await page.until('output.textContent.trim() === "91"');
  console.log("ok  an incomplete console result cannot be shown as a successful run with empty output");
  // Delay a completed response to emulate a reply already in flight on stop.
  await page.js('window.fetch = async (...args) => {const r = await realFetch(...args); if (args[0]==="/api/playground") await new Promise(resolve => window.resumeOld = resolve); return r}; code.setValue("print(input())"); stdin.value="one"; run.click()');
  await page.until('typeof resumeOld === "function"');
  await page.js('window.fetch = realFetch; stdin.value="two"; stdin.dispatchEvent(new Event("input"));');
  assert(await page.js('output.textContent.includes("изменились") && !run.disabled'));
  await page.js("run.click()");
  await page.until('output.textContent.trim() === "two"');
  await page.js('resumeOld()');
  await pause(150);
  assert.equal(await page.js('output.textContent.trim()'), "two");
  await page.js('code.setValue("while True:\\n    pass"); findEl("[data-action=expand]").click(); run.click()');
  await page.until('!findEl(".ide-console #stop-run").hidden && timer.textContent.includes("0.")');
  assert.equal(await page.js('findEl(".editor-wrap").getBoundingClientRect().width'), await page.js('innerWidth'));
  await pause(280);
  await page.js('findEl("#stop-run").click()');
  assert(await page.js('output.textContent.includes("остановлен") && !run.disabled'));
  await page.js('code.exitFull(); code.setValue("print(63)"); run.click()');
  await page.until('output.textContent.trim() === "63"');
  console.log("ok  delayed result, full screen stop, next run");
  await page.js('code.setValue("def f(x):\\n    return x * 2\\nn = 7\\nv = f(n)\\nprint(v)"); code.setCursor(3, 0); code.focus();');
  const press = (key, mods = 0) => page.call("Input.dispatchKeyEvent", { type: "keyDown", key, code: key, modifiers: mods });
  await press("F8", 2);
  assert(await page.js('!!findEl(".dbg-dot")'));
  await press("F9", 8);
  await page.until('findEl(".dbg-status").textContent.includes("стр. 4") && !findEl(".dbg-step").disabled');
  await page.js('findEl(".dbg-step").click()');
  await page.until('findEl(".dbg-stack").textContent.includes("f()") && !findEl(".dbg-out").disabled');
  await page.js('findEl(".dbg-watch input").value = "x + 1"; findEl(".dbg-watch").requestSubmit()');
  await page.until('[...document.querySelectorAll(".dbg-value")].some(row=>row.querySelector("b").textContent === "x + 1" && row.querySelector("code").textContent === "8")');
  await page.js('findEl(".dbg-out").click()');
  await page.until('findEl(".dbg-list").textContent.includes("Возвращено") && findEl(".dbg-list").textContent.includes("14")');
  await page.js('findEl(".dbg-continue").click()');
  await page.until('findEl(".dbg-terminal pre").textContent.trim()==="14"');
  await page.js('stdin.value="three"; stdin.dispatchEvent(new Event("input"))');
  assert(await page.js('findEl(".dbg").hidden && !findEl(".dbg-terminal pre").textContent'));
  console.log("ok  breakpoint, step in, watch, step out, finish and changed input");
}

async function checkCollections(page) {
  const site = await startServer("collections");
  await page.visit(site + "/playground");
  const source = "from ipaddress import ip_network\nnet=ip_network('0.0.0.0/0')\na=list(range(10000))\nrows=[{'field': (7, 9)}]\na[-1]=-8\nprint(a[-1])\nprint(input())";
  await page.js(`window.el = s => document.querySelector(s);
    code.setValue(${JSON.stringify(source)});code.setCursor(4,0);code.focus()`);
  await page.call("Input.dispatchKeyEvent", { type:"keyDown", key:"F8", code:"F8", modifiers:2 });
  await page.js('el(".dbg-start").click()');
  const ready = '!el(".dbg-next").disabled';
  const inspect = async name => {
    await page.js(`Array.from(document.querySelectorAll(".dbg-expand")).find(b => b.dataset.name === ${JSON.stringify(name)}).click()`);
    await page.until('el(".dbg-path") && !el(".dbg-back").disabled');
  };
  const jump = async index => {
    await page.js(`el(".dbg-page input").value="${index}"; el(".dbg-page").requestSubmit()`);
    await page.until('el(".dbg-path") && !el(".dbg-back").disabled');
  };
  const back = async () => {
    await page.js('el(".dbg-back").click()');
    await page.until('!el(".dbg-back") || !el(".dbg-back").disabled');
  };
  const value = 'el(".dbg-value code").textContent';
  await page.until(ready);
  await inspect("a");
  assert.equal(await page.js('document.querySelectorAll(".dbg-value").length'),20);
  await page.js('el(".dbg-more").click()');
  await page.until(ready);
  assert.equal(await page.js(value), "20");
  await jump(-1);
  assert.equal(await page.js(value), "9999");
  assert(await page.js('el(".dbg-status").textContent.includes("стр. 5") && el(".dbg-more").disabled'));
  await page.js('el(".dbg-next").click()');
  await page.until(ready);
  assert.equal(await page.js('el(".dbg-value code.changed").title'),"Было 9999");
  assert.equal(await page.js(value),"-8");
  await back();
  await inspect("rows");
  await inspect("[0]");
  await inspect("['field']");
  assert.equal(await page.js('el(".dbg-path b").textContent'),"rows[0]['field']");
  assert.equal(await page.js(value),"7");
  await back();
  await back();
  await back();
  await inspect("net");
  await jump(4294967295);
  assert.equal(await page.js(value),"255.255.255.255");
  await page.js('el(".dbg-bit-toggle").click()');
  assert.equal(await page.js('el(".dbg-bits").textContent'),"1".repeat(32));
  await page.js('el(".dbg-continue").click()');
  await page.until('!el(".dbg-prompt").hidden');
  await page.js('el(".dbg-prompt input").value="42"; el(".dbg nav button").click()');
  await jump(4);
  assert.equal(await page.js(value),"0.0.0.4");
  assert(await page.js('!el(".dbg-vars").hidden && el(".dbg-prompt input").value==="42"'));
  await page.js('el(".dbg-prompt").requestSubmit()');
  await page.until('el(".dbg-status").textContent.includes("Завершено")');
  assert.equal(await page.js('el(".dbg-terminal pre").textContent'),"-8\n42\n42\n");
  assert(await page.js('!el(".dbg-path") && !el(".dbg-expand")'));
  console.log("ok  inspect nested collections and IPv4 on pause, follow updates and preserve input");

  await page.js('el(".dbg-restart").click()');
  await page.until(ready);
  await inspect("a");
  await page.js('el(".dbg-stop").click()');
  assert(await page.js('el(".dbg-page").hidden && !el(".dbg-path") && !el(".dbg-expand")'));
  await page.js('el(".dbg-restart").click()');
  await page.until(ready);
  await inspect("net");
  await page.js(`
    window.actualFetch = fetch;
    window.fetch = async (url, opts) => {
      const result = await actualFetch(url, opts);
      if (url === "/api/debug" && JSON.parse(opts.body).action === "inspect")
        await new Promise(resolve => window.resumePage = resolve);
      return result;
    };
    el(".dbg-more").click();
  `);
  await page.until('typeof resumePage === "function"');
  await page.js('code.setValue("print(117)"); window.fetch = actualFetch; resumePage()');
  await pause(100);
  assert(await page.js('el(".dbg").hidden && el(".dbg-page").hidden && !el(".dbg-page span").textContent && !el(".dbg-list").textContent'));
  await page.js('run.click()');
  await page.until('output.textContent.trim() === "117"');
  console.log("ok  stop and edit discard snapshots, including a page already in flight");
}

async function checkBusyDebugger(page) {
  const site = await startServer("debug-busy");
  await page.visit(site + "/playground");
  await page.js(`
    window.el = s => document.querySelector(s);
    window.calls = [];
    window.network = fetch;
    window.fetch = (url, opts) => {
      if (url === "/api/debug") calls.push(JSON.parse(opts.body));
      return network(url, opts);
    };
    code.setValue("a=int(input())\\nprint(a)\\nb=input('Ещё? ')\\nprint(a+int(b))");
    stdin.value = "7";
    code.setCursor(2, 0);
    code.focus();
  `);
  const retry = 'el(".dbg-retry button").click()';
  const busy = '!el(".dbg-retry").hidden';
  const ready = 'el(".dbg-status").textContent.includes("стр. 3") && !el(".dbg-next").disabled';
  await page.call("Input.dispatchKeyEvent", { type: "keyDown", key: "F8", code: "F8", modifiers: 2 });
  await page.js('el(".dbg-start").click()');
  await page.until(busy);
  assert(await page.js('el(".dbg-retry button").textContent.includes("запуск") && el(".dbg-stop").disabled'));
  await page.js(retry);
  await page.until(busy);
  assert(await page.js('!el(".dbg-continue").disabled && el(".dbg-next").disabled && el(".dbg-watch input").disabled'));
  await page.js(retry);
  await page.until(ready);
  await page.js('el(".dbg-watch input").value = "a + 5"; el(".dbg-watch").requestSubmit()');
  await page.until(busy);
  assert(await page.js('el(".dbg-list").textContent.includes("a + 5") && el(".dbg-line") !== null'));
  await page.js(retry);
  await page.until('el(".dbg-value code")?.textContent === "12"');
  const before = await page.js('[el(".dbg-list").textContent, el(".dbg-terminal pre").textContent, el(".dbg select").value]');
  await page.js('el(".dbg-next").click()');
  await page.until(busy);
  assert.deepEqual(await page.js('[el(".dbg-list").textContent, el(".dbg-terminal pre").textContent, el(".dbg select").value]'), before);
  await page.js(retry);
  await page.until('!el(".dbg-prompt").hidden');
  await page.js('el(".dbg-prompt input").value = "12"; el(".dbg-prompt").requestSubmit()');
  await page.until(busy);
  assert(await page.js('el(".dbg-prompt input").value === "12" && el(".dbg-terminal pre").textContent === "7\\nЕщё? "'));
  assert(await page.js('el(".dbg-retry button").hidden && document.activeElement === el(".dbg-prompt input")'));
  await page.js('el(".dbg-prompt input").value = "13"; el(".dbg-prompt").requestSubmit()');
  await page.until('el(".dbg-status").textContent.includes("стр. 4") && !el(".dbg-continue").disabled');
  await page.js('el(".dbg-continue").click()');
  await page.until('el(".dbg-status").textContent.includes("Завершено")');
  assert.equal(await page.js('el(".dbg-terminal pre").textContent'), "7\nЕщё? 13\n20\n");
  assert(await page.js('new Set(calls.slice(2).map(c => c.session)).size === 1 && !calls.some(c => c.action === "stop")'));
  console.log("ok  busy start, continue, watch, step and input preserve the same debugger session");
  await page.js(`
    window.inputs = 0;
    window.fetch = async (url, opts) => {
      const reply = await network(url, opts);
      if (url === "/api/debug" && JSON.parse(opts.body).action === "input") {
        inputs++;
        return Response.json({ok:true});
      }
      return reply;
    };
    el(".dbg-restart").click();
  `);
  await page.until(ready);
  await page.js('el(".dbg-next").click()');
  await page.until('!el(".dbg-prompt").hidden');
  await page.js('el(".dbg-prompt input").value = "19"; el(".dbg-prompt").requestSubmit()');
  await page.until('el(".dbg-terminal pre").textContent.includes("Перезапусти")');
  assert(await page.js('inputs === 1 && el(".dbg-retry").hidden && el(".dbg-prompt").hidden && el(".dbg-continue").disabled'));
  console.log("ok  an unconfirmed debugger reply cannot send the same input twice");
}

async function checkRecursiveFrames(page, site) {
  await page.visit(site + "/playground?recursion=1");
  await page.js('window.findEl=s=>document.querySelector(s); code.setValue("def f(n, a):\\n    a.append(n)\\n    if n: f(n-1, a)\\n    return n\\nx=[]\\nf(2, x)\\nprint(x)"); run.click()');
  await page.until('output.textContent.trim() === "[2, 1, 0]"');
  const normal = await page.js("output.textContent");
  await page.js('code.setCursor(1, 4); code.focus()');
  await page.call("Input.dispatchKeyEvent", { type: "keyDown", key: "F8", code: "F8", modifiers: 2 });
  await page.js('findEl(".dbg-start").click()');
  const paused = '!findEl(".dbg-continue").disabled';
  await page.until(paused);
  await page.js('findEl(".dbg-watch input").value="n"; findEl(".dbg-watch").requestSubmit()');
  const rows = () => page.js('Array.from(document.querySelectorAll(".dbg-value"),r=>[r.querySelector("b").textContent,r.querySelector("code").textContent,r.querySelector("code").title])');
  for (const n of [2, 1, 0]) {
    await page.until(paused);
    const values = await rows();
    assert.deepEqual(values.slice(0, 2), [["n", String(n), ""], ["n", String(n), ""]]);
    assert.equal(values[2][2], ""); // New local alias, even though the shared list changed.
    if (n === 0) {
      assert.deepEqual(await page.js('Array.from(document.querySelectorAll(".dbg select option"), o => o.textContent)'),
        ["#0 f() · 2", "#1 f() · 3", "#2 f() · 3", "main.py · 6"]);
      assert.deepEqual(await page.js('Array.from(document.querySelectorAll(".dbg-stack button"), b => b.title)'),
        ["#0 f()", "#1 f()", "#2 f()", "main.py"]);
      await page.js('document.querySelectorAll(".dbg-stack button")[2].click()');
      assert.deepEqual(await rows(), [
        ["n", "2", ""], ["n", "2", ""],
        ["a", "[2, 1]", "Было [2]"], ["x", "[2, 1]", "Было [2]"],
      ]);
    }
    await page.js('findEl(".dbg-continue").click()');
  }
  await page.until('findEl(".dbg-status").textContent.includes("Завершено")');
  assert.equal(await page.js('findEl(".dbg-terminal pre").textContent'), normal);
  console.log("ok  recursive watches, parent frame, shared list changes and regular run parity");
}

async function handIn(page, site) {
  await page.visit(site + "/control");
  await page.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Пример";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-pass";
    document.getElementById("account-form").requestSubmit();
  `);
  await page.until("tokenKey && !els.start.disabled");
  await page.js("els.start.click()");
  await page.until("examLive() && tasks.length === 10");
  await checkFullscreenTask(page, true);
  await page.js('editor.setValue("print(74)"); els.run.click()');
  await page.until('els.output.textContent.trim() === "74"');
  await page.js('els.stdin.value = "42"; els.stdin.dispatchEvent(new Event("input"));');
  assert(await page.js('els.output.textContent.includes("изменились")'));
  await checkBreakpointInput(page, "editor", 42);
  console.log("ok  control debugger consumes the current draft input before the first breakpoint");
  await page.js('editor.setValue("while True:\\n    pass"); els.run.click()');
  await page.until('!els.stop.hidden');
  await page.js('els.next.click()');
  assert(await page.js('current === 1 && els.stop.hidden && !els.run.disabled'));
  await page.js('els.prev.click()');
  await page.js(`
    window.realFetch = fetch;
    window.fetch = (url, opts) => url === "/api/control/progress" ? Promise.reject(Error("offline")) : realFetch(url, opts);
    editor.setValue("print(600)");
    editor.setValue("x".repeat(30001));
  `);
  assert(await page.js('!els.codeLimit.hidden && editor.getValue() === "print(600)"'));
  await page.until("!els.retrySave.hidden");
  await page.js("window.fetch = realFetch; els.retrySave.click()");
  await page.until('els.draftStatus.textContent.includes("сохранён")');
  await page.js(`
    for (let i = 0; i < tasks.length; i++) {
      showTask(i);
      editor.setValue(("#" + "я".repeat(29978) + "\\nprint(" + i + ")").padEnd(30000, " "));
      els.stdin.value = "ф".repeat(8000);
      els.stdin.dispatchEvent(new Event("input", { bubbles: true }));
    }
  `);
  await page.until('els.draftStatus.textContent.includes("сохранён")');
  await page.js(`
    window.confirm = () => true;
    window.fetch = (url, opts) => url === "/api/control/grade"
      ? Promise.resolve(Response.json({finished: true, results: []})) : realFetch(url, opts);
    els.handIn.click();
  `);
  await page.until('!finishing && gradeUnconfirmed && !finished && !locked && !els.handIn.disabled');
  assert(await page.js('editor.getValue().length === 30000 && els.status.textContent.includes("подтверждения")'));
  await page.js("window.fetch = realFetch; els.handIn.click()");
  await page.until("finished && locked");
  await page.js("window.oldDocument = true");
  await page.call("Page.reload", { ignoreCache: true });
  await page.until("!window.oldDocument && finished && locked && tasks.length === 10");
  assert(await page.js('els.localDraftLink.hidden && !document.getElementById("local-draft")'));
  assert(await page.js('tasks.every((t,i) => drafts[t.id].code.includes("print("+i+")") && drafts[t.id].stdin.length === 8000)'));
  console.log("ok  hand-in after disconnection, full-size drafts and reload");
  await page.js(`
    window.previousToken = token;
    window.retryNetwork = fetch;
    window.fetch = (url, opts) => url === "/api/control/start"
      ? Promise.resolve(new Response("<html>Подождите</html>")) : retryNetwork(url, opts);
    els.start.click();
  `);
  await page.until('!els.start.disabled && els.status.textContent.includes("полный вариант")');
  assert(await page.js('token === previousToken && storedToken() === token && tasks.length === 10 && finished && locked && editor.getValue().length === 30000'));
  await page.js("window.fetch = retryNetwork");
  console.log("ok  partial grade and HTML instead of a new paper preserve the previous work");
}

async function checkExpiredDraft(send) {
  const site = await startServer("deadline");
  const pupil = await openTab(send);
  const downloads = mkdtempSync(join(temp, "local-draft-"));
  await pupil.call("Page.setDownloadBehavior", {behavior: "allow", downloadPath: downloads});
  await pupil.visit(site + "/control");
  await pupil.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Учебная работа";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-live";
    document.getElementById("account-form").requestSubmit();
  `);
  await pupil.until("tokenKey && !els.start.disabled");
  await pupil.js("els.start.click()");
  await pupil.until("examLive() && tasks.length === 10");
  await pupil.js(`
    window.edit = value => {
      const field = els.taskView.querySelector("input[name]");
      field.value = String(value);
      field.dispatchEvent(new Event("input", {bubbles:true}));
      els.stdin.value = "input-" + value;
      els.stdin.dispatchEvent(new Event("input"));
      editor.setValue("print(" + value + ")");
    };
    edit(13);
    sendProgress();
  `);
  await pupil.until('!pendingProgress && els.draftStatus.textContent.includes("сохранён")');
  await pupil.js(`
    window.network = fetch;
    window.fetch = (url, opts) => url.startsWith("/api/control/") ? Promise.reject(Error("offline")) : network(url,opts);
    edit(37);
    editor.setValue("print(37)\\n# <b>текст</b>" + "x".repeat(29000));
  `);
  await pupil.until("locked && gradeUnconfirmed && !finishing", 10000);
  assert(await pupil.js('!finished && !els.handIn.disabled && els.handIn.textContent === "Повторить отправку"'));
  // Keep the real 20-second grace period. A late reconnect must not change the grade.
  await pause(21000);
  await pupil.js('window.fetch = network; window.dispatchEvent(new Event("online"))');
  await pupil.until("finished && !finishing && !els.localDraftLink.hidden");
  const graded = '[editor.getValue(), els.stdin.value, els.taskView.querySelector("input[name]").value]';
  assert.deepEqual(await pupil.js(graded), ["print(13)", "input-13", "13"]);
  await pupil.call("Emulation.setDeviceMetricsOverride", {width: 320, height: 660, deviceScaleFactor: 1, mobile: true});
  await pupil.js('els.localDraftLink.click(); document.querySelector("#local-draft summary").click()');
  await pupil.until('document.querySelector("#local-draft pre").textContent.includes("print(37)")');
  assert(await pupil.js('!document.querySelector("#local-draft pre b") && document.documentElement.scrollWidth <= 320'));
  await pupil.js('document.querySelector("#local-draft button").click()');
  const path = join(downloads, "Черновик контрольной.txt");
  for (let i = 0; i < 80 && !existsSync(path); i++) await pause(100);
  const copy = readFileSync(path, "utf8");
  assert(copy.includes("print(37)") && copy.includes("input-37") && copy.endsWith("x".repeat(29000)));
  assert(!copy.includes("print(13)") && !copy.includes(await pupil.js("token")));
  await pupil.js("window.beforeReload = true");
  await pupil.call("Page.reload");
  await pupil.until('!window.beforeReload && finished && locked && !els.localDraftLink.hidden');
  assert.deepEqual(await pupil.js(graded), ["print(13)", "input-13", "13"]);
  assert(await pupil.js('document.querySelector("#local-draft pre").textContent.includes("print(37)")'));
  const teacher = await openTab(send);
  await teacher.visit(site + "/teacher");
  await login(teacher);
  assert.equal(await teacher.js("summary.total_attempts"), 1);
  await teacher.js('document.getElementById("tab-controls").click(); document.querySelector("[data-control]").click()');
  await teacher.until('attemptBox.querySelector(".control-code")');
  assert.equal(await teacher.js('attemptBox.querySelector(".control-code").textContent'), "print(13)");
  assert(await teacher.js('attemptBox.querySelector(".control-answer").textContent.includes("Ответ ученика — 13") && !attemptBox.textContent.includes("print(37)")'));
  await pupil.call("Page.bringToFront");
  await pupil.js('els.start.click()');
  await pupil.until("examLive() && !locked");
  assert(await pupil.js('els.localDraftLink.hidden && !els.result.textContent && !document.getElementById("local-draft")'));
  console.log("ok  offline deadline, unchanged teacher copy, local draft download and isolation on the next paper");
  await pupil.js(`
    window.network = fetch;
    window.fetch = (url, opts) => url.startsWith("/api/control/") ? Promise.reject(Error("offline")) : network(url,opts);
    editor.setValue("print(58)");
    const answerField = els.taskView.querySelector("input[name]");
    answerField.value = "58";
    answerField.dispatchEvent(new Event("input", {bubbles:true}));
  `);
  await pupil.until("locked && gradeUnconfirmed && !finishing", 10000);
  await pupil.js('window.fetch = network; window.dispatchEvent(new Event("online"))');
  await pupil.until("finished && !finishing");
  assert.deepEqual(await pupil.js(graded), ["print(58)", "", "58"]);
  assert(await pupil.js('els.localDraftLink.hidden && !document.getElementById("local-draft")'));
  await teacher.call("Page.bringToFront");
  await teacher.js('closeDrawer(); boardRefresh.click()');
  await teacher.until('!boardRefresh.disabled && summary.total_attempts === 2');
  await teacher.js('document.querySelector("[data-control]").click()');
  await teacher.until('attemptBox.querySelector(".control-code")?.textContent === "print(58)"');
  console.log("ok  reconnecting within the grace period submits the final local program once");
}

async function checkMentor(page) {
  // Hold real replies after reading their bodies. Cancellation alone cannot undo a delivered response.
  await page.js(`
    window.realFetch = fetch;
    window.replies = [];
    window.fetch = async (url, opts) => {
      if (url.startsWith("/api/ans/review?")) {
        window.reviewSignal = opts.signal;
        window.waitHeader = opts.headers?.Prefer;
        await new Promise(resolve => window.resumeReview = resolve);
        return Response.json({state: "done", review: "ПРОШЛЫЙ РАЗБОР"});
      }
      const result = await realFetch(url, opts);
      if (url !== "/api/tutor/ask" || JSON.parse(opts.body).action === "next_step") return result;
      const data = await result.json();
      await new Promise(resolve => replies.push({resolve, draft: JSON.parse(opts.body), data}));
      return Response.json(data, {status: result.status});
    };
    editor.setValue("print(1)");
    els.run.click();
  `);
  await page.until('lastCheck?.attempt_id && typeof resumeReview === "function"');
  assert(await page.js('waitHeader === "wait=8" && !reviewSignal.aborted'));
  await page.js('els.tutorChips.querySelector("[data-tutor-chip=next_step]").click()');
  await page.until('els.tutorHistory.querySelector("[data-draft-stamp]")?.hidden');
  await page.js('els.tutorChips.querySelector("[data-tutor-chip=why_fail]").click()');
  await page.until("replies.length === 1");
  assert(await page.js('replies[0].draft.attempt_id === lastCheck.attempt_id && replies[0].data.reply.length > 0'));
  await page.js('editor.setValue("print(2)"); resumeReview()');
  await page.until('document.querySelector(".ans-review [data-tutor-ask]")');
  assert(await page.js('!reviewSignal.aborted && document.querySelector(".ans-review p").textContent === "ПРОШЛЫЙ РАЗБОР"'));
  assert(await page.js('document.querySelector(".ans-review [data-draft-stamp]").getClientRects().length > 0'));
  await page.until('!els.tutorLoading.getClientRects().length && !els.tutorChips.querySelector("button:disabled")');
  assert(await page.js('!lastCheck && !els.result.textContent && !els.tutorSees.textContent.includes("проверка")'));
  assert(await page.js('!els.tutorHistory.querySelector("[data-draft-stamp]").hidden && loadTutorHistory(currentId).length === 2'));
  await page.js('els.tutorChips.querySelector("[data-tutor-chip=start]").click()');
  await page.until("replies.length === 2");
  await page.js("replies[0].resolve()");
  await pause(100);
  assert(await page.js('!!els.tutorChips.querySelector("button:disabled") && replies[1].draft.attempt_id === 0'));
  await page.js("replies[1].resolve()");
  await page.until('els.tutorHistory.querySelectorAll("article").length === 4 && !els.tutorHistory.querySelector(".pending")');
  assert(await page.js('loadTutorHistory(currentId)[3].text === replies[1].data.reply && !!document.querySelector(".ans-review")'));
  console.log("ok  edited draft, late review and two out-of-order mentor responses");

  await page.js(`
    window.fetch = async (url, opts) => {
      if (url === "/api/tutor/ask") return Response.json({state: "pending", request_id: 731});
      if (url === "/api/tutor/status/731") {
        window.pollSignal = opts.signal;
        await new Promise(resolve => window.resumePoll = resolve);
        return Response.json({state: "done", reply: "ОТВЕТ ДЛЯ ДРУГОЙ ЗАДАЧИ"});
      }
      return realFetch(url, opts);
    };
    els.tutorChips.querySelector("[data-tutor-chip=read]").click();
  `);
  await page.until('typeof resumePoll === "function"');
  await page.js('openProblem("ege7-177", true)');
  await page.js('resumePoll(); window.fetch = realFetch');
  assert(await page.js('pollSignal.aborted && reviewSignal.aborted && !document.querySelector(".ans-review") && !els.tutorHistory.textContent && loadTutorHistory("sum-two").length === 4'));
  await page.js('openProblem("sum-two", true)');
  console.log("ok  changing tasks cancels mentor polling and preserves only complete messages");

  // Start the exam without a broadcast, as on a second device.
  await page.js('window.activeTest = pingExam("start", {topic:"ввод-вывод"})');
  assert(await page.js('activeTest.then(exam => !!exam?.id)'));
  await page.js('els.tutorChips.querySelector("[data-tutor-chip=start]").click()');
  await page.until('[...document.querySelectorAll(".practice-assist")].every(e=>!e.getClientRects().length)');
  assert(await page.js('!els.tutorHistory.textContent && !els.ideaList.textContent && !els.result.textContent'));
  assert(await page.js('!els.practiceLock.hidden'));
  await page.js('editor.setValue("print(39)"); window.fetch = () => Promise.reject(Error("offline")); els.practiceRefresh.click()');
  await page.until('els.practiceLock.textContent.includes("Не удалось проверить доступ")');
  assert(await page.js('!assistAllowed() && !els.tutorHistory.textContent'));
  await page.js("window.fetch = realFetch");
  assert(await page.js('activeTest.then(exam => pingExam("leave", {exam_id: exam.id})).then(Boolean)'));
  await page.js(`
    window.fetch = (url, opts) => url.startsWith("/api/problems/") ? Promise.reject(Error("offline")) : realFetch(url, opts);
    els.practiceRefresh.click()
  `);
  await page.until('els.practiceLock.textContent.includes("Не удалось проверить доступ")');
  assert(await page.js('!assistAllowed() && editor.getValue() === "print(39)" && !els.run.disabled'));
  await page.js("window.fetch = realFetch");
  await page.js('els.practiceRefresh.click()');
  await page.until('assistAllowed() && !!els.tutorHistory.textContent');
  assert(await page.js('els.practiceLock.hidden && editor.getValue() === "print(39)"'));
  console.log("ok  practice help locked by the server, available again after the exam");
}

async function protectDrafts(first, second, site) {
  await first.visit(site + "/#sum-two");
  await first.until('studentId && currentProblem?.id==="sum-two"');
  await checkMentor(first);
  await first.js('editor.setValue("print(81)")');
  await second.visit(site + "/#sum-two");
  await second.until('editor.getValue()==="print(81)"');
  await first.js('editor.setValue("print(97)")');
  await second.until('!document.querySelector(".draft-choice").hidden');
  await second.js('openProblem("ege7-177",true)');
  assert.equal(await first.js('loadSavedCode("sum-two")'), "print(97)");
  await second.js('openProblem("sum-two", true)');
  assert.equal(await second.js('getCode()'), "print(97)");
  await first.js('editor.setValue("print(96)")');
  await second.js('editor.setValue("print(94)")');
  assert.equal(await first.js('loadSavedCode("sum-two")'), "print(96)");
  await second.js('openProblem("ege7-177",true)');
  await second.js('openProblem("sum-two",true)');
  assert.equal(await second.js("getCode()"), "print(94)");
  await second.reload();
  await second.until('currentProblem?.id === "sum-two" && editor.getValue() === "print(94)"');
  assert(await second.js('!document.querySelector(".draft-choice").hidden'));
  assert.equal(await first.js('loadSavedCode("sum-two")'), "print(96)");
  await second.js('document.querySelector("[data-use-draft]").click()');
  assert.equal(await second.js('getCode()'), "print(96)");
  await second.reload();
  await second.until('currentProblem?.id === "sum-two" && editor.getValue() === "print(96)"');
  assert(await second.js('document.querySelector(".draft-choice").hidden'));
  await first.js('editor.setValue("print(99)")');
  await second.js('editor.setValue("print(101)");window.confirm=()=>true;document.querySelector("[data-keep-draft]").click()');
  await first.until('!document.querySelector(".draft-choice").hidden');
  assert.equal(await first.js('loadSavedCode("sum-two")'), "print(101)");
  await first.js('document.querySelector("[data-use-draft]").click()');
  await first.js('editor.setValue("")');
  await second.js('openProblem("ege7-177",true)');
  await second.js('openProblem("sum-two",true)');
  assert.equal(await second.js('getCode()'), "");
  console.log("ok  stale practice tab, both draft choices and an empty draft");
  await second.visit(site + "/playground");
  await second.until('document.querySelector(".draft-choice") !== null');
  await second.js('code.setValue("print(41)")');
  await first.visit(site + "/playground");
  await first.until('code.getValue()==="print(41)"');
  await first.js('code.setValue("print(42)")');
  await second.until('!document.querySelector(".draft-choice").hidden');
  await second.js('code.setValue("print(43)")');
  await second.reload();
  await second.until('code.getValue() === "print(43)" && !document.querySelector(".draft-choice").hidden');
  assert.equal(await first.js('code.getValue()'), "print(42)");
  await second.js('document.querySelector("[data-use-draft]").click()');
  assert.equal(await second.js('code.getValue()'), "print(42)");
  console.log("ok  practice and playground conflicts survive reload, switch without overwriting");
}

async function checkUnconfirmedSignIn(send) {
  const site = await startServer("session");
  const profile = (await send("Target.createBrowserContext")).browserContextId;
  const pupil = await openTab(send, profile);
  await pupil.visit(site + "/#sum-two");
  await pupil.until('currentProblem?.id === "sum-two"');
  await pupil.js(`
    document.getElementById("account-open").click();
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Перемена";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-signin";
    window.sends = 0;
    window.network = fetch;
    window.fetch = async (url, opts) => {
      if (url !== "/api/student/register") return network(url, opts);
      sends++;
      if (sends > 1) throw Error("duplicate");
      const reply = await network(url, opts);
      if (!reply.ok) return reply;
      await new Promise(resolve => { window.release = resolve; });
      return new Response("<html/>");
    };
    document.getElementById("account-form").requestSubmit();
    document.getElementById("account-form").requestSubmit();
    document.getElementById("account-close").click();
  `);
  await pupil.until("window.release");
  await pupil.call("Input.dispatchKeyEvent", {type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27});
  assert.deepEqual(await pupil.js('[sends, document.getElementById("account-dialog").open, document.getElementById("account-switch").disabled]'), [1, true, true]);
  await pupil.js("window.release()");
  await pupil.until('studentAccount.loggedIn() && studentId && currentProblem?.id === "sum-two"');
  await pupil.js('editor.setValue("print(471902)")');
  const owner = await pupil.js("studentId");
  await pupil.call("Page.enable");
  const script = await pupil.call("Page.addScriptToEvaluateOnNewDocument", {source: `
    window.network = fetch;
    window.fetch = (url, opts) => url === "/api/student/me" ? Promise.resolve(new Response("<html>error</html>")) : network(url, opts);
  `});
  await pupil.reload();
  const locked = 'document.getElementById("session-check")?.open';
  await pupil.until(locked);
  assert(await pupil.js('!studentAccount.loggedIn() && !document.body.innerText.includes("471902")'));
  await pupil.js(`
    window.fetch = (url, opts) => url === "/api/student/me" ? Promise.resolve(Response.json({ok:true,student:"Перемена"})) : network(url, opts);
    document.getElementById("session-retry").click();
  `);
  await pupil.until('document.querySelector("#session-check p")?.textContent.includes("Ответ не получен")');
  await pupil.js('window.fetch = network; document.getElementById("session-retry").click()');
  await pupil.until('studentAccount.loggedIn() && editor.getValue()==="print(471902)" && !document.getElementById("session-check")');
  assert.equal(await pupil.js("studentId"), owner);
  console.log("ok  one registration after double submit, lost response and retry without losing the owner's draft");
  await pupil.visit(site + "/playground");
  await pupil.until(locked);
  await pupil.call("Page.removeScriptToEvaluateOnNewDocument", {identifier:script.identifier});
  await pupil.js('document.getElementById("session-exit").click()');
  await pupil.until('!window.network && document.readyState === "complete" && !studentAccount.closing() && !studentAccount.loggedIn()');
  assert(await pupil.js('fetch("/api/student/me").then(r=>r.json()).then(data => data.ok === false)'));
  await send("Target.disposeBrowserContext", { browserContextId: profile });
  console.log("ok  sign out of a shared playground after an invalid session response");
}

async function checkDraftOwnership(send, site) {
  const profile = (await send("Target.createBrowserContext")).browserContextId;
  const pupil = await openTab(send, profile);
  const account = name => 'studentAccount.loggedIn() && studentId && currentProblem?.id==="sum-two" && sessionName===' + JSON.stringify(name);
  const signIn = async (name, create) => {
    await pupil.until('!studentAccount.loggedIn() && currentProblem?.id==="sum-two"');
    await pupil.js('document.getElementById("account-open").click()');
    if (create) await pupil.js('document.getElementById("account-switch").click()');
    await pupil.js(`
      document.getElementById("student").value = ${JSON.stringify(name)};
      document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-drafts";
      document.getElementById("account-form").requestSubmit();
    `);
    await pupil.until(account(name));
  };
  const logout = async () => {
    await pupil.js('document.getElementById("account-logout").click()');
    await pupil.until('!studentId && !studentAccount.loggedIn() && currentProblem?.id==="sum-two"');
    assert(await pupil.js('!getCode().includes("31791") && document.querySelector(".draft-choice").hidden'));
  };
  await pupil.visit(site + "/#sum-two");
  await signIn("Первый редактор", true);
  await pupil.js('editor.setValue("print(1)")');
  const other = await openTab(send, profile);
  await other.visit(site + "/#sum-two");
  await other.until('editor.getValue()==="print(1)"');
  await other.js('editor.setValue("print(2) # <b>текст</b>")');
  await pupil.call("Page.bringToFront");
  await pupil.js('editor.setValue("print(31791)")');
  await pupil.until('!document.querySelector(".draft-choice").hidden');
  const downloads = mkdtempSync(join(temp, "practice-code-"));
  await pupil.call("Page.setDownloadBehavior", {behavior: "allow", downloadPath: downloads});
  await pupil.js('document.querySelector(".draft-choice summary").click()');
  await pupil.until('document.querySelector(".draft-choice pre").textContent === "print(2) # <b>текст</b>"');
  assert(await pupil.js('!document.querySelector(".draft-choice pre b") && getCode()==="print(31791)"'));
  await pupil.js('document.querySelector(".draft-choice [data-download-draft]").click()');
  const file = join(downloads, "draft.py");
  for (let i=0; i<80 && !existsSync(file); i++) await pause(50);
  assert.equal(readFileSync(file, "utf8"), "print(31791)");
  await pupil.js('localStorage.setItem(codeKey(currentId), "print(99)"); document.querySelector("[data-use-draft]").click()');
  assert(await pupil.js('getCode()==="print(31791)" && document.querySelector(".draft-choice pre").textContent==="print(99)"'));
  await pupil.js(`
    window.confirm = () => {
      localStorage.setItem(codeKey(currentId), "print(3)");
      return true;
    };
    document.querySelector("[data-keep-draft]").click();
  `);
  assert(await pupil.js('getCode()==="print(31791)" && localStorage.getItem(codeKey(currentId))==="print(3)" && document.querySelector(".draft-choice pre").textContent==="print(3)"'));
  console.log("ok  saved code preview, draft.py download and concurrent edit during replacement");
  await logout();
  await signIn("Второй редактор", true);
  assert(await pupil.js('!getCode().includes("31791") && !loadSavedCode("sum-two") && document.querySelector(".draft-choice").hidden'));
  await pupil.js('editor.setValue("print(87)")');
  await logout();
  await signIn("Первый редактор", false);
  assert(await pupil.js('getCode()==="print(31791)" && !document.querySelector(".draft-choice").hidden'));
  await pupil.js('window.confirm=()=>true;document.querySelector("[data-keep-draft]").click()');
  await pupil.reload();
  await pupil.until(account("Первый редактор"));
  assert(await pupil.js('getCode()==="print(31791)" && document.querySelector(".draft-choice").hidden'));
  await pupil.js(`
    window.originalWrite = Storage.prototype.setItem;
    Storage.prototype.setItem = function(key, value) {
      if (this === localStorage && key === codeKey(currentId)) throw Error("full");
      window.originalWrite.call(this, key, value);
    };
    editor.setValue("print(31792)");
  `);
  assert(await pupil.js('!els.draftWarning.hidden && localStorage.getItem(codeKey(currentId))==="print(31791)"'));
  await pupil.reload();
  await pupil.until(account("Первый редактор"));
  assert(await pupil.js('getCode()==="print(31792)" && !els.draftWarning.hidden'));
  await pupil.js('document.querySelector("[data-retry-draft]").click()');
  assert(await pupil.js('els.draftWarning.hidden && localStorage.getItem(codeKey(currentId))==="print(31792)"'));
  await send("Target.disposeBrowserContext", { browserContextId: profile });
  console.log("ok  pending draft separated across account changes and resolved after returning to the owner");
}

async function checkEmergencyPaper(send) {
  const site = await startServer("tab-backup");
  const profile = (await send("Target.createBrowserContext")).browserContextId;
  const tab = await openTab(send, profile);
  await tab.call("Page.enable");
  const script = await tab.call("Page.addScriptToEvaluateOnNewDocument", {source:`
    const nativeWrite = Storage.prototype.setItem;
    Storage.prototype.setItem = function(key, value) {
      if (this === localStorage && key.startsWith("control-")) throw Error("local quota");
      nativeWrite.call(this, key, value);
    };
    const network = fetch;
    window.fetch = (url, opts) => url === "/api/control/progress"
      ? Promise.reject(Error("offline")) : network(url, opts);
  `});
  await tab.visit(site + "/control");
  const signIn = async (name, create) => {
    await tab.until("!studentAccount.loggedIn() && !tokenKey");
    await tab.js('document.getElementById("account-open").click()');
    if (create) await tab.js('document.getElementById("account-switch").click()');
    await tab.js(`
      document.getElementById("student").value = ${JSON.stringify(name)};
      document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-student";
      document.getElementById("account-form").requestSubmit();
    `);
    await tab.until("tokenKey && !els.start.disabled");
  };
  const signOut = async () => {
    await tab.js('document.getElementById("account-logout").click()');
    await tab.until('!studentAccount.closing() && !studentAccount.loggedIn() && !tokenKey');
  };
  await signIn("Вариант А", true);
  await tab.js("els.start.click()");
  await tab.until("examLive() && tasks.length === 10");
  await tab.js(`
    editor.setValue("print(852644)");
    els.stdin.value = "831549";
    els.stdin.dispatchEvent(new Event("input"));
    const field = els.taskView.querySelector("input[name]");
    field.value = "462915";
    field.dispatchEvent(new Event("input", { bubbles:true }));
    sendProgress();
  `);
  await tab.until('!els.retrySave.hidden');
  assert(await tab.js('!localStorage.getItem(tokenKey) && !localStorage.getItem(progressStorageKey())'));
  assert(await tab.js('els.draftStatus.textContent.includes("вкладке")'));
  const original = await tab.js("token");
  await signOut();
  await signIn("Вариант Б", true);
  assert(await tab.js('!token && !storedToken() && !document.body.innerText.includes("852644")'));
  await tab.js("els.start.click()");
  await tab.until("examLive() && tasks.length === 10");
  assert.notEqual(await tab.js("token"), original);
  assert(await tab.js('!editor.getValue().includes("852644") && !els.stdin.value && !els.taskView.querySelector("input[name]").value'));
  await signOut();
  await tab.call("Page.removeScriptToEvaluateOnNewDocument", {identifier:script.identifier});
  await signIn("Вариант А", false);
  await tab.until("examLive() && tasks.length === 10");
  const restored = 'editor.getValue()==="print(852644)" && els.stdin.value==="831549" && els.taskView.querySelector("input[name]").value==="462915"';
  assert.equal(await tab.js("token"), original);
  assert(await tab.js(restored));
  await tab.until('!pendingProgress && els.draftStatus.textContent.includes("Черновик сохранён")');
  assert(await tab.js('!sessionStorage.getItem(tokenKey) && !sessionStorage.getItem(progressStorageKey())'));
  await tab.reload();
  await tab.until('examLive() && ' + restored);
  await send("Target.disposeBrowserContext", { browserContextId: profile });
  console.log("ok  same-tab paper recovery across two pupils while shared storage and autosave fail together");
}

async function checkPeerLogout(send, useChannel) {
  const site = await startServer(useChannel ? "peer" : "peer-storage");
  const profile = (await send("Target.createBrowserContext")).browserContextId;
  const paper = await openTab(send, profile);
  const playground = await openTab(send, profile);
  if (!useChannel) {
    for (const tab of [paper, playground]) {
      await tab.call("Page.enable");
      await tab.call("Page.addScriptToEvaluateOnNewDocument", {source:"window.BroadcastChannel = undefined"});
    }
  }
  await paper.call("Page.bringToFront");
  await paper.visit(site + "/control");
  await paper.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Перемена";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-signin";
    document.getElementById("account-form").requestSubmit();
  `);
  await paper.until('tokenKey && !els.start.disabled');
  await paper.js("els.start.click()");
  await paper.until("examLive() && tasks.length === 10");
  await playground.visit(site + "/playground");
  await playground.until("studentAccount.loggedIn()");
  await paper.js(`
    window.network = fetch;
    window.nativeWrite = Storage.prototype.setItem;
    Storage.prototype.setItem = function(key, value) {
      if (key.startsWith("control-progress:")) throw Error("quota");
      nativeWrite.call(this, key, value);
    };
    window.fetch = async (url, opts) => {
      if (url === "/api/control/progress") {
        window.fullLength = new TextEncoder().encode(opts.body).length;
        await new Promise(resolve => { window.release = resolve; });
      }
      return network(url, opts);
    };
    for (let i=0; i<3; i++) {
      showTask(i);
      editor.setValue("#" + "x".repeat(24000) + "\\nprint(18231" + i + ")");
    }
    const field = els.taskView.querySelector("input[name]");
    field.value = "315";
    field.dispatchEvent(new Event("input", { bubbles:true }));
  `);
  await playground.call("Page.bringToFront");
  await playground.js(`
    window.network = fetch;
    window.exits = 0;
    window.fetch = (url, opts) => {
      if (url === "/api/student/logout") exits++;
      return network(url, opts);
    };
    document.getElementById("account-logout").click();
  `);
  await paper.until("studentAccount.closing() && window.release");
  assert(await paper.js('fullLength > 65536 && !document.querySelector(".CodeMirror").getClientRects().length'));
  await pause(500);
  assert(await playground.js('window.exits === 0 && studentAccount.closing()'));
  await paper.js("window.release()");
  await paper.until('!window.network && !studentAccount.closing() && !studentAccount.loggedIn() && !tokenKey');
  await playground.until('!window.network && !studentAccount.closing() && !studentAccount.loggedIn()');
  await paper.call("Page.bringToFront");
  await paper.js(`
    document.getElementById("student").value = "Перемена";
    document.getElementById("student-password").value = "test-signin";
    document.getElementById("account-form").requestSubmit();
  `);
  await paper.until("tokenKey && examLive() && tasks.length === 10");
  assert(await paper.js('current === 2 && editor.getValue().endsWith("print(182312)") && els.taskView.querySelector("input[name]").value==="315"'));
  for (const i of [0,1]) assert(await paper.js('showTask('+i+'); editor.getValue().endsWith("print(18231'+i+')")'));
  await send("Target.disposeBrowserContext", { browserContextId: profile });
  console.log("ok  peer logout waits for three programs over 64 KiB with " + (useChannel ? "BroadcastChannel" : "storage events"));
}

async function checkStudentExit(first, second, site) {
  await first.call("Page.bringToFront");
  await first.visit(site + "/#sum-two");
  await first.until('studentId && currentProblem?.id === "sum-two"');
  await first.js('editor.setValue("print(510)")');
  await second.call("Page.bringToFront");
  await second.until('studentAccount.loggedIn()');
  await second.js('code.setValue("print(511)")');
  await first.js('window.network = fetch; window.fetch = (url, opts) => url === "/api/student/logout" ? Promise.reject(Error("offline")) : network(url,opts); document.getElementById("account-logout").click()');
  const pending = 'document.getElementById("retry-student-logout")?.disabled === false';
  await first.until(pending);
  await second.until(pending);
  for (const tab of [first, second]) {
    assert(await tab.js('!studentAccount.loggedIn() && !document.querySelector(".CodeMirror").getClientRects().length'));
  }
  assert(await first.js('network("/api/student/me").then(r=>r.json()).then(data => data.ok)'));
  await second.js('window.oldDocument = true');
  await second.call("Page.reload", { ignoreCache: true });
  await second.until('!window.oldDocument && ' + pending);
  assert(await second.js('!document.querySelector(".CodeMirror").getClientRects().length'));
  await first.js('window.fetch = (url, opts) => url === "/api/student/logout" ? Promise.resolve(new Response("<html>error</html>")) : network(url,opts); document.getElementById("retry-student-logout").click()');
  await first.until(pending);
  await first.js('window.oldDocument = true');
  await second.js('window.oldDocument = true; document.getElementById("retry-student-logout").click()');
  for (const tab of [first, second]) {
    await tab.until('!window.oldDocument && document.readyState === "complete" && !studentAccount.closing() && !studentAccount.loggedIn()');
    assert(await tab.js('fetch("/api/student/me").then(r=>r.json()).then(data => !data.ok)'));
  }
  assert(await second.js('!code.getValue().includes("511")'));
  assert(await first.js('!editor.getValue().includes("510")'));
  console.log("ok  interrupted student logout, hidden drafts on reload, invalid response, confirmed retry");
}

async function login(page) {
  await page.until('!loginPanel.classList.contains("hidden") && !loginForm.hidden');
  await page.js('pin.value = "test-teacher-pin"; loginForm.requestSubmit()');
  await page.until("lastLoadedAt > 0 && !loadingSummary");
  await page.js('document.querySelector("[data-view=archive]").click()');
}

async function downloadJournal(page) {
  const downloads = mkdtempSync(join(temp, "downloads-"));
  async function upload(filename) {
    const { root } = await page.call("DOM.getDocument", { depth: 1 });
    const { nodeId } = await page.call("DOM.querySelector", { nodeId: root.nodeId, selector: "#board-import" });
    await page.call("DOM.setFileInputFiles", { files: [join(downloads, filename)], nodeId });
  }
  await page.call("Page.setDownloadBehavior", { behavior: "allow", downloadPath: downloads });
  for (const [id, file] of [["backup-json", "backup.json"], ["export-csv", "attempts.csv"], ["export-json", "attempts.json"]]) {
    await page.js(`document.getElementById("${id}").click()`);
    const path = join(downloads, file);
    for (let i = 0; i < 100 && !existsSync(path); i++) await pause(100);
    assert(existsSync(path), "Missing journal download " + file);
  }
  const incomplete = JSON.parse(readFileSync(join(downloads, "backup.json"), "utf8"));
  if (incomplete.control_files.length) {
    incomplete.control_files.pop();
    writeFileSync(join(downloads, "incomplete.json"), JSON.stringify(incomplete));
  }
  return upload;
}

async function checkLargeCopy(page) {
  const source = await startServer("large"), target = await startServer("receiver");
  await page.visit(source + "/teacher");
  await login(page);
  const upload = await downloadJournal(page);
  await page.visit(target + "/teacher");
  await login(page);
  await page.js(`
    window.confirm = () => true;
    window.wireSizes = [];
    window.network = fetch;
    window.fetch = (url, opts) => {
      if (url === "/api/teacher/restore.json") wireSizes.push([opts.body.type, opts.body.size]);
      return network(url, opts);
    };
    const invalid = new DataTransfer();
    invalid.items.add(new File([new Uint8Array([0xff])], "invalid.csv"));
    importInput.files = invalid.files;
    importInput.dispatchEvent(new Event("change"));
  `);
  await page.until('!importOpen.disabled && importNote.textContent.includes("UTF-8")');
  await upload("backup.json");
  await page.until('!restoreNote.hidden && board.classList.contains("hidden")');
  assert(await page.js('wireSizes.length === 1 && wireSizes[0][0] === "application/gzip" && wireSizes[0][1] <= 8000000'));
  await login(page);
  assert.equal(await page.js("summary.total_attempts"), 300);
  assert(await page.js(`fetch("/api/teacher/backup.json", {method:"POST", headers:csrfHeaders()})
    .then(r => r.blob()).then(async blob => {
      const rows = JSON.parse(await blob.text()).attempts;
      return blob.size > 8000000 && rows.length === 300 && rows.every((row,i) =>
        row.code === "# пример " + i + " " + "x".repeat(29000) + "\\nprint(12)");
    })`));
  console.log("ok  large backup sent compressed, all 300 programs identical, invalid UTF-8 rejected");
}

async function transferJournal(page, source, target) {
  await page.visit(source + "/teacher");
  await login(page);
  const upload = await downloadJournal(page);
  await page.visit(target + "/teacher");
  await login(page);
  await page.js("window.confirm = () => true");
  await page.call("Emulation.setDeviceMetricsOverride", { width: 320, height: 566, deviceScaleFactor: 1, mobile: true });
  await page.js('importOpen.scrollIntoView({block:"center"})');
  await upload("incomplete.json");
  await page.until('!importOpen.disabled && importNote.textContent.includes("нет файла контрольной")');
  await page.until(`importNote.getBoundingClientRect().top >= 0 && importNote.getBoundingClientRect().bottom <= innerHeight
    && importNote.closest(".archive-row").contains(importOpen) && document.documentElement.scrollWidth <= 320`);
  assert(await page.js('stats.hidden && document.getElementById("board-filters").hidden'));
  await page.js('document.getElementById("tab-journal").click()');
  assert(await page.js('!stats.hidden && boardSearch.offsetWidth && !importNote.offsetWidth'));
  await page.js('document.getElementById("tab-archive").click()');
  await page.call("Emulation.clearDeviceMetricsOverride", {});
  await page.js("loadSummary()");
  assert(await page.js('!board.classList.contains("hidden") && summary.total_attempts === 0 && !summary.students.length'));
  console.log("ok  an incomplete control backup is refused without modifying the journal or ending the teacher session");
  for (let i = 0; i < 2; i++) {
    await upload("backup.json");
    await page.until('!restoreNote.hidden && board.classList.contains("hidden")');
    await login(page);
    assert.equal(await page.js("summary.total_attempts"), 2);
  }
  for (const file of ["attempts.csv", "attempts.json"]) {
    await page.js("clearNote()");
    await upload(file);
    await page.until('!importOpen.disabled && importNote.textContent.includes("Пропущено — 2")');
    assert.equal(await page.js("summary.total_attempts"), 2);
  }
  console.log("ok  CSV and JSON files download and reimport without duplicates");
  await page.js('document.querySelector("[data-view=controls]").click(); document.querySelector("[data-control]").click()');
  await page.until('attemptBox.querySelectorAll(".control-code").length === 10');
  assert(await page.js(`[...attemptBox.querySelectorAll(".control-question summary")].every(node =>
    node.textContent === "Условие при сдаче")`));
  assert(await page.js(`[...attemptBox.querySelectorAll(".control-question a")].every(node =>
    new URL(node.href).searchParams.get("v")?.length === 64)`));
  assert.deepEqual(await page.js(`Promise.all([...attemptBox.querySelectorAll(".control-question a")].map(async node => {
    const response = await fetch(node.href);
    return response.ok && (await response.text()).trim().split("\\n").length > 4000;
  }))`), [true, true]);
  assert.deepEqual(await page.js(`[...attemptBox.querySelectorAll(".control-question")].map(node => {
    if (!node.open) return "closed";
    return node.innerText.includes("Задание 21") ? "game" : node.querySelector("a") ? "file" : "plain";
  }).sort()`), ["file", "file", "game", "game", ...Array(6).fill("plain")]);
  // A wide table behind a fixed drawer can zoom out the entire phone page.
  for (const width of [320, 390, 768]) {
    await page.call("Emulation.setDeviceMetricsOverride", { width, height: 820, deviceScaleFactor: 1, mobile: true });
    await page.until(`innerWidth === ${width} && document.documentElement.scrollWidth <= ${width}
      && attemptBox.scrollWidth <= attemptBox.clientWidth + 1
      && [...document.querySelectorAll(".control-board, .control-question")].every(node =>
        node.scrollWidth <= node.clientWidth + 1)`);
  }
  await page.call("Emulation.clearDeviceMetricsOverride", {});
  assert(await page.js(`[...attemptBox.querySelectorAll(".control-code")].every((block,i) =>
    block.textContent === ("#" + "я".repeat(29978) + "\\nprint(" + i + ")").padEnd(30000, " "))`));
  assert.deepEqual(await page.js('[...attemptBox.querySelectorAll(".control-input pre")].map(el => el.textContent === "ф".repeat(8000))'), Array(10).fill(true));
  await page.js('attemptBox.querySelector(".control-question a").closest("li").querySelector("[data-check-output]").click()');
  await page.until('!reviewRun && [...attemptBox.querySelectorAll(".control-check")].some(el => el.querySelector("span").textContent.includes("заполнение"))');
  console.log("ok  backup upload twice, two attempts, all ten programs identical");
}

async function checkTeacherStatements(send) {
  const site = await startServer("statements");
  const { browserContextId } = await send("Target.createBrowserContext");
  const page = await openTab(send, browserContextId);
  await page.visit(site + "/teacher");
  await login(page);
  await page.js('document.getElementById("tab-journal").click()');
  async function review(id) {
    await page.js(`closeDrawer(); grid.querySelector('td.cell[data-problem="${id}"]').click()`);
    await page.until('attemptBox.querySelector(".practice-question[open] .review-statement")?.innerText');
  }
  await review("sum-two");
  assert.deepEqual(await page.js('[...attemptBox.querySelectorAll(".example code")].map(el => el.innerText)'), ["2 3", "5", "-4 10", "6"]);
  await page.js('attemptBox.querySelector(".history-item:not(.active)").click()');
  await page.until('document.getElementById("attempt-code")?.innerText === "print(0)"');
  assert(await page.js('attemptBox.querySelector(".review-statement").innerText.includes("два целых числа")'));
  await review("ege2-283");
  assert.equal(await page.js('attemptBox.querySelector(".statement-table table").rows.length'), 4);
  await review("ege1-181");
  await page.until('attemptBox.querySelector(".file-images img")?.naturalWidth > 0');
  await review("ege3-153");
  assert.deepEqual(await page.js(`Promise.all([...attemptBox.querySelectorAll(".file-box a")].map(async link =>
    (await fetch(link.href)).ok))`), [true, true, true]);
  await review("ege12-395");
  assert(await page.js('attemptBox.querySelector(".statement-table th[scope=row]").textContent === "q0"'));
  for (const width of [1280, 768, 390, 320]) {
    await page.call("Emulation.setDeviceMetricsOverride", { width, height: 820, deviceScaleFactor: 1, mobile: width < 600 });
    assert(await page.js(`(() => {
      const question = attemptBox.querySelector(".practice-question").getBoundingClientRect();
      const code = document.getElementById("attempt-code").getBoundingClientRect();
      return attemptBox.scrollWidth <= attemptBox.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth
        && (innerWidth >= 900 ? question.right <= code.left : question.bottom <= code.top);
    })()`));
  }
  await page.js('attemptBox.querySelector(".practice-question summary").click()');
  assert(await page.js('!attemptBox.querySelector(".practice-question").open && document.getElementById("attempt-code").innerText === "print(0)"'));
  await send("Target.disposeBrowserContext", { browserContextId });
  console.log("ok  teacher reads the full task alongside code, including examples, tables, diagrams and data files");
}

async function checkTeacherOutput(send) {
  const site = await startServer("comparison");
  const profile = (await send("Target.createBrowserContext")).browserContextId;
  const page = await openTab(send, profile);
  await page.visit(site + "/control");
  await page.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Сверка вывода";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-pass";
    document.getElementById("account-form").requestSubmit();
  `);
  await page.until("tokenKey && !els.start.disabled");
  await page.js("els.start.click()");
  await page.until("examLive() && tasks.length === 10");
  await page.js(`{
    const fill = (i, answers, source, input = "") => {
      showTask(i);
      [...els.taskView.querySelectorAll("input[name]")].forEach((el,k) => {
        el.value = answers[k];
        el.dispatchEvent(new Event("input", {bubbles:true}));
      });
      els.stdin.value = input;
      els.stdin.dispatchEvent(new Event("input"));
      editor.setValue(source);
    };
    const plain = tasks.flatMap((t, i) => !t.parts && !t.file ? [i] : []);
    fill(plain[0], ["32"], "print(sum(map(int, input().split())))", "13 28");
    fill(plain[1], ["1"], "print(1//0)");
    fill(plain[2], ["5"], "print('<b>5</b>')");
    fill(plain[3], ["7"], "a=7");
    fill(plain[4], ["2"], "while True: pass");
    fill(tasks.findIndex(t => t.parts), ["3", "11 12", "19"], "print(3, 11, 12, 19)");
    window.confirm = () => true;
    els.handIn.click();
  }`);
  await page.until("finished && locked");
  await page.visit(site + "/teacher");
  await login(page);
  await page.js('document.getElementById("tab-controls").click(); document.querySelector("[data-control]").click()');
  await page.until('attemptBox.querySelector(".control-code")');
  await page.js(`
    window.findRow = s => [...attemptBox.querySelectorAll(".control-code")].find(el => el.textContent.includes(s)).closest("li");
    window.check = s => findRow(s).querySelector("[data-check-output]").click();
    window.readCheck = s => {
      const box = findRow(s).querySelector(".control-check");
      return [box.querySelector("span").textContent, box.querySelector("pre").textContent.trim()];
    };
    findRow("print(sum").querySelector(".control-input summary").click();
  `);
  assert.equal(await page.js('findRow("print(sum").querySelector(".control-input pre").innerText'), "13 28");
  for (const [source, message, printed] of [
    ["print(sum", "отличается", "41"], ["print(1//0)", "Ошибка в строке 1"],
    ["<b>5", "вручную", "<b>5</b>"], ["a=7", "ничего", ""], ["print(3,", "совпал", "3 11 12 19"],
  ]) {
    await page.js(`check(${JSON.stringify(source)})`);
    await page.until("!reviewRun");
    const [label, output] = await page.js(`readCheck(${JSON.stringify(source)})`);
    assert(label.includes(message), label);
    if (printed !== undefined) assert.equal(output, printed);
  }
  assert(await page.js('!findRow("<b>5").querySelector("pre b")'));
  await page.js('check("while True")');
  await page.until("!!reviewRun");
  await page.js('check("while True")');
  await page.until('!reviewRun && readCheck("while True")[0].includes("остановлен")');
  await page.call("Emulation.setDeviceMetricsOverride", { width: 320, height: 760, deviceScaleFactor: 1, mobile: true });
  await page.until("document.documentElement.scrollWidth <= innerWidth && attemptBox.scrollWidth <= attemptBox.clientWidth + 1");
  await send("Target.disposeBrowserContext", { browserContextId: profile });
  console.log("ok  teacher replays submitted inputs, grouped numbers, different output, errors, plain text and cancellation");
}

async function checkLogout(first, second, site) {
  await second.visit(site + "/teacher");
  await second.until("lastLoadedAt > 0");
  await second.js(`
    window.realFetch = fetch;
    window.fetch = (url, opts) => url === "/api/teacher/logout" ? Promise.reject(Error("offline")) : realFetch(url, opts);
    logout.click();
  `);
  await second.until('!retryLogout.hidden && !retryLogout.disabled');
  await first.until('board.classList.contains("hidden") && !attemptBox.textContent && !retryLogout.hidden');
  await first.js("window.oldDocument = true");
  await first.call("Page.reload", { ignoreCache: true });
  await first.until('!window.oldDocument && !retryLogout.hidden && loginForm.hidden');
  await second.js("window.fetch = realFetch; retryLogout.click()");
  await first.until("retryLogout.hidden && !loginForm.hidden");
  assert(await second.js('fetch("/api/teacher/me").then(r => r.json()).then(data => data.ok === false)'));
  console.log("ok  disconnected logout, two tabs and session revocation");
}

async function checkTeacherStart(page, site) {
  await page.call("Page.enable");
  const script = await page.call("Page.addScriptToEvaluateOnNewDocument", { source: `
    window.realFetch = fetch;
    window.loginCount = 0;
    let firstCheck = true;
    window.fetch = async (url, opts) => {
      if (url === "/api/teacher/login") loginCount++;
      if (url === "/api/teacher/me" && firstCheck) {
        firstCheck = false;
        const old = await realFetch(url, opts);
        await new Promise(resolve => window.resumeCheck = resolve);
        return old;
      }
      if (url === "/api/problems") throw Error("offline");
      return realFetch(url, opts);
    };
  ` });
  await page.visit(site + "/teacher");
  await page.until('typeof resumeCheck === "function"');
  await page.call("Page.removeScriptToEvaluateOnNewDocument", script);
  await page.js('pin.value = "test-teacher-pin"; loginForm.requestSubmit(); loginForm.requestSubmit()');
  await page.until('!journalStatus.hidden && !journalRetry.hidden');
  assert(await page.js('loginCount === 1 && board.classList.contains("hidden") && !!logout.getClientRects().length'));
  await page.js(`
    window.fetch = (url, opts) => url.startsWith("/api/teacher/summary") ? Response.json({}) : realFetch(url, opts);
    journalRetry.click()
  `);
  await page.until('!journalStatus.hidden && !journalRetry.hidden');
  assert(await page.js('!lastLoadedAt && board.classList.contains("hidden")'));
  await page.js('window.fetch = realFetch; journalRetry.click()');
  await page.until('lastLoadedAt && !loadingSummary && journalStatus.hidden && !board.classList.contains("hidden")');
  await page.js('resumeCheck()');
  await pause(150);
  assert(await page.js('!board.classList.contains("hidden") && loginPanel.classList.contains("hidden") && !pin.value'));
  console.log("ok  delayed initial session check, duplicate submit, offline catalog and invalid summary");
}

async function checkCookieFallback(first, second, site) {
  for (const page of [first, second]) {
    await page.call("Page.enable");
    await page.call("Page.addScriptToEvaluateOnNewDocument", { source: `
      Object.defineProperty(window, "localStorage", { get() { throw Error("blocked"); } });
      window.BroadcastChannel = undefined;
    ` });
  }
  await first.js("window.oldDocument = true");
  await first.call("Page.reload", { ignoreCache: true });
  await first.until('!window.oldDocument && lastLoadedAt && !teacherChannel');
  await second.visit(site + "/teacher");
  await second.until("lastLoadedAt && !teacherChannel");
  await second.call("Page.bringToFront");
  await first.until("document.hidden");
  await second.js(`
    window.network = fetch;
    window.fetch = (url, opts) => url === "/api/teacher/logout" ? Promise.reject(Error("offline")) : network(url,opts);
    logout.click();
  `);
  await second.until('!retryLogout.hidden && !retryLogout.disabled');
  await first.call("Page.bringToFront");
  await first.until('!document.hidden && !retryLogout.hidden && !lastLoadedAt && !board.getClientRects().length');
  await first.js('retryLogout.click()');
  await first.until('!loginForm.hidden && retryLogout.hidden');
  await second.call("Page.bringToFront");
  await second.until('!document.hidden && !loginForm.hidden && retryLogout.hidden && !board.getClientRects().length');
  await second.js("window.oldDocument = true");
  await second.call("Page.reload", { ignoreCache: true });
  await second.until('!window.oldDocument && document.readyState === "complete" && !loginForm.hidden && retryLogout.hidden');
  assert(await second.js('fetch("/api/teacher/me").then(r=>r.json()).then(data=>!data.ok)'));
  console.log("ok  cookie fallback, teacher retry from a different tab, sign-in form after reload");

  await first.visit(site + "/#sum-two");
  await first.js(`
    document.getElementById("student").value = "Пример";
    document.getElementById("student-password").value = "test-pass";
    document.getElementById("account-form").requestSubmit();
  `);
  await first.until('studentAccount.loggedIn() && currentProblem?.id === "sum-two"');
  await first.js('editor.setValue("print(9701)")');
  await second.visit(site + "/playground");
  await second.until('studentAccount.loggedIn() && document.getElementById("account-logout").getClientRects().length');
  assert.equal(await second.js('document.getElementById("account-name").textContent'), "Пример");
  await second.call("Page.bringToFront");
  await first.until("document.hidden");
  await second.js(`
    window.network = fetch;
    window.fetch = (url, opts) => url === "/api/student/logout" ? Promise.reject(Error("offline")) : network(url,opts);
    document.getElementById("account-logout").click();
  `);
  await second.until('document.getElementById("retry-student-logout")?.disabled === false');
  await first.call("Page.bringToFront");
  await first.until('studentAccount.closing() && !document.querySelector(".CodeMirror").getClientRects().length');
  await first.js('window.oldDocument = true; document.getElementById("retry-student-logout").click()');
  await first.until('!window.oldDocument && editor && !studentAccount.loggedIn()');
  await second.call("Page.bringToFront");
  await second.until('!document.hidden && !studentAccount.closing() && !studentAccount.loggedIn() && document.readyState === "complete"');
  assert(await first.js('!editor.getValue().includes("9701")'));
  assert(await second.js('fetch("/api/student/me").then(r=>r.json()).then(data=>!data.ok)'));
  console.log("ok  cookie fallback, student editor hidden and retry from a different tab");
}

async function checkAccounts(page, site) {
  await page.visit(site + "/teacher");
  await login(page);
  await page.js(`
    document.getElementById("tab-journal").click();
    window.firstId = summary.students.find(p => p.attempts === 3).id;
    window.secondId = summary.students.find(p => p.attempts === 4).id;
    window.cellFor = id => [...grid.querySelectorAll("td.cell[data-student-id]")].find(td => td.dataset.studentId === id);
  `);
  assert.equal(await page.js('cellFor(firstId).querySelector(".solution-view-mark").textContent'), "решение ×1");
  assert.equal(await page.js('cellFor(secondId).querySelector(".solution-view-mark").textContent'), "решение ×201");
  await page.js(`
    document.getElementById("tab-now").click();
    [...document.querySelectorAll("#now [data-open-cell]")].find(b => b.dataset.studentId === firstId).click();
  `);
  await page.until('attemptBox.textContent.includes("print(501)")');
  assert.equal(await page.js('attemptBox.querySelectorAll(".history-item").length'), 3);
  assert(await page.js('!attemptBox.textContent.includes("print(502)")'));
  await page.js('attemptBox.querySelector("[data-close-drawer]").click(); document.getElementById("tab-accounts").click()');
  await page.until("accountsCache.length === 2");
  for (const width of [1280, 768, 390, 320]) {
    await page.call("Emulation.setDeviceMetricsOverride", { width, height: 820, deviceScaleFactor: 1, mobile: width < 600 });
    assert(await page.js(`
      document.documentElement.scrollWidth <= innerWidth && accountList.scrollWidth <= accountList.clientWidth &&
      [...document.querySelectorAll("#view-accounts input, #view-accounts button")].every(el => {
        const rect = el.getBoundingClientRect();
        return rect.width && rect.left >= 0 && rect.right <= innerWidth;
      })
    `), "Account forms must fit at " + width + "px");
  }
  await page.js(`
    window.createAccount = name => {
      document.getElementById("account-create-name").value = name;
      document.getElementById("account-create-password").value = "test-new";
      accountCreate.requestSubmit();
    };
    createAccount("Тёзка");
  `);
  await page.until('accountNote.textContent.includes("занято") && !savingAccount');
  assert(await page.js('accountsCache.length === 2 && accountsCache.every(a => a.duplicate && !a.has_password)'));
  await page.js(`
    window.formFor = id => [...accountList.querySelectorAll("[data-account-reset]")].find(f => f.dataset.studentId === id);
    const form = formFor(secondId);
    form.elements.namedItem("new_name").value = "Ученик Б";
    form.elements.namedItem("password").value = "test-changed";
    window.confirm = text => { window.promptText = text; return false; };
    form.requestSubmit();
  `);
  assert(await page.js('promptText.includes("Ученик Б") && promptText.includes(accountsCache.find(a => a.student_id === secondId).label) && !savingAccount'));
  await page.js('window.confirm = () => true; formFor(secondId).requestSubmit()');
  await page.until('!savingAccount && summary.students.some(p => p.id === secondId && p.name === "Ученик Б")');
  assert(await page.js('accountsCache.some(a => a.student_id === firstId && a.name === "Тёзка" && !a.has_password && !a.duplicate && a.attempts === 3)'));
  assert(await page.js('accountsCache.some(a => a.student_id === secondId && a.has_password && a.attempts === 4)'));
  assert(await page.js('!formFor(firstId).elements.namedItem("new_name") && !formFor(secondId).elements.namedItem("password").value'));
  await page.js('createAccount("Новый ученик")');
  await page.until('accountsCache.length === 3 && !savingAccount');
  await page.call("Emulation.clearDeviceMetricsOverride");
  const expectedId = await page.js("secondId");
  await page.visit(site + "/#sum-two");
  await page.js(`
    document.getElementById("student").value = "Ученик Б";
    document.getElementById("student-password").value = "test-changed";
    document.getElementById("account-form").requestSubmit();
  `);
  await page.until('studentAccount.loggedIn() && currentProblem?.id === "sum-two"');
  const pupil = await page.js('fetch("/api/student/me").then(r => r.json())');
  assert.equal(pupil.student_id, expectedId);
  assert.equal(pupil.progress.attempts, 4);
  console.log("ok  separate namesakes, all solution views, attempt history, account creation and targeted password change");
  return expectedId;
}

async function mergeClassrooms(page, source, target, expectedId) {
  await page.visit(source + "/teacher");
  await page.until("lastLoadedAt > 0 && !loadingSummary");
  await page.js('document.getElementById("tab-archive").click()');
  const upload = await downloadJournal(page);
  await page.visit(target + "/teacher");
  await login(page);
  const localId = await page.js("summary.students[0].id");
  await upload("attempts.csv");
  await page.until('!importOpen.disabled && summary.total_attempts === 8');
  assert.equal(await page.js("summary.total_students"), 3);
  await page.js('clearNote(); window.confirm = () => true');
  await upload("attempts.json");
  await page.until('!importOpen.disabled && importNote.textContent.includes("Пропущено — 7")');
  await page.call("Emulation.setDeviceMetricsOverride", { width: 320, height: 660, deviceScaleFactor: 1, mobile: true });
  await upload("backup.json");
  await page.until("importLogins.open");
  assert(await page.js('importFields.textContent.includes("Ученик Б · 4 попытки") && importLogins.scrollWidth <= importLogins.clientWidth'));
  await page.js('document.getElementById("import-cancel").click()');
  await page.until('!importOpen.disabled && importNote.textContent.includes("отменена")');
  assert(await page.js('!importFields.children.length && summary.total_attempts === 8 && !board.classList.contains("hidden")'));
  await upload("backup.json");
  await page.until("importLogins.open");
  await page.js(`
    window.renameIncoming = text => {
      const input = importFields.querySelector("input");
      input.value = text;
      input.dispatchEvent(new Event("input"));
      importLogins.querySelector("button[type=submit]").click();
    };
    renameIncoming("  ученик б ");
  `);
  assert(await page.js('importLogins.open && !importFields.querySelector("input").validity.valid'));
  await page.js('renameIncoming("Ученик В")');
  await page.until('!restoreNote.hidden && board.classList.contains("hidden")');
  assert(await page.js('restoreNote.textContent.includes("Дополнено попыток — 7")'));
  await page.call("Emulation.clearDeviceMetricsOverride");
  await login(page);
  assert.equal(await page.js("summary.total_attempts"), 8);
  await page.js('document.getElementById("tab-journal").click()');
  for (const [id, name, count, code] of [[localId, "Ученик Б", 1, 503], [expectedId, "Ученик В", 4, 502]]) {
    assert.equal(await page.js(`summary.students.find(p => p.id === "${id}").name`), name);
    await page.js(`grid.querySelector('td[data-student-id="${id}"]').click()`);
    await page.until(`attemptBox.textContent.includes("print(${code})")`);
    assert.equal(await page.js('attemptBox.querySelectorAll(".history-item").length'), count);
    await page.js('attemptBox.querySelector("[data-close-drawer]").click()');
  }
  // The downloaded file is unchanged and remains safe to import again.
  await page.js('document.getElementById("tab-archive").click()');
  await upload("backup.json");
  await page.until('!restoreNote.hidden && !importLogins.open');
  assert(await page.js('restoreNote.textContent.includes("Добавлено записей — 0")'));
  await page.visit(target + "/#sum-two");
  for (const [id, name, password, count] of [[localId, "Ученик Б", "test-local", 1], [expectedId, "Ученик В", "test-changed", 4]]) {
    await page.js(`
      document.getElementById("student").value = "${name}";
      document.getElementById("student-password").value = "${password}";
      document.getElementById("account-form").requestSubmit();
    `);
    await page.until('studentAccount.loggedIn() && currentProblem?.id === "sum-two"');
    const pupil = await page.js('fetch("/api/student/me").then(r => r.json())');
    assert.equal(pupil.student_id, id);
    assert.equal(pupil.progress.attempts, count);
    await page.js('window.beforeExit = true; document.getElementById("account-logout").click()');
    await page.until('!window.beforeExit && editor && !studentAccount.loggedIn()');
  }
  console.log("ok  CSV then JSON then full backup, cancel and retry, separate logins with original passwords");
}

async function checkRevocation(send, site) {
  // Isolated browser contexts do not share cookies, storage or BroadcastChannel.
  const profile = async () => (await send("Target.createBrowserContext")).browserContextId;
  const studentProfile = await profile(), teacherProfile = await profile();
  const student = await openTab(send, studentProfile);
  async function signIn(password) {
    await student.js(`
      document.getElementById("student").value = "Ученик Б";
      document.getElementById("student-password").value = "${password}";
      document.getElementById("account-form").requestSubmit();
    `);
    await student.until('studentAccount.loggedIn() && currentProblem?.id === "sum-two"');
  }
  await student.visit(site + "/#sum-two");
  await signIn("test-local");
  await student.js(`
    editor.setValue("print(87654321)");
    window.oldDocument = true;
    window.realFetch = fetch;
    window.fetch = (url, opts) => {
      if (url !== "/api/student/me?session_only=1") return realFetch(url, opts);
      window.offlineProbe = true;
      return Promise.reject(Error("offline"));
    };
  `);
  await student.until('loadSavedCode("sum-two")?.includes("87654321")');
  const teacher = await openTab(send, teacherProfile);
  await teacher.visit(site + "/teacher");
  await login(teacher);
  await teacher.js('boardAuto.checked = false; boardAuto.dispatchEvent(new Event("change")); document.getElementById("tab-accounts").click()');
  await teacher.until('accountsCache.length > 0');
  const studentCover = await openTab(send, studentProfile);
  await studentCover.call("Page.bringToFront");
  await student.until("document.hidden");
  await teacher.js(`
    const form = accountList.querySelector('[data-account-reset="Ученик Б"]');
    form.elements.namedItem("password").value = "test-reset";
    form.requestSubmit();
  `);
  await teacher.until('!savingAccount && accountNote.textContent.includes("обновлён")');
  await student.call("Page.bringToFront");
  await student.until('!document.hidden && window.offlineProbe');
  assert(await student.js('studentAccount.loggedIn() && editor.getValue().includes("87654321")'));
  await student.js('window.fetch = realFetch; window.dispatchEvent(new Event("online"))');
  await student.until('!window.oldDocument && editor && currentProblem?.id === "sum-two" && !studentAccount.loggedIn()');
  assert(await student.js('!editor.getValue().includes("87654321") && !document.getElementById("account-name").textContent'));
  await signIn("test-reset");
  await student.until('editor.getValue().includes("87654321")');
  console.log("ok  remote password change, offline return, revoked session and original draft after fresh login");

  const restoreProfile = await profile();
  const restoring = await openTab(send, restoreProfile);
  await restoring.visit(site + "/teacher");
  await login(restoring);
  const upload = await downloadJournal(restoring);
  const teacherCover = await openTab(send, teacherProfile);
  await teacherCover.call("Page.bringToFront");
  await teacher.until("document.hidden && !boardAuto.checked && accountsCache.length");
  await restoring.js("window.confirm = () => true");
  await upload("backup.json");
  await restoring.until("!restoreNote.hidden");
  await teacher.call("Page.bringToFront");
  await teacher.until('!document.hidden && !loginForm.hidden && !loginPanel.classList.contains("hidden") && board.classList.contains("hidden")');
  assert(await teacher.js('!accountsCache.length && !accountList.textContent && !grid.textContent'));
  for (const browserContextId of [studentProfile, teacherProfile, restoreProfile]) {
    await send("Target.disposeBrowserContext", { browserContextId });
  }
  console.log("ok  remote restore ends the teacher session even with automatic refresh disabled");
}

async function checkPractice(send, site, otherSite) {
  // Model visible windows on different computers, even in headless Chrome.
  const profiles = [];
  const tab = async () => {
    const profile = (await send("Target.createBrowserContext")).browserContextId;
    profiles.push(profile);
    const page = await openTab(send, profile);
    await page.call("Emulation.setFocusEmulationEnabled", { enabled: true });
    return page;
  };
  const student = await tab();
  await student.visit(site + "/#sum-two");
  await student.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Тренировка";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-live";
    document.getElementById("account-form").requestSubmit();
  `);
  await student.until('studentAccount.loggedIn() && currentProblem?.id === "sum-two" && assistAllowed()');
  await student.js('editor.setValue("print(39)"); editor.replaceRange("0", {line: 0, ch: 8}); els.run.click()');
  await student.until('!els.run.disabled && !!els.result.textContent');
  await student.js('document.querySelector(".dbg-start").click()');
  await student.until('!document.querySelector(".dbg-continue").disabled');
  const lab = await tab();
  await lab.visit(site + "/playground");
  await lab.js('code.setValue("print(91)"); run.click()');
  await lab.until('output.textContent.trim() === "91"');
  const guest = await tab();
  await guest.visit(site + "/#sum-two");
  await guest.until('currentProblem?.id==="sum-two" && !!els.coach.offsetWidth');
  await guest.js('editor.setValue("print(81)")');
  const paper = await tab();
  await paper.visit(site + "/control");
  await paper.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Вариант";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-live";
    document.getElementById("account-form").requestSubmit();
  `);
  await paper.until("tokenKey && !els.start.disabled");
  const teacher = await tab();
  await teacher.visit(site + "/teacher");
  await login(teacher);
  const otherTeacher = await tab();
  await otherTeacher.visit(site + "/teacher");
  await login(otherTeacher);
  await teacher.js(`
    boardAuto.checked = false;
    boardAuto.dispatchEvent(new Event("change"));
    window.realFetch = fetch;
    window.fetch = async (url, opts) => {
      const response = await realFetch(url, opts);
      if (url.startsWith("/api/teacher/summary")) {
        await new Promise(resolve => window.releaseSummary = resolve);
      }
      return response;
    };
    boardRefresh.click();
  `);
  await teacher.until('typeof releaseSummary === "function"');
  async function toggle(open) {
    await teacher.js("practiceToggle.click()");
    await teacher.until('!practiceToggle.disabled && practiceToggle.dataset.open === "' + Number(open) + '"');
  }
  async function show(page, open) {
    await page.call("Page.bringToFront");
    await page.js('window.dispatchEvent(new Event("focus"))');
    await page.until('document.querySelector(".practice-notice").hidden === ' + open);
    assert.equal(await page.js('!!document.querySelector("#main").offsetWidth'), open);
  }
  await toggle(false);
  const independent = await fetch(otherSite + "/api/site");
  assert.equal((await independent.json()).practice, true, "unrelated classroom must stay open");
  await teacher.js("window.fetch = realFetch; releaseSummary()");
  await teacher.until("!boardRefresh.disabled");
  assert.equal(await teacher.js("practiceToggle.dataset.open"), "0");
  await otherTeacher.js("boardRefresh.click()");
  await otherTeacher.until('!boardRefresh.disabled && practiceToggle.dataset.open === "0"');
  console.log("ok  a delayed journal response cannot undo a switch and another teacher sees it on refresh");
  // No focus, reload or channel event. The visible tab must notice by itself.
  await student.until('!document.querySelector(".practice-notice").hidden');
  await show(student, false);
  assert(await student.js('!els.result.textContent && !els.coach.offsetWidth && !els.ideaList.textContent && document.querySelector(".dbg").hidden'));
  await show(guest, false);
  assert(await guest.js('!els.coach.offsetWidth && !els.statement.offsetWidth'));
  await show(lab, false);
  assert(await lab.js('!output.textContent.includes("91") && run.disabled'));
  await lab.js(`
    window.realFetch = fetch;
    window.fetch = () => Promise.reject(Error("offline"));
    document.querySelector(".practice-notice button").click();
  `);
  await lab.until('document.querySelector(".practice-notice").textContent.includes("Не удалось связаться")');
  assert(await lab.js('!run.offsetWidth && code.getValue() === "print(91)"'));
  await paper.call("Page.bringToFront");
  await paper.js('window.dispatchEvent(new Event("focus"))');
  await paper.until("els.tasksLink.hidden");
  await paper.js("els.start.click()");
  await paper.until("examLive() && tasks.length === 10");
  await paper.js('editor.setValue("print(74)"); els.run.click()');
  await paper.until('els.output.textContent.trim() === "74"');
  await paper.js('document.querySelector(".dbg-start").click()');
  await paper.until('!document.querySelector(".dbg-continue").disabled');
  await paper.js('document.querySelector(".dbg-continue").click()');
  await paper.until('document.querySelector(".dbg-terminal pre").textContent.trim()==="74"');
  console.log("ok  live practice closure hides help and suspends the sandbox, control run and debugger stay available");
  await teacher.call("Page.bringToFront");
  await teacher.js('document.getElementById("tab-controls").click(); boardRefresh.click()');
  await teacher.until('!boardRefresh.disabled && !boardAuto.checked && document.querySelector(".control-live [data-control-deadline]")');
  const clocks = 'Array.from(document.querySelectorAll("[data-control-deadline]"), node => node.textContent)';
  const [stamp, initial] = await teacher.js('[lastLoadedAt, ' + clocks + '[0]]');
  assert.match(initial, /^0[0-4]:[0-5]\d:[0-5]\d$/);
  await teacher.until(clocks + '.every(time => time < ' + JSON.stringify(initial) + ')');
  const times = await teacher.js(clocks);
  assert.deepEqual(times, [times[0], times[0]]);
  assert(await teacher.js("Number.isFinite(summary.now) && lastLoadedAt === " + stamp));
  console.log("ok  both teacher countdowns tick while journal refresh is disabled");
  await toggle(true);
  await otherTeacher.js("boardRefresh.click()");
  await otherTeacher.until('!boardRefresh.disabled && practiceToggle.dataset.open === "1"');
  await paper.call("Page.bringToFront");
  await paper.js('window.dispatchEvent(new Event("focus"))');
  await paper.until('!els.tasksLink.hidden && examLive()');
  await lab.js('window.fetch = realFetch; window.dispatchEvent(new Event("online"))');
  await show(lab, true);
  await lab.js("run.click()");
  await lab.until('output.textContent.trim() === "91"');
  await show(guest, true);
  await guest.until('!!els.coach.offsetWidth && editor.getValue() === "print(81)"');
  await show(student, true);
  await student.until('assistAllowed() && !els.run.disabled && editor.getValue() === "print(390)"');
  await student.js("editor.undo()");
  assert.equal(await student.js("editor.getValue()"), "print(39)");
  console.log("ok  reopening restores the control link, guest and pupil drafts, undo and sandbox execution");

  // Start without a BroadcastChannel event or a tutor request in this tab.
  await student.js('window.testPaper = pingExam("start", {topic:"ввод-вывод"})');
  assert(await student.js("testPaper.then(exam => !!exam?.id)"));
  await student.js('window.dispatchEvent(new Event("focus"))');
  await student.until('!els.practiceLock.hidden && !assistAllowed() && !els.result.textContent');
  assert(await student.js('!document.querySelector("#main").hidden && !els.run.disabled'));
  assert(await student.js('testPaper.then(exam => pingExam("leave", {exam_id: exam.id})).then(Boolean)'));
  await student.js('window.dispatchEvent(new Event("online"))');
  await student.until('assistAllowed() && els.practiceLock.hidden && editor.getValue() === "print(39)"');
  for (const browserContextId of profiles) await send("Target.disposeBrowserContext", { browserContextId });
  console.log("ok  out-of-tab assessment locks help without a tutor request and preserves edits");
}

async function checkFieldsBeforeHandIn(page) {
  await page.js(`
    window.gameIndex = tasks.findIndex(t => t.parts);
    showTask(gameIndex);
    editor.setValue("# строка 1\\nreturn 2");
    const fill = (part, value) => {
      const field = els.taskView.querySelector('[data-part="' + part + '"]');
      field.value = value;
      field.dispatchEvent(new Event("input", { bubbles: true }));
    };
    fill("19", "0");
    fill("20", "9 1");
    els.checkFields.click();
  `);
  await page.until('els.fieldItems.textContent.includes("строка 2") && !els.checkFields.disabled');
  assert(await page.js('examLive() && !locked && els.fieldItems.textContent.includes("по возрастанию")'));
  assert(await page.js('els.switcher.querySelector("[aria-pressed=true]").title.includes("2 из 3") && !!els.fieldItems.querySelector(".unanswered button")'));
  await page.js('[...els.fieldItems.querySelectorAll("button")].find(b => b.textContent.includes("строка 2")).click()');
  assert(await page.js('current === gameIndex && editor.getCursor().line === 1 && editor.hasFocus() && els.fieldReview.hidden'));
  await page.js('editor.setValue("print(1)"); els.checkFields.click()');
  await page.until('els.fieldItems.textContent.includes("по возрастанию") && !els.checkFields.disabled');
  await page.js('[...els.fieldItems.querySelectorAll("button")].find(b => b.textContent.includes("по возрастанию")).click()');
  assert(await page.js('document.activeElement?.dataset.part === "20" && document.activeElement.value === "9 1"'));
  await page.js(`
    window.savedFetch = fetch;
    window.fetch = async (url, opts) => {
      const response = await savedFetch(url, opts);
      if (url === "/api/control/validate") {
        window.delayedValidation = opts.signal;
        await new Promise(resolve => window.finishValidation = resolve);
      }
      return response;
    };
    els.checkFields.click();
  `);
  await page.until('typeof finishValidation === "function"');
  await page.js('editor.setValue("print(23)"); window.fetch = savedFetch; finishValidation()');
  assert(await page.js('delayedValidation.aborted && els.fieldReview.hidden && !els.fieldItems.textContent'));
  await page.js(`
    window.fetch = (url, opts) => url === "/api/control/validate" ? Promise.reject(Error("offline")) : savedFetch(url, opts);
    els.checkFields.click();
  `);
  await page.until('els.fieldNote.textContent.includes("Проверь связь") && !els.checkFields.disabled');
  assert(await page.js('examLive() && !locked && !els.handIn.disabled && editor.getValue() === "print(23)"'));
  await page.js('window.fetch = savedFetch; document.getElementById("close-review").click()');
  console.log("ok  optional format check links to the answer and syntax line, discards late results and tolerates disconnection");
}

async function checkMentorOutput(send) {
  const site = await startServer("mentor");
  const profile = (await send("Target.createBrowserContext")).browserContextId;
  const pupil = await openTab(send, profile);
  await pupil.visit(site + "/#ege17-410");
  await pupil.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Разбор пары";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-live";
    document.getElementById("account-form").requestSubmit();
  `);
  await pupil.until('studentId && currentProblem?.id === "ege17-410" && !els.run.disabled');
  await pupil.js('editor.setValue("print(-1)"); els.run.click()');
  await pupil.until('lastCheck?.status === "fail" && document.querySelector(".ans-review [data-tutor-ask]")');
  const compact = `els.result.closest(".run-bar") && !els.details.open &&
    !document.querySelector(".explain-card") && !els.result.querySelector("[data-show-tests]") &&
    document.querySelector(".editor-wrap + .ans-review + #tutor") === els.tutor`;
  assert(await pupil.js(compact));
  const review = 'document.querySelector(".ans-review p").textContent';
  const question = async (action, n) => {
    await pupil.js(`document.querySelector('[data-tutor-chip="${action}"]').click()`);
    await pupil.until(`!tutorRequest && els.tutorHistory.querySelectorAll(".assistant").length === ${n}`);
    return pupil.js('els.tutorHistory.lastElementChild.innerText.trim()');
  };
  const hint = await question("why_fail", 1);
  const next = await question("next_step", 2);
  assert.equal(next, "Проверь отдельно первую и последнюю пару в файле.");
  assert(hint && !hint.includes("В ответе запиши"));
  const feedback = await pupil.js(review);
  assert(feedback && !feedback.includes("Ответ должен быть"));
  await pupil.reload();
  await pupil.until('document.querySelector(".ans-review [data-tutor-ask]") && els.tutorHistory.querySelectorAll(".assistant").length === 2');
  assert(await pupil.js(compact));
  assert.equal(await pupil.js(review), feedback);
  assert(!(await pupil.js('els.tutorHistory.textContent')).includes("В ответе запиши"));
  console.log("ok  private result pairs withheld from both mentor replies, useful feedback survives a reload");

  const firstAttempt = await pupil.js("lastCheck.attempt_id");
  const label = 'document.querySelector(".ans-review [data-draft-stamp]")';
  await pupil.js('editor.replaceRange("# ", { line: 0, ch: 0 })');
  assert.equal(await pupil.js(review), feedback);
  assert(await pupil.js(`!lastCheck && !els.result.textContent && !${label}.hidden && ${label}.textContent === "К предыдущей версии кода"`));
  await pupil.js("editor.undo()");
  assert(await pupil.js(`${label}.hidden`));
  await pupil.js('editor.setValue("print(-2)")');
  await pupil.reload();
  await pupil.until('document.querySelector(".ans-review [data-tutor-ask]")');
  assert.equal(await pupil.js(review), feedback);
  assert(await pupil.js(`!${label}.hidden && !lastCheck && !els.result.textContent && getCode() === "print(-2)"`));
  await pupil.js('document.querySelector(".ans-review [data-tutor-ask]").click()');
  await pupil.until('!tutorRequest && els.tutorHistory.querySelectorAll(".assistant").length === 3');
  assert(await pupil.js(`els.tutorHistory.lastElementChild.textContent.includes("В проверенной программе выводится постоянное число.") &&
    !els.tutorHistory.lastElementChild.querySelector("[data-draft-stamp]").hidden`));
  await pupil.js('els.run.click()');
  await pupil.until(`lastCheck?.attempt_id > ${firstAttempt} && document.querySelector(".ans-review [data-tutor-ask]")`);
  assert(await pupil.js(`document.querySelectorAll(".ans-review").length === 1 && ${label}.hidden &&
    Number(document.querySelector(".ans-review").dataset.attempt) === lastCheck.attempt_id`));
  console.log("ok  edits, undo and reload retain the mentor review, follow-ups use its attempt and a new check replaces it");

  await pupil.js('openProblem("ege13-32", true)');
  await pupil.until('currentProblem?.id === "ege13-32" && !els.run.disabled');
  await pupil.js(`
    window.baseFetch = window.fetch;
    window.fetch = async (url, opts) => {
      if (url === "/api/check") {
        const result = await baseFetch(url, opts);
        await new Promise(resolve => window.showVerdict = resolve);
        return result;
      }
      if (url.startsWith("/api/ans/review?")) await new Promise(resolve => window.deliver = resolve);
      return baseFetch(url, opts);
    };
    editor.setValue("from ipaddress import ip_network\\nnet = ip_network('10.18.134.220/255.255.255.192')\\nprint(net.num_addresses)");
    els.run.click();
  `);
  await pupil.until('typeof showVerdict === "function"');
  await pupil.js('editor.setValue("print(3)"); showVerdict()');
  await pupil.until('typeof deliver === "function"');
  assert(await pupil.js(`!lastCheck && !${label}.hidden && els.result.textContent.includes("Код изменился")`));
  assert(await pupil.js('document.querySelector(".ans-review h2").textContent === "Подсказка проверки" && !activeReview.ready'));
  assert((await pupil.js(review)).includes("strict"));
  await pupil.js('window.fetch = baseFetch; deliver()');
  await pupil.until('activeReview?.ready && document.querySelector(".ans-review [data-tutor-ask]")');
  assert(await pupil.js(`!${label}.hidden && !lastCheck && getCode() === "print(3)"`));
  assert(await pupil.js('document.querySelector(".ans-review h2").textContent === "Разбор наставника" && !document.querySelector(".ans-review p.muted")'));
  assert(!(await pupil.js(review)).includes("Ответ должен быть"));
  console.log("ok  specific IP tip appears before the filtered review and is replaced on delivery");

  await pupil.js('openProblem("ege8-32", true)');
  await pupil.until('currentProblem?.id === "ege8-32" && !els.run.disabled');
  const holdReview = `
    window.baseFetch = window.fetch;
    window.fetch = async (url, opts) => {
      if (String(url).startsWith("/api/ans/review?")) await new Promise(resolve => window.resumeReview = resolve);
      return baseFetch(url, opts);
    };`;
  await pupil.js(holdReview);
  await pupil.js('editor.setValue("print(0)"); els.run.click()');
  await pupil.until('typeof resumeReview === "function"');
  const quick = await pupil.js(review);
  assert(quick.includes("ADA и AAD") && quick.includes("BCD и CBD"));
  const attempt = await pupil.js("lastCheck.attempt_id");
  await pupil.call("Page.enable");
  const hook = await pupil.call("Page.addScriptToEvaluateOnNewDocument", { source: holdReview });
  await pupil.reload();
  await pupil.until('typeof resumeReview === "function" && !activeReview.ready');
  assert.equal(await pupil.js(review), quick);
  assert.equal(await pupil.js("lastCheck.attempt_id"), attempt);
  await pupil.call("Page.removeScriptToEvaluateOnNewDocument", hook);
  await pupil.js("window.fetch = baseFetch; resumeReview()");
  await pupil.until("activeReview?.ready");
  const finalReview = await pupil.js(review);
  assert.notEqual(finalReview, quick);
  await pupil.js('editor.setValue("print(1)")');
  assert.equal(await pupil.js(review), finalReview);
  assert(await pupil.js(`!${label}.hidden && !lastCheck && activeReview.attemptId === ${attempt}`));
  console.log("ok  EGE hint survives refresh and gives way to the review, which stays visible on editing");
}

async function checkCompactResults(send) {
  const site = await startServer("compact");
  const profile = (await send("Target.createBrowserContext")).browserContextId;
  const pupil = await openTab(send, profile);
  await pupil.call("Emulation.setDeviceMetricsOverride", { width: 320, height: 800, deviceScaleFactor: 1, mobile: false });
  await pupil.visit(site + "/#sum-two");
  await pupil.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Ответ";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-live";
    document.getElementById("account-form").requestSubmit();
  `);
  await pupil.until('currentProblem?.id === "sum-two" && studentId && !els.run.disabled');
  async function submit(source, status) {
    await pupil.js(`editor.setValue(${JSON.stringify(source)}); els.run.click()`);
    await pupil.until(`!els.run.disabled && lastCheck?.status === "${status}"`);
    assert(await pupil.js(`!!els.result.closest(".run-bar") && !els.details.open && !els.detailsBody.textContent &&
      !document.querySelector(".explain-card") && document.documentElement.scrollWidth <= innerWidth`));
  }
  await submit("a = 1\nprint(a + )", "syntax");
  assert(await pupil.js('els.result.textContent.includes("строке 2") && !!document.querySelector(".ide-error-pin")'));
  await submit("print(91)", "fail");
  await pupil.js('els.result.querySelector("[data-show-tests]").click()');
  assert(await pupil.js('els.details.open && !!els.details.querySelector("table.tests")'));
  await pupil.js('els.details.querySelector("button").click()');
  await pupil.until('!els.details.open && !els.detailsBody.textContent');
  for (let i = 2; i < 10; i++) {
    assert(await pupil.js('!els.result.querySelector("[data-view-solution]")'));
    await submit(`print(${i})`, "fail");
  }
  await pupil.js('els.result.querySelector("[data-view-solution]").click()');
  await pupil.until('els.details.open && els.details.querySelector(".solution-card")');
  await pupil.reload();
  await pupil.until('currentProblem?.id === "sum-two" && !els.run.disabled && els.result.querySelector("[data-view-solution]")');
  assert(await pupil.js('!els.details.open && !els.detailsBody.textContent && !document.querySelector(".solution-card")'));
  await submit("print(sum(map(int, input().split())))", "ok");
  assert(await pupil.js('els.result.textContent.includes("Принято") && !document.querySelector(".ans-review, [data-view-solution]")'));
  await pupil.js('els.result.querySelector("[data-next]").click()');
  await pupil.until('currentProblem && currentProblem.id !== "sum-two" && !els.run.disabled');
  assert(await pupil.js('!els.result.textContent && !document.querySelector(".ans-review")'));
  console.log("ok  compact verdicts, syntax location, tests and unlocked solution only by request at phone width");
  await pupil.js('openProblem("ege3-160", true)');
  await pupil.until('currentProblem?.id === "ege3-160" && assistAllowed() && !els.run.disabled');
  // a wrong name must not silently open the first attachment
  const typo = "name = 'a'\nf = open(r'C:\\ЕГЭ\\Магазн.csv', encoding='utf-8')\nprint(f.readline().split(';')[0])";
  await submit(typo, "fail");
  const firstFile = 'document.querySelector(".CodeMirror-hint-active .ide-hint-name")?.firstChild.nodeValue';
  const chooseFile = 'document.querySelector(".ide-fix")';
  assert.equal(await pupil.js('Array.from(document.querySelectorAll(".cm-python-error"), e => e.textContent).join("")'), "Магазн.csv");
  assert(await pupil.js(`${chooseFile}.offsetWidth && ${chooseFile}.textContent === "Выбрать файл"`));
  await pupil.js(chooseFile + '.click()');
  await pupil.until(firstFile + ' === "Магазин.csv"');
  assert.equal(await pupil.js("getCode()"), typo);
  assert(await pupil.js('document.documentElement.scrollWidth <= innerWidth'));
  await press("Escape", 27);
  await pupil.until('!document.querySelector(".CodeMirror-hints")');
  assert.equal(await pupil.js("getCode()"), typo);
  assert(await pupil.js('lastCheck.explanation.line === 2 && document.querySelector(".ide-message").textContent.includes("open()")'));
  assert(await pupil.js('lastCheck.tests.every(t => t.verdict === "RE" && !t.expected && !t.stdin && !t.got)'));
  await pupil.js('document.querySelector(".dbg-start").click()');
  await pupil.until('!document.querySelector(".dbg-continue").disabled');
  await pupil.js('document.querySelector(".dbg-continue").click()');
  await pupil.until('document.querySelector(".dbg-status.error")?.textContent.includes("стр. 2")');
  assert(await pupil.js('document.querySelector(".dbg-terminal pre").textContent.includes("FileNotFoundError")'));
  await pupil.js('document.querySelector(".dbg-close").click()');
  async function press(key, code, modifiers = 0) {
    for (const type of ["keyDown", "keyUp"]) {
      await pupil.call("Input.dispatchKeyEvent", { type, key, code: key === " " ? "Space" : key, windowsVirtualKeyCode: code, modifiers });
    }
  }
  // Correcting a name is also available from the keyboard.
  await pupil.js(`editor.focus(); editor.setCursor(editor.posFromIndex(${typo.indexOf(".csv")}))`);
  await press(" ", 32, 2);
  await pupil.until(firstFile + ' === "Магазин.csv"');
  await press("Tab", 9);
  assert.equal(await pupil.js("getCode()"), typo.replace("Магазн", "Магазин"));
  assert(await pupil.js('!document.querySelector(".ide-fix").offsetWidth && !document.querySelector(".ide-error-pin")'));
  await pupil.js(`editor.setValue("f = open('')"); editor.focus(); editor.setCursor(0, 10)`);
  await pupil.call("Input.insertText", {text:"д"});
  await pupil.until(firstFile + ' === "Движение_товаров.csv"');
  await press("Enter", 13);
  assert.equal(await pupil.js("getCode()"), "f = open('Движение_товаров.csv')");
  console.log("ok  a misspelled table is flagged at open and Ctrl+Space repairs only the filename");
  const tablePaths = "for path in ['Товар.csv', r'C:\\ЕГЭ\\Магазин.csv', '/tmp/ЕГЭ/Движение_товаров.csv']:\n    print(open(path).readline().split(';')[0])";
  await pupil.js(`editor.setValue(${JSON.stringify(tablePaths)}); document.querySelector(".dbg-start").click()`);
  await pupil.until('!document.querySelector(".dbg-continue").disabled');
  await pupil.js('document.querySelector(".dbg-continue").click()');
  await pupil.until('document.querySelector(".dbg-status").textContent.includes("Завершено")');
  assert.equal(await pupil.js('document.querySelector(".dbg-terminal pre").textContent.trim()'),
    "Артикул\nID магазина\nID операции");
  await pupil.js('document.querySelector(".dbg-close").click()');
  console.log("ok  debugger reads the right table for simple names and pasted Windows and POSIX paths");
  await pupil.js(`
    editor.setValue("my_draft = 47");
    els.readHelp.querySelector("summary").click();
    Object.defineProperty(navigator, "clipboard", {configurable:true, value:{
      writeText: async value => { window.copiedReader = value; }
    }});
  `);
  assert(await pupil.js('els.readHelp.open && els.readHelp.querySelector("select").options.length === 3'));
  for (const [index, title] of ["Артикул", "ID магазина", "ID операции"].entries()) {
    await pupil.js(`var picker = els.readHelp.querySelector("select");
      picker.selectedIndex = ${index}; picker.dispatchEvent(new Event("change"))`);
    assert(await pupil.js(`els.readHelp.querySelector(".file-preview").textContent.startsWith(${JSON.stringify(title)}) &&
      els.readHelp.querySelector(".file-preview").textContent === currentProblem.files[${index}].preview &&
      els.readHelp.scrollWidth <= els.readHelp.clientWidth && document.documentElement.scrollWidth <= innerWidth`));
  }
  await pupil.js('els.readHelp.querySelector("button").click()');
  await pupil.until('window.copiedReader?.includes("DictReader")');
  assert(await pupil.js('getCode() === "my_draft = 47" && currentProblem.files.every(f => copiedReader.includes(f.name))'));
  await pupil.js('openProblem("ege27-66",true)');
  await pupil.until('currentProblem?.id === "ege27-66" && assistAllowed() && !els.run.disabled');
  assert(await pupil.js('!els.readHelp.open && !els.readHelp.querySelector("select") && !els.readHelp.textContent.includes("Магазин")'));
  await pupil.js('els.readHelp.querySelector("summary").click(); els.readHelp.querySelector("button").click()');
  await pupil.until('window.copiedReader?.includes("27-66a.txt")');
  assert(await pupil.js('!copiedReader.includes("27-66b") && copiedReader.includes("map(float")'));
  await submit(await pupil.js('copiedReader + "\\nprint(len(points))"'), "fail");
  assert(await pupil.js('lastCheck.tests.every(t => t.verdict === "WA" && !t.expected && !t.stdin && !t.got)'));
  await pupil.js('openProblem("ege3-160", true)');
  await pupil.until('currentProblem?.id === "ege3-160" && getCode() === "my_draft = 47" && !els.run.disabled');
  await pupil.js('openProblem("ege1-195", true)');
  await pupil.until('currentProblem?.id === "ege1-195" && !els.run.disabled');
  assert(await pupil.js('!els.readHelp.textContent && !!els.fileBox.querySelector("img")'));
  console.log("ok  public file snippets, matching CSV headers, coordinate input, preserved draft and no image reader");

  await pupil.js('openProblem("ege13-32", true)');
  await pupil.until('currentProblem?.id === "ege13-32" && assistAllowed() && !els.run.disabled');
  const ipStart = "from ipaddress import ip_network\n";
  const host = ipStart + "net = ip_network('192.0.2.7/24')\nprint(net)";
  await submit(host, "fail");
  const whyIP = 'document.querySelector(".ide-fix")';
  assert(await pupil.js(`${whyIP}.textContent === "Разобрать" && ${whyIP}.offsetWidth && editor.getCursor().line === 1`));
  assert(await pupil.js('lastCheck.tests.every(t=>t.hidden && !t.expected && !t.got && !t.stdin && !t.error_type)'));
  await pupil.js(whyIP + ".click()");
  await pupil.until('els.details.open && els.detailsBody.textContent.includes("strict=False")');
  assert(await pupil.js('!els.detailsBody.textContent.includes("192.0.2.7") && els.detailsBody.scrollWidth <= els.detailsBody.clientWidth'));
  await press("Escape", 27);
  await pupil.until("!els.details.open && !els.detailsBody.textContent");
  assert.equal(await pupil.js("getCode()"), host);
  const wrongKey = ipStart + "net = ip_network('192.0.2.7/24', stric = False)\nprint(net)";
  await submit(wrongKey, "fail");
  assert(await pupil.js('lastCheck.explanation.how.includes("strict") && !lastCheck.explanation.how.includes("скрытый ответ")'));
  await pupil.js(`editor.focus(); editor.setCursor(editor.posFromIndex(${wrongKey.indexOf("stric") + 3}))`);
  await press(" ", 32, 2);
  await pupil.until(firstFile + ' === "strict"');
  await press("Tab", 9);
  assert.equal(await pupil.js("getCode()"), wrongKey.replace("stric =", "strict ="));
  assert(await pupil.js('!document.querySelector(".ide-error-pin") && !document.querySelector(".ide-fix").offsetWidth'));
  await submit(ipStart + "print(ip_network('192.0.2.7', 24))", "fail");
  assert(await pupil.js('lastCheck.tests[0].verdict === "WA" && editor.getCursor().line === 1 && lastCheck.explanation.why.includes("strict")'));
  await pupil.js(whyIP + ".click()");
  await pupil.until('els.details.open && els.detailsBody.textContent.includes("prefixlen")');
  await pupil.js("closeDetails()");
  console.log("ok  EGE 13 explains host bits and positional masks, completing strict preserves its value");

  await pupil.js('openProblem("ege17-410", true)');
  await pupil.until('currentProblem?.id === "ege17-410" && assistAllowed() && !els.run.disabled');
  await submit("a, b = 22, 44\nprint([a,b])", "fail");
  const marker = 'document.querySelector(".ide-message")';
  await pupil.until(`${marker}.textContent.includes("скобки") && !!document.querySelector(".ide-error-pin")`);
  assert(await pupil.js(`${marker}.textContent.includes("Строка 2") && editor.getCursor().line === 1 &&
    lastCheck.tests.every(t => t.hidden && !t.expected && !t.stdin && !t.got)`));
  await pupil.js('editor.setValue("print(22, 44)")');
  assert(await pupil.js(`!${marker}.textContent && !${marker}.title && !document.querySelector(".ide-error-pin")`));
  await submit("print(22, 44)", "fail");
  assert(await pupil.js('JSON.stringify(lastCheck.hints).includes("17-410.txt") && !JSON.stringify(lastCheck.hints).includes("скрытый ответ")'));
  await submit("print(22)\nprint(44)", "fail");
  await pupil.until(`${marker}.textContent.includes("в одной строке")`);
  assert(await pupil.js('els.readHelp.textContent.includes("17-410.txt") && !!els.readHelp.querySelector(".file-preview")'));
  await pupil.js('window.testPaper = pingExam("start", {topic:"ввод-вывод"})');
  assert(await pupil.js("testPaper.then(exam => !!exam?.id)"));
  await pupil.js('window.dispatchEvent(new Event("focus"))');
  await pupil.until(`!assistAllowed() && !${marker}.textContent && !${marker}.title && !document.querySelector(".ide-error-pin")`);
  assert(await pupil.js('!els.readHelp.textContent && !els.readHelp.querySelector("button")'));
  assert(await pupil.js('testPaper.then(exam => pingExam("leave", {exam_id: exam.id})).then(Boolean)'));
  console.log("ok  practice highlights the faulty print, keeps public filenames and clears help on assessment");
}

async function checkNetworkCompletion(send) {
  const site = await startServer("networks");
  const profile = (await send("Target.createBrowserContext")).browserContextId;
  const pupil = await openTab(send, profile);
  await pupil.visit(site + "/#ege13-32");
  await pupil.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Адреса";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-live";
    document.getElementById("account-form").requestSubmit();
  `);
  await pupil.until('studentId && currentProblem?.id === "ege13-32" && editor && !els.run.disabled');
  const starter = await pupil.js("getCode()");
  assert(starter.includes("from ipaddress import ip_address, ip_network"));
  const base = starter + "net = ip_network('192.0.2.9/29', strict=False)\n";
  async function edit(line, setup = base) {
    const code = setup + line.replace("|", "");
    const at = setup.length + line.indexOf("|");
    await pupil.js(`editor.setValue(${JSON.stringify(code)}); editor.focus(); editor.setCursor(editor.posFromIndex(${at}))`);
  }
  async function key(key, code, modifiers = 0) {
    for (const type of ["keyDown", "keyUp"]) {
      await pupil.call("Input.dispatchKeyEvent", { type, key, code: key === " " ? "Space" : key === "b" ? "KeyB" : key, windowsVirtualKeyCode: code, modifiers });
    }
  }
  const suggestion = 'document.querySelector(".CodeMirror-hint-active .ide-hint-name")?.firstChild.nodeValue';
  const marked = '!!document.querySelector(".ide-error-pin")';
  await edit("ip = net|");
  await pupil.call("Input.insertText", {text: "."});
  await pupil.until(suggestion + ' === "network_address"');
  await pause(700); // keep the menu open past the local syntax check
  assert(!(await pupil.js(marked)));
  await key("Escape", 27);
  await pupil.until(marked);
  await key(" ", 32, 2);
  await pupil.until(suggestion + ' === "network_address"');
  assert(!(await pupil.js(marked)));
  await key("Enter", 13);
  assert.equal(await pupil.js("getCode()"), base + "ip = net.network_address");
  for (const [line, choice] of [
    ["print(net.netw|ork_address)", "network_address"],
    ["x = net.ho|sts()  # узлы", "hosts"],
    ["other = ip_ne|twork(address)", "ip_network"],
  ]) {
    await edit(line);
    await key(" ", 32, 2);
    await pupil.until(suggestion + " === " + JSON.stringify(choice));
    await key("Tab", 9);
    assert.equal(await pupil.js("getCode()"), base + line.replace("|", ""));
  }
  console.log("ok  EGE 13 dot completion defers the unfinished member warning and replaces names without duplicating suffixes");
  for (const [line, choice, inserted] of [
    ["for ip in list(net)[1:-1]:\n    print(ip.pa|)", "packed", "packed"],
    ["ips = [a for a in net if a.is_private]\nprint(ips[-1].pa|)", "packed", "packed"],
    ["subs = sorted(net.subnets())\nprint(subs[0].netm|)", "netmask", "netmask"],
    ["for ip in list(net.hosts()):\n    print(ip.packed.he|)", "hex", "hex()"],
    ["ints = [int(ip) for ip in net]\nprint(ints[1].bit_c|)", "bit_count", "bit_count()"],
  ]) {
    const [before, after] = line.split("|");
    const prefix = before.match(/\w+$/)[0];
    const start = before.slice(0, -prefix.length);
    await edit(start + "|" + after);
    for (const text of prefix) await pupil.call("Input.insertText", { text });
    await pupil.until(suggestion + " === " + JSON.stringify(choice));
    await key("Tab", 9);
    assert.equal(await pupil.js("getCode()"), base + start + inserted + after);
  }
  console.log("ok  EGE 13 slices and comprehensions keep address, subnet, bytes and integer completions");
  const helper = "def size(net):\n    net = []\n    return len(net)\n";
  await edit(helper + "print(net.netm|)");
  await key(" ", 32, 2);
  await pupil.until(suggestion + ' === "netmask"');
  await key("Tab", 9);
  assert.equal(await pupil.js("getCode()"), base + helper + "print(net.netmask)");
  const cursor = "editor.indexFromPos(editor.getCursor())";
  for (const [snippet, target] of [
    ["def size(net):\n    return len(ne|t)", base.length + "def size(".length],
    [helper + "print(ne|t)\nnet = 0", base.indexOf("\nnet =") + 1],
  ]) {
    await edit(snippet);
    await key("b", 66, 2);
    assert.equal(await pupil.js(cursor), target);
    assert.equal(await pupil.js("getCode()"), base + snippet.replace("|", ""));
  }
  await edit("def score(a, b): return a + b\nscore(1, |)\ndef score(c): return c");
  await pupil.until('document.querySelector(".ide-tip:not([hidden]) strong")?.textContent === "b"');
  console.log("ok  Python locals stay in their functions, Ctrl+B and signature help follow the cursor");

  await edit("for addr in net:\n    |print(addr)");
  await key("F8", 119, 2);
  await pupil.js('window.debugEl = s => document.querySelector(s); debugEl(".dbg-start").click()');
  const paused = '!debugEl(".dbg-continue").disabled && debugEl(".dbg-status").textContent.includes("Точка останова")';
  await pupil.until(paused);
  const options = 'Array.from(debugEl(".dbg-watch input").list.options, opt => opt.value)';
  const rows = () => pupil.js('Object.fromEntries(Array.from(document.querySelectorAll(".dbg-value"), row => [row.querySelector("b").textContent, row.querySelector("code").textContent]))');
  assert.deepEqual(await rows(), { net: "192.0.2.8/29", addr: "192.0.2.8" });
  const bits = () => pupil.js(`Array.from(document.querySelectorAll(".dbg-bits:not([hidden])"), row => ({
    octets: Array.from(row.querySelectorAll(":scope > span"), s => s.textContent),
    prefix: Array.from(row.querySelectorAll(".dbg-prefix"), s => s.textContent).join("").length
  }))`);
  assert.deepEqual(await bits(), []);
  await pupil.js('document.querySelectorAll(".dbg-bit-toggle").forEach(button => button.click())');
  const firstIp = ["11000000", "00000000", "00000010", "00001000"];
  assert.deepEqual(await bits(), [{ octets: firstIp, prefix: 29 }, { octets: firstIp, prefix: 0 }]);
  assert((await pupil.js(options)).includes("format(int(addr), '032b')"));
  for (const expression of ["net.netmask", "net.broadcast_address", "int(addr).bit_count()"]) {
    assert((await pupil.js(options)).includes(expression));
    await pupil.js(`debugEl(".dbg-watch input").value = ${JSON.stringify(expression)}; debugEl(".dbg-watch").requestSubmit()`);
    await pupil.until(paused);
    assert(!(await pupil.js(options)).includes(expression));
  }
  assert.deepEqual(await rows(), {
    net: "192.0.2.8/29", addr: "192.0.2.8", "net.netmask": "255.255.255.248",
    "net.broadcast_address": "192.0.2.15", "int(addr).bit_count()": "4",
  });
  await pupil.js(`
    document.querySelectorAll(".dbg nav button")[2].click();
    const condition = debugEl(".dbg-breaks input");
    condition.value = "addr in net and 10 <= addr.packed[-1] < 12 and addr.packed[-1] % 2 != 0";
    condition.dispatchEvent(new Event("input"));
    document.querySelectorAll(".dbg nav button")[0].click();
    debugEl(".dbg-continue").click();
  `);
  await pupil.until(paused);
  assert.equal((await rows()).addr, "192.0.2.11");
  assert.equal((await rows())["int(addr).bit_count()"], "6");
  assert.equal(await pupil.js('debugEl(".dbg-value code.changed").title'), "Было 4");
  assert.deepEqual(await bits(), [
    { octets: firstIp, prefix: 29 }, { octets: [...firstIp.slice(0, 3), "00001011"], prefix: 0 },
  ]);
  assert(await pupil.js(`Array.from(document.querySelectorAll(".dbg-bit-toggle")).every(button =>
      document.getElementById(button.getAttribute("aria-controls")).hidden === (button.getAttribute("aria-expanded") === "false"))`));
  await pupil.call("Emulation.setDeviceMetricsOverride", { width: 320, height: 760, deviceScaleFactor: 1, mobile: true });
  assert(await pupil.js(`(() => {
    const list = debugEl(".dbg-list");
    const fields = list.querySelectorAll(".dbg-value b, .dbg-value code");
    return list.scrollWidth <= list.clientWidth && fields.length === 10 &&
      Array.from(fields).every(el => el.offsetHeight <= Math.ceil(parseFloat(getComputedStyle(el).lineHeight)));
  })()`), "IP addresses and watch expressions should fit on a narrow phone");
  await pupil.call("Emulation.clearDeviceMetricsOverride");
  await pupil.js('debugEl(".dbg-continue").click()');
  await pupil.until('debugEl(".dbg-status").textContent.includes("Завершено")');
  assert.equal(await pupil.js('debugEl(".dbg-terminal pre").textContent'), Array.from({length: 8}, (_, i) => "192.0.2." + (i + 8) + "\n").join(""));
  await pupil.js('debugEl(".dbg-close").click()');
  assert(await pupil.js('!debugEl(".dbg-watch input").list && !debugEl(".dbg-watch datalist").childElementCount'));
  assert.deepEqual(await bits(), []);
  console.log("ok  network and address watches follow the loop, stop on a specific octet and leave the program output intact");

  await pupil.js('openProblem("ege17-410", true)');
  await pupil.until('currentProblem?.id === "ege17-410" && !els.run.disabled');
  const setup = "from ipaddress import ip_network\nnet = ip_network('192.0.2.8/29')\n";
  const program = "a = [1, -137, 54, 1002, -8]\nfor i in range(len(a)-2):\n    |print(sum(a[i:i+3]), net[2].packed.hex())";
  await edit(program, setup);
  await key("F8", 119, 2);
  await pupil.js('debugEl(".dbg-start").click()');
  await pupil.until(paused);
  assert(await pupil.js('debugEl(".dbg-from-code").hidden && !debugEl(".dbg-value .dbg-close")'));
  const select = text => pupil.js(`(() => {
    const target = ${JSON.stringify(text)};
    const at = getCode().lastIndexOf(target);
    if (at < 0) throw Error("Missing expression");
    editor.focus();
    editor.setSelection(editor.posFromIndex(at), editor.posFromIndex(at + target.length));
  })()`);
  await pupil.js('debugEl(".dbg-watch input").value = "a[i]"');
  await select("a = [1, -137, 54, 1002, -8]\nfor i");
  assert(await pupil.js('debugEl(".dbg-from-code").disabled'));
  await select("sum(a[i:i+3])");
  await pupil.until('!debugEl(".dbg-from-code").hidden && !debugEl(".dbg-from-code").disabled');
  await key("F8", 119, 1);
  await pupil.until(paused + ' && debugEl(".dbg-value code").textContent === "-82"');
  assert(await pupil.js('debugEl(".dbg-watch input").value === "a[i]" && debugEl(".dbg-from-code").disabled'));
  await key("F8", 119, 1);
  assert.equal(await pupil.js('document.querySelectorAll(".dbg-value .dbg-close").length'), 1);
  await select("net[2].packed.hex()");
  await pupil.call("Emulation.setDeviceMetricsOverride", { width: 320, height: 800, deviceScaleFactor: 1, mobile: false });
  await pupil.until('!debugEl(".dbg-from-code").disabled && debugEl(".dbg-from-code").offsetWidth > 0');
  assert(await pupil.js('debugEl(".dbg-watch").scrollWidth <= debugEl(".dbg-watch").clientWidth'));
  await pupil.js('debugEl(".dbg-from-code").click()');
  await pupil.until(paused + ' && debugEl(".dbg-value code").textContent.includes("c000020a")');
  assert.equal((await rows())["sum(a[i:i+3])"], "-82");
  assert.equal(await pupil.js("getCode()"), setup + program.replace("|", ""));
  await pupil.js('debugEl(".dbg-watch").requestSubmit()');
  await pupil.until(paused);
  assert.equal((await rows())["a[i]"], "1");
  await pupil.js('debugEl(".dbg-continue").click()');
  await pupil.until(paused);
  assert.equal((await rows())["sum(a[i:i+3])"], "919");
  assert.equal((await rows())["a[i]"], "-137");
  await pupil.js('debugEl(".dbg-watch input").value = "a[99]"; debugEl(".dbg-watch").requestSubmit()');
  await pupil.until(paused + ' && debugEl(".dbg-list").textContent.includes("Индекс за границами")');
  assert(await pupil.js('debugEl(".dbg-list").scrollWidth <= debugEl(".dbg-list").clientWidth'));
  await pupil.call("Emulation.clearDeviceMetricsOverride");
  await pupil.js('debugEl(".dbg-close").click()');
  assert(await pupil.js('debugEl(".dbg-from-code").hidden && !debugEl(".dbg-list").childElementCount'));
  console.log("ok  Alt+F8 and selection button inspect list windows and IPv4 bytes without changing the current step or manual draft");
}

async function checkGradingQueue(send) {
  const site = await startServer("check-busy");
  const profile = (await send("Target.createBrowserContext")).browserContextId;
  const pupil = await openTab(send, profile);
  await pupil.visit(site + "/#sum-two");
  await pupil.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Очередь";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-live";
    document.getElementById("account-form").requestSubmit();
  `);
  await pupil.until('studentId && currentProblem?.id === "sum-two" && !els.run.disabled');
  await pupil.js(`
    window.sent = [];
    window.network = fetch;
    window.fetch = (url, opts) => {
      if (url === "/api/check") sent.push(opts.body);
      return network(url, opts);
    };
    editor.setValue("print(sum(map(int, input().split())))");
    els.run.click();
  `);
  const waiting = 'els.run.textContent.includes("Жду очереди") && els.run.disabled';
  await pupil.until(waiting);
  await pupil.until('!els.run.disabled && lastCheck?.status === "ok"');
  assert(await pupil.js('sent.length === 2 && sent[0] === sent[1] && lastCheck.tries === 1'));
  await pupil.js('editor.setValue("print(91)"); els.run.click()');
  await pupil.until('!els.run.disabled && document.querySelector("[data-retry-check]")');
  assert(await pupil.js('sent.length === 4 && sent[2] === sent[3] && sent[2] !== sent[1]'));
  console.log("ok  a queue refusal automatically retries the same check once, a second refusal offers manual retry");
  await pupil.js('editor.setValue("print(92)"); els.run.click()');
  await pupil.until(waiting);
  await pupil.js('editor.setValue("print(93)")');
  await pupil.until('!els.run.disabled && els.result.textContent.includes("Код изменился")');
  assert(await pupil.js('sent.length === 5 && getCode() === "print(93)"'));
  await pupil.js('els.run.click()');
  await pupil.until(waiting);
  await pupil.js('openProblem(problems.find(p => p.id !== currentId).id, true)');
  await pupil.until('currentProblem && currentId !== "sum-two" && !els.run.disabled');
  await pause(1600);
  assert.equal(await pupil.js('sent.length'), 6);
  for (const body of [{detail: "Нет ответа"}, {not_started: true, submission_id: "mismatch"}]) {
    await pupil.js(`
      window.unconfirmed = 0;
      window.fetch = (url, opts) => {
        if (url !== "/api/check") return network(url, opts);
        window.unconfirmed++;
        return Response.json(${JSON.stringify(body)}, {status: 503});
      };
      els.run.click();
    `);
    await pupil.until('unconfirmed && !els.run.disabled && document.querySelector("[data-retry-check]")');
    assert.equal(await pupil.js("unconfirmed"), 1);
  }
  const teacher = await openTab(send, profile);
  await teacher.visit(site + "/teacher");
  await login(teacher);
  assert.equal(await teacher.js("summary.total_attempts"), 1);
  console.log("ok  editing or leaving a queued task cancels retry and the teacher receives just the graded program");
  await send("Target.disposeBrowserContext", { browserContextId: profile });
}

async function checkLostVerdict(send, site) {
  const profile = (await send("Target.createBrowserContext")).browserContextId;
  const pupil = await openTab(send, profile);
  await pupil.visit(site + "/#sum-two");
  await pupil.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Повтор отправки";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-live";
    document.getElementById("account-form").requestSubmit();
  `);
  await pupil.until('studentId && currentProblem?.id==="sum-two"');
  const sid = await pupil.js("studentId");
  const intercept = mode => pupil.js(`
    window.network = fetch;
    window.fetch = async (url, opts) => {
      const response = await network(url, opts);
      if (url !== "/api/check") return response;
      window.fetch = network;
      window.recorded = await response.json();
      if ("${mode}" === "disconnect") throw new TypeError("disconnected after write");
      return Response.json({status: "ok", submission_id: recorded.submission_id});
    };
  `);
  await intercept("disconnect");
  await pupil.js('editor.setValue("print(99)"); els.run.click()');
  await pupil.until('window.recorded?.attempt_id && document.querySelector("[data-retry-check]") && !els.run.disabled');
  const savedId = await pupil.js('recorded.attempt_id');
  assert(await pupil.js('!lastCheck && !solvedIds.has(currentId) && els.result.textContent.includes("Связь прервалась")'));
  await pupil.reload();
  await pupil.until('currentProblem?.id==="sum-two" && document.querySelector("[data-retry-check]") && !els.run.disabled');
  await intercept("partial");
  await pupil.js('document.querySelector("[data-retry-check]").click()');
  await pupil.until('!els.run.disabled && els.result.textContent.includes("Не удалось подтвердить результат")');
  assert(await pupil.js(`!solvedIds.has(currentId) && !lastCheck && recorded.attempt_id === ${savedId}`));
  await pupil.js('document.querySelector("[data-retry-check]").click()');
  await pupil.until('!els.run.disabled && lastCheck?.replayed && lastCheck.status === "fail"');
  assert.deepEqual(await pupil.js('[lastCheck.attempt_id, lastCheck.failed_attempts, lastCheck.tries, lastCheck.sameErrorCount]'),
    [savedId, 1, 1, 1]);
  const teacher = await openTab(send, profile);
  await teacher.visit(site + "/teacher");
  await login(teacher);
  await teacher.js('document.getElementById("tab-journal").click()');
  const row = `summary.students.find(s => s.id === "${sid}").problems["sum-two"]`;
  assert.deepEqual(await teacher.js(`[${row}.attempts, ${row}.failures, ${row}.attempt_id]`), [1, 1, savedId]);
  await teacher.js(`grid.querySelector('[data-student-id="${sid}"][data-problem="sum-two"]').click()`);
  await teacher.until('attemptBox.textContent.includes("print(99)")');
  assert.equal(await teacher.js('attemptBox.querySelectorAll(".history-item").length'), 1);
  await teacher.js('attemptBox.querySelector("[data-close-drawer]").click()');
  console.log("ok  lost verdict after commit, reload, partial 200 and recovery leave one pupil and teacher attempt");

  await pupil.js("els.run.click()");
  await pupil.until(`!els.run.disabled && lastCheck?.attempt_id !== ${savedId} && lastCheck?.tries === 2`);
  await intercept("disconnect");
  await pupil.js('editor.setValue("print(100)"); els.run.click()');
  await pupil.until('!els.run.disabled && document.querySelector("[data-retry-check]")');
  await pupil.js('editor.setValue("print(sum(map(int, input().split())))"); els.run.click()');
  await pupil.until('!els.run.disabled && lastCheck?.status==="ok" && solvedIds.has("sum-two")');
  assert(await pupil.js('lastCheck.tries === 4 && lastCheck.submission_id !== recorded.submission_id'));
  await teacher.js("loadSummary()");
  assert.deepEqual(await teacher.js(`[${row}.attempts, ${row}.failures, ${row}.best_status]`), [4, 3, "ok"]);
  console.log("ok  deliberate identical submission and revised program each count as a new check");
  await send("Target.disposeBrowserContext", { browserContextId: profile });
}

async function checkPaperTabs(send) {
  const site = await startServer("paper-tabs");
  const profile = (await send("Target.createBrowserContext")).browserContextId;
  const first = await openTab(send, profile);
  await first.visit(site + "/control");
  await first.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Две задачи";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-qa";
    document.getElementById("account-form").requestSubmit();
  `);
  await first.until("tokenKey && !els.start.disabled");
  await first.js("els.start.click()");
  await first.until("examLive() && tasks.length === 10");
  const second = await openTab(send, profile);
  await second.visit(site + "/control");
  await second.until("examLive() && tasks.length === 10");
  // A tab with no browser storage must also receive edits through the server.
  const remote = await openTab(send, profile);
  await remote.call("Page.enable");
  await remote.call("Page.addScriptToEvaluateOnNewDocument", {source:`
    for (const key of ["localStorage","sessionStorage"]) {
      Object.defineProperty(window, key, {get(){throw Error("blocked");}});
    }
    window.addEventListener("storage", event => event.stopImmediatePropagation(), true);
  `});
  await remote.visit(site + "/control");
  await remote.until("tokenKey && !els.start.disabled");
  await remote.js("els.start.click()");
  await remote.until("examLive() && tasks.length === 10");
  assert.equal(await remote.js("token"), await first.js("token"));
  const [a, b, c] = await first.js('tasks.map((t,i) => !t.parts?.length ? i : -1).filter(i => i >= 0)');
  const edit = async (tab, i, n, save = true) => {
    await tab.js(`{
      showTask(${i});
      editor.setValue("print(${n})");
      els.stdin.value = "input-${n}";
      els.stdin.dispatchEvent(new Event("input"));
      const field = els.taskView.querySelector("input[name]");
      field.value = "${n}";
      field.dispatchEvent(new Event("input", { bubbles:true }));
      if (${save}) sendProgress();
    }`);
    if (save) await tab.until('!pendingProgress');
  };
  await edit(first, a, 481);
  await edit(second, b, 986);
  await first.until("filledCount() === 2");
  await second.until("filledCount() === 2");
  const inspect = async (tab, index, n) => {
    await tab.js("showTask(" + index + ")");
    assert.deepEqual(await tab.js('[editor.getValue(), els.stdin.value, els.taskView.querySelector("input[name]").value]'),
      ["print(" + n + ")", "input-" + n, String(n)]);
  };
  await inspect(second, a, 481);
  await inspect(first, b, 986);
  await first.js("els.checkFields.click()");
  await first.until('!els.checkFields.disabled');
  const missing = await first.js('[...els.fieldItems.querySelectorAll(".unanswered button")].map(b => Number(b.textContent)-1)');
  assert.equal(missing.length, 8);
  assert(!missing.includes(a) && !missing.includes(b));
  await remote.call("Page.bringToFront");
  assert.equal(await remote.js("filledCount()"), 0);
  await edit(remote, c, 354);
  await remote.until("filledCount() === 3");
  await inspect(remote, a, 481);
  await inspect(remote, b, 986);
  await inspect(remote, c, 354);
  assert.equal(await second.js("filledCount()"), 2);
  await second.call("Page.bringToFront");
  await second.js('window.confirm = () => true; els.handIn.click()');
  await second.until("finished && locked && !finishing");
  const teacher = await openTab(send);
  await teacher.visit(site + "/teacher");
  await login(teacher);
  await teacher.js('document.getElementById("tab-controls").click(); document.querySelector("[data-control]").click()');
  await teacher.until('attemptBox.querySelector(".control-code")');
  assert.equal(await teacher.js("summary.total_attempts"), 1);
  assert(await teacher.js('[481,986,354].every(n => attemptBox.textContent.includes("print(" + n + ")") && attemptBox.textContent.includes("Ответ ученика — " + n))'));
  await second.reload();
  await second.until("finished && locked");
  await inspect(second, a, 481);
  await inspect(second, b, 986);
  await inspect(second, c, 354);
  console.log("ok  three tabs including one with storage blocked contribute to one teacher record and all three solutions survive reload");
  await second.js("els.start.click()");
  await second.until("examLive() && tasks.length === 10");
  await first.js("allowLeave = true");
  await first.reload();
  await first.until("examLive() && tasks.length === 10");
  const q = await second.js('tasks.findIndex(t => !t.parts?.length)');
  await edit(first, q, 189);
  await second.call("Page.bringToFront");
  await edit(second, q, 257);
  await first.call("Page.bringToFront");
  await first.until('!els.choice.hidden && document.getElementById("choice-other").textContent.includes("print(257)")');
  await first.js("allowLeave = true");
  await first.reload();
  await first.until('examLive() && !els.choice.hidden && document.getElementById("choice-other").textContent.includes("print(257)")');
  assert(await first.js('editor.getOption("readOnly") && els.stdin.disabled && els.taskView.querySelector("input[name]").disabled'));
  await first.js('els.choice.querySelector("summary").click(); window.confirm = () => true; els.handIn.click()');
  assert(await first.js('!finished && !finishing && !locked && editor.getValue()==="print(189)" && document.getElementById("choice-local").textContent.includes("input-189")'));
  await first.js('document.getElementById("choice-keep").click(); sendProgress()');
  await first.until('!pendingProgress && els.choice.hidden');
  await second.until('!els.choice.hidden && document.getElementById("choice-other").textContent.includes("print(189)")');
  await second.js('document.getElementById("choice-use").click(); sendProgress()');
  await second.until('!pendingProgress && els.choice.hidden');
  await inspect(second, q, 189);
  await first.until("els.choice.hidden && !editor.getOption('readOnly') && !els.stdin.disabled");
  assert(await first.js('!sessionStorage.getItem("control-choices:" + token)'));
  await second.js('window.confirm = () => true; els.handIn.click()');
  await second.until('finished && locked');
  await inspect(second, q, 189);
  console.log("ok  conflicting solutions require a choice, both options preserve answer, input and source together");
  // The last autosave can be the first time a tab learns about a conflict.
  await second.js("els.start.click()");
  await second.until("examLive() && tasks.length === 10");
  await remote.js("allowLeave = true");
  await remote.reload("tokenKey && !els.start.disabled");
  await remote.until("tokenKey && !els.start.disabled");
  await remote.js("els.start.click()");
  await remote.until("examLive() && tasks.length === 10");
  assert.equal(await remote.js("token"), await second.js("token"));
  await second.call("Page.bringToFront");
  const last = await second.js("tasks.findIndex(t => !t.parts?.length)");
  await edit(remote, last, 712);
  await edit(second, last, 811);
  await remote.call("Page.bringToFront");
  await remote.js("window.confirm = () => true; els.handIn.click()");
  await remote.until("!els.choice.hidden && !finishing && !locked");
  assert(await remote.js("!els.status.textContent && !els.handIn.disabled && clockHandle && !finished"));
  await inspect(remote, last, 712);
  // Simulate the client clock reaching zero without extending the server's deadline.
  await remote.js("deadline = Date.now() + clockOffset - 1; renderClock()");
  await remote.until("finished && locked && !finishing");
  await inspect(remote, last, 811);
  assert(await remote.js('els.choice.hidden && document.getElementById("local-draft").textContent.includes("print(712)")'));
  console.log("ok  conflict discovered on hand-in resumes the timer, expiry shows the accepted revision and keeps the alternative");

  // An offline tab can be suspended before the other tab's storage event.
  await second.js("allowLeave = true");
  await second.reload();
  await second.until("finished && locked");
  await first.call("Page.enable");
  await first.call("Page.addScriptToEvaluateOnNewDocument", {source:
    'window.addEventListener("storage", event => event.stopImmediatePropagation(), true)'});
  for (const resumeBeforeHandIn of [true, false]) {
    await second.js("els.start.click()");
    await second.until("examLive() && tasks.length === 10");
    const [target, extra] = await second.js('tasks.map((t,i) => !t.parts?.length ? i : -1).filter(i => i >= 0)');
    await first.js("allowLeave = true");
    await first.reload();
    await first.until("examLive() && tasks.length === 10");
    assert.equal(await first.js("token"), await second.js("token"));
    await first.js(`
      window.actualFetch = fetch;
      window.fetch = (url, opts) => url === "/api/control/progress"
        ? Promise.reject(new TypeError("disconnected")) : actualFetch(url, opts);
    `);
    await edit(first, target, 410, false);
    await first.js("sendProgress()");
    await first.until('!els.retrySave.hidden');
    await second.until("filledCount() === 1");
    await edit(second, target, 735);
    await inspect(first, target, 410);
    assert(await first.js("els.choice.hidden"));
    if (resumeBeforeHandIn) {
      await first.js("allowLeave = true");
      await first.reload();
      await first.until('examLive() && !els.choice.hidden && document.getElementById("choice-other").textContent.includes("print(735)")');
      await inspect(first, target, 410);
      await edit(first, extra, 246);
      await second.until("filledCount() === 2");
      await inspect(second, target, 735);
      await inspect(second, extra, 246);
    }
    await second.js('window.confirm = () => true; els.handIn.click()');
    await second.until('finished && locked');
    await first.js("allowLeave = true");
    await first.reload();
    await first.until("finished && locked");
    await inspect(first, target, 735);
    const draft = await first.js('document.getElementById("local-draft")?.textContent');
    assert(draft.includes("print(410)") && draft.includes("input-410") && !draft.includes("print(735)"));
    if (resumeBeforeHandIn) await inspect(first, extra, 246);
  }
  console.log("ok  after missed storage events an offline solution survives reload both before and after peer hand-in");
  await send("Target.disposeBrowserContext", { browserContextId: profile });
}

async function checkConcurrentHandIn(send, site) {
  const profile = (await send("Target.createBrowserContext")).browserContextId;
  const first = await openTab(send, profile);
  await first.visit(site + "/control");
  await first.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Два черновика";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-live";
    document.getElementById("account-form").requestSubmit();
  `);
  await first.until('tokenKey && !els.start.disabled');
  await first.js('els.start.click()');
  await first.until('examLive() && tasks.length === 10');
  await checkFieldsBeforeHandIn(first);
  const second = await openTab(send, profile);
  await second.visit(site + "/control");
  await second.until('examLive() && tasks.length === 10');
  const index = await first.js("tasks.findIndex(t => !t.parts?.length)");
  const edit = (page, value) => page.js(`
    showTask(${index});
    editor.setValue("print(${value})");
    els.stdin.value = "input ${value}";
    els.stdin.dispatchEvent(new Event("input"));
    const field = els.taskView.querySelector("input[name]");
    field.value = "${value}";
    field.dispatchEvent(new Event("input", { bubbles: true }));
    window.confirm = () => true;
    els.handIn.click();
  `);
  await first.js(`
    window.realFetch = fetch;
    window.fetch = async (url, opts) => {
      if (url === "/api/control/grade") await new Promise(resolve => window.finishSend = resolve);
      return realFetch(url, opts);
    };
  `);
  await edit(first, 13);
  await first.until('typeof finishSend === "function"');
  await edit(second, 37);
  await second.until('finished && locked && !finishing');
  await first.js('finishSend()');
  await first.until('finished && locked && !finishing');
  const shown = '[editor.getValue(), els.stdin.value, els.taskView.querySelector("input[name]").value]';
  assert.deepEqual(await second.js(shown), ["print(37)", "input 37", "37"]);
  assert.deepEqual(await first.js(shown), await second.js(shown));
  assert(await first.js('document.querySelector("#local-draft pre")?.textContent.includes("print(13)")'));
  assert(await second.js('els.localDraftLink.hidden && !document.getElementById("local-draft")'));
  await send("Target.disposeBrowserContext", { browserContextId: profile });
  console.log("ok  a late hand-in displays the accepted code, input and answer on both tabs");
}

async function checkExamTabs(send) {
  const site = await startServer("sitting");
  const profile = (await send("Target.createBrowserContext")).browserContextId;
  const pupil = await openTab(send, profile);
  await pupil.visit(site + "/#sum-two");
  await pupil.js(`
    document.getElementById("account-switch").click();
    document.getElementById("student").value = "Учебный зачёт";
    document.getElementById("student-password").value = document.getElementById("student-password2").value = "test-live";
    document.getElementById("account-form").requestSubmit();
  `);
  await pupil.until('studentId && currentProblem?.id==="sum-two"');
  await pupil.js("els.startExam.click()");
  await pupil.until("examMode && currentProblem");
  const ids = await pupil.js("examIds");
  const sibling = await openTab(send, profile);
  await sibling.visit(site + "/");
  await sibling.until("examMode && currentProblem");
  await sibling.js('editor.setValue("print(91)")');
  await pupil.js("els.examSkip.click()");
  await pupil.until("examSkip.size === 1 && currentProblem?.id === examIds[1]");
  await sibling.call("Page.bringToFront");
  await sibling.until('els.examStatus.textContent.includes("пропущено 1")');
  const teacher = await openTab(send);
  await teacher.visit(site + "/teacher");
  await login(teacher);
  await teacher.js('document.getElementById("tab-now").click()');
  const board = 'document.getElementById("now-exams").textContent';
  assert(await teacher.js(`${board}.includes("0/8 · пропущено 1")`));
  console.log("ok  a skipped exam task is visible in both editors and in the teacher's live board");

  // Test fixtures stay in the local harness. Only the current program is typed in the editor.
  const solutions = JSON.parse(readFileSync(join(root, "data", "solution_manifest.json"), "utf8"));
  for (const [index, id] of [...ids.slice(1), ids[0]].entries()) {
    await pupil.until(`currentProblem?.id === ${JSON.stringify(id)} && !els.run.disabled`);
    const program = solutions.find(row => row.id === id).source;
    await pupil.js(`editor.setValue(${JSON.stringify(program)}); els.run.click()`);
    await pupil.until(`lastCheck?.status === "ok" && examSolved.size === ${index + 1}`);
    if (index === 0) {
      await sibling.call("Page.bringToFront");
      await sibling.until('els.examStatus.textContent.includes("сдано 1")');
      assert(await sibling.js('editor.getValue() === "print(91)" && !assistAllowed()'));
    }
    if (index < 7) await pupil.js('els.result.querySelector("[data-next]").click()');
  }
  await sibling.call("Page.bringToFront");
  await sibling.until('els.examStatus.textContent.includes("8 из 8") && els.run.disabled && els.examSkip.disabled');
  assert(await sibling.js('!examSkip.size && els.list.querySelectorAll(".solved").length === 8 && editor.getValue() === "print(91)"'));
  await teacher.js("boardRefresh.click()");
  await teacher.until(`!boardRefresh.disabled && ${board}.includes("8/8 · сдан")`);
  await teacher.js('document.querySelector("#now-exams [data-student-card]").click()');
  assert.equal(await teacher.js('attemptBox.querySelectorAll(".student-task-list .ok").length'), 8);
  await teacher.js('attemptBox.querySelector("[data-close-drawer]").click()');
  console.log("ok  next returns to an outstanding skip, 8/8 closes both tabs and preserves the other draft");

  // Retake the topic, lose the leave response and recover without a second write.
  await pupil.js("els.examExit.click()");
  await pupil.until('!examMode && currentProblem && !els.startExam.disabled');
  await pupil.js("els.startExam.click()");
  await pupil.until('examMode && currentProblem && !examSolved.size');
  await sibling.js("els.examExit.click()");
  await sibling.until("!examMode && currentProblem && !assistAllowed()");
  await sibling.js("els.startExam.click()");
  await sibling.until('examMode && currentProblem');
  assert.equal(await pupil.js("examId"), await sibling.js("examId"));
  await sibling.js('editor.setValue("print(301)")');
  await pupil.call("Page.bringToFront");
  await pupil.js(`
    window.leaves = 0;
    window.realFetch = fetch;
    window.fetch = async (url, opts) => {
      const response = await realFetch(url, opts);
      if (url === "/api/exam" && JSON.parse(opts.body).action === "leave") {
        leaves++;
        window.recoveringLeave = true;
        throw TypeError("disconnected");
      }
      if (window.recoveringLeave && url.startsWith("/api/site?exam_id=")) {
        window.recoveringLeave = false;
        window.dispatchEvent(new Event("focus"));
      }
      return response;
    };
    els.examExit.click();
  `);
  await pupil.until("!examMode && currentProblem && assistAllowed()");
  assert.deepEqual(await pupil.js("[leaves, recoveringLeave]"), [1, false]);
  await sibling.call("Page.bringToFront");
  await sibling.until('els.examStatus.textContent.includes("в другой вкладке") && els.run.disabled');
  assert(await sibling.js('editor.getValue() === "print(301)" && els.examExit.textContent === "К тренировкам"'));
  const downloads = mkdtempSync(join(temp, "exam-draft-"));
  await sibling.call("Page.setDownloadBehavior", { behavior: "allow", downloadPath: downloads });
  assert(await sibling.js('els.examSkip.hidden && !els.examDownload.hidden && !els.examDownload.disabled'));
  await sibling.js("els.examDownload.click()");
  const file = join(downloads, "draft.py");
  for (let i = 0; i < 80 && !existsSync(file); i++) await pause(100);
  assert.equal(readFileSync(file, "utf8"), "print(301)");
  await sibling.js("els.examExit.click()");
  await sibling.until('!examMode && currentProblem && !els.run.disabled && assistAllowed()');
  await teacher.js("boardRefresh.click()");
  await teacher.until(`!boardRefresh.disabled && ${board}.includes("0/8 · прерван") && ${board}.includes("8/8 · сдан")`);
  await teacher.js('boardSearch.value = "Другой ученик"; boardSearch.dispatchEvent(new Event("input"))');
  assert(!await teacher.js(`${board}.includes("Учебный зачёт")`));
  console.log("ok  a dropped leave response, retake and remote exit keep the two scores separate");
  await send("Target.disposeBrowserContext", { browserContextId: profile });
}

async function checkClassroom() {
  const source = await startServer("source");
  const target = await startServer("target");
  const send = launchChrome();
  const first = await openTab(send);
  await checkConsole(first, source);
  await checkRecursiveFrames(first, source);
  await checkBusyDebugger(first);
  await checkCollections(first);
  await handIn(first, source);
  const second = await openTab(send);
  await protectDrafts(first, second, source);
  await checkStudentExit(first, second, source);
  await checkDraftOwnership(send, source);
  await checkUnconfirmedSignIn(send);
  await checkPeerLogout(send, true);
  await checkPeerLogout(send, false);
  await checkEmergencyPaper(send);
  await first.call("Page.bringToFront");
  await transferJournal(first, source, target);
  await checkLogout(first, second, target);
  await checkTeacherStart(first, source);
  await checkCookieFallback(first, second, source);
  const accounts = await startServer("accounts");
  const teacher = await openTab(send);
  const id = await checkAccounts(teacher, accounts);
  const merged = await startServer("merge");
  await mergeClassrooms(teacher, accounts, merged, id);
  await checkRevocation(send, merged);
  await checkPractice(send, merged, source);
  await checkConcurrentHandIn(send, source);
  await checkLostVerdict(send, target);
}

async function checkAssessments() {
  const send = launchChrome();
  await checkExpiredDraft(send);
  await checkPaperTabs(send);
  await checkGradingQueue(send);
  await checkExamTabs(send);
  await checkTeacherStatements(send);
  await checkTeacherOutput(send);
  await checkNetworkCompletion(send);
  await checkCompactResults(send);
  await checkMentorOutput(send);
  await checkLargeCopy(await openTab(send));
}

async function run() {
  // The deadline checks wait through the real grace period. A separate
  // browser keeps their focus, downloads and sessions independent.
  await Promise.all([checkClassroom(), checkAssessments()]);
}

let timer;
try {
  await Promise.race([run(), new Promise((_, reject) => {
    timer = setTimeout(() => reject(Error("Browser test exceeded 120 seconds")), 120000);
  })]);
} finally {
  closing = true;
  clearTimeout(timer);
  for (const child of children.reverse()) {
    if (child.pid && child.exitCode === null && child.signalCode === null) {
      const exited = once(child, "exit");
      child.kill();
      await exited;
    }
  }
  rmSync(temp, { recursive: true, force: true, maxRetries: 3 });
}
