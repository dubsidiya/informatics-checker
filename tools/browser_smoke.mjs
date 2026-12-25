// Optional, dependency-free Chrome test. Both servers are local and disposable.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { setTimeout as pause } from "node:timers/promises";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const temp = mkdtempSync(join(tmpdir(), "checker-browser-"));
const children = [];
const chrome = process.env.CHROME_BIN || [
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
].find(existsSync);

async function startServer(name) {
  const program = `
from http.server import ThreadingHTTPServer
from app import Handler, init_store
init_store()
server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
print(server.server_port, flush=True)
server.serve_forever()
`;
  const server = spawn(process.env.PYTHON || "python3", ["-c", program], {
    cwd: root,
    env: {
      PATH: process.env.PATH, CHECKER_ENV: "test", CHECKER_RUNNER: "local",
      CHECKER_DB: join(temp, name + ".sqlite3"), TEACHER_PIN: "test-teacher-pin",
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
    "--no-default-browser-check", "--remote-debugging-pipe", "--user-data-dir=" + join(temp, "profile"),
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

async function openTab(send) {
  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  const call = (method, params) => send(method, params, sessionId);
  async function js(expression) {
    const response = await call("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (response.exceptionDetails) throw Error(response.exceptionDetails.exception?.description || expression);
    return response.result.value;
  }
  async function until(expression) {
    for (let i = 0; i < 120; i++) {
      if (await js(expression).catch(() => false)) return;
      await pause(100);
    }
    throw Error("Timed out waiting for " + expression);
  }
  async function visit(url) {
    await call("Page.navigate", { url });
    await until(`location.href === ${JSON.stringify(url)} && document.readyState === "complete"`);
  }
  return { call, js, until, visit };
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
  await page.js("window.confirm = () => true; els.handIn.click()");
  await page.until("finished && locked");
  await page.js("window.oldDocument = true");
  await page.call("Page.reload", { ignoreCache: true });
  await page.until("!window.oldDocument && finished && locked && tasks.length === 10");
  assert(await page.js('tasks.every((t,i) => drafts[t.id].code.includes("print("+i+")") && drafts[t.id].stdin.length === 8000)'));
  console.log("ok  hand-in after disconnection, full-size drafts and reload");
}

async function protectDrafts(first, second, site) {
  await first.visit(site + "/#sum-two");
  await first.until('studentId && currentProblem?.id==="sum-two"');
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
  await second.js('document.querySelector("[data-use-draft]").click()');
  assert.equal(await second.js('getCode()'), "print(96)");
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
  await second.js('code.setValue("print(43)");document.querySelector("[data-use-draft]").click()');
  assert.equal(await second.js('code.getValue()'), "print(42)");
  console.log("ok  shared playground, switched without overwriting");
}

async function login(page) {
  await page.until('!loginPanel.classList.contains("hidden") && !loginForm.hidden');
  await page.js('pin.value = "test-teacher-pin"; loginForm.requestSubmit()');
  await page.until("lastLoadedAt > 0 && !loadingSummary");
  await page.js('document.querySelector("[data-view=archive]").click()');
}

async function transferJournal(page, source, target) {
  const downloads = mkdtempSync(join(temp, "downloads-"));
  async function upload(filename) {
    const { root } = await page.call("DOM.getDocument", { depth: 1 });
    const { nodeId } = await page.call("DOM.querySelector", { nodeId: root.nodeId, selector: "#board-import" });
    await page.call("DOM.setFileInputFiles", { files: [join(downloads, filename)], nodeId });
  }
  await page.call("Page.setDownloadBehavior", { behavior: "allow", downloadPath: downloads });
  await page.visit(source + "/teacher");
  await login(page);
  for (const [id, file] of [["backup-json", "backup.json"], ["export-csv", "attempts.csv"], ["export-json", "attempts.json"]]) {
    await page.js(`document.getElementById("${id}").click()`);
    const path = join(downloads, file);
    for (let i = 0; i < 100 && !existsSync(path); i++) await pause(100);
    assert(existsSync(path), "Missing journal download " + file);
  }
  await page.visit(target + "/teacher");
  await login(page);
  await page.js("window.confirm = () => true");
  for (let i = 0; i < 2; i++) {
    await upload("backup.json");
    await page.until('!restoreNote.hidden && board.classList.contains("hidden")');
    await login(page);
    assert.equal(await page.js("summary.total_attempts"), 1);
  }
  for (const file of ["attempts.csv", "attempts.json"]) {
    await page.js("clearNote()");
    await upload(file);
    await page.until('!importOpen.disabled && importNote.textContent.includes("Пропущено — 1")');
    assert.equal(await page.js("summary.total_attempts"), 1);
  }
  console.log("ok  CSV and JSON files download and reimport without duplicates");
  await page.js('document.querySelector("[data-view=controls]").click(); document.querySelector("[data-control]").click()');
  await page.until('attemptBox.querySelectorAll(".control-code").length === 10');
  assert(await page.js(`[...attemptBox.querySelectorAll(".control-code")].every((block,i) =>
    block.textContent === ("#" + "я".repeat(29978) + "\\nprint(" + i + ")").padEnd(30000, " "))`));
  console.log("ok  backup upload twice, one attempt, all ten programs identical");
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

async function run() {
  const source = await startServer("source");
  const target = await startServer("target");
  const send = launchChrome();
  const first = await openTab(send);
  await handIn(first, source);
  const second = await openTab(send);
  await protectDrafts(first, second, source);
  await transferJournal(first, source, target);
  await checkLogout(first, second, target);
}

let timer;
try {
  await Promise.race([run(), new Promise((_, reject) => {
    timer = setTimeout(() => reject(Error("Browser test exceeded 120 seconds")), 120000);
  })]);
} finally {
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
