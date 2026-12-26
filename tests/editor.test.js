const test = require("node:test");
const assert = require("node:assert/strict");
const { analyze, complete, callAt, definitionAt } = require("../web/python-tools.js");
const storage = require("node:fs").readFileSync(require.resolve("../web/storage.js"), "utf8");
const statement = require("node:fs").readFileSync(require.resolve("../web/statement.js"), "utf8");

test("temporary storage keeps edits and deletions ahead of an older disk copy, then recovers", () => {
  const window = {
    localStorage: {
      getItem: () => "old",
      setItem() { throw Error("full"); },
      removeItem() { throw Error("disabled"); },
    },
    get sessionStorage() { throw Error("disabled"); },
  };
  const { local, tab } = require("node:vm").runInNewContext(storage + "\n({local:localCache,tab:sessionCache})", {window});
  assert.equal(local.setItem("a", "new"), false);
  assert.equal(local.getItem("a"), "new");
  assert.equal(tab.getItem("a"), null);
  assert.equal(tab.setItem("a", "hidden"), false);
  assert.equal(tab.getItem("a"), "hidden");
  assert.equal(local.removeItem("a"), false);
  assert.equal(local.getItem("a"), null);
  window.localStorage.setItem = () => {};
  assert.equal(local.setItem("a", "new"), true);
  window.localStorage.getItem = () => "another tab";
  assert.equal(local.getItem("a"), "another tab");
});

test("remote session checks skip hidden tabs and ignore failures or responses from a previous login", async () => {
  const events = {};
  const dom = {
    hidden: true,
    addEventListener(name, fn) { events[name] = fn; },
    setInterval(fn, ms) { events.timer = fn; assert(ms >= 45000 && ms < 60000); },
  };
  let identity = "first", expired = 0, calls = 0, release;
  const ctx = { window: dom, document: dom, fetch: () => {
    calls++;
    return new Promise(resolve => { release = resolve; });
  }};
  const watch = require("node:vm").runInNewContext(storage + "\nwatchRemoteSession", ctx);
  watch("/session", () => identity, () => expired++);
  await events.timer();
  assert.equal(calls, 0);
  dom.hidden = false;
  const old = events.visibilitychange();
  await events.focus();
  assert.equal(calls, 1);
  identity = "second";
  release({ ok: true, json: async () => ({ ok: false }) });
  await old;
  ctx.fetch = async () => { throw Error("offline"); };
  await events.focus();
  ctx.fetch = async () => ({ ok: false, json: async () => ({ ok: false }) });
  await events.online();
  ctx.fetch = async () => ({ ok: true, json: async () => ({}) });
  await events.timer();
  assert.equal(expired, 0);
  ctx.fetch = async () => ({ ok: true, json: async () => ({ ok: false }) });
  await events.timer();
  assert.equal(expired, 1);
});

test("delayed storage events and account lookup cannot overwrite another draft", () => {
  const entries = new Map([["a", "newer"]]);
  const notice = { querySelector: () => ({}) }, warning = { after() {}, querySelector: () => ({}) };
  const context = {
    window: {
      localStorage: {
        getItem: key => entries.get(key) ?? null,
        setItem: (key, value) => entries.set(key, value),
      },
      addEventListener() {},
    },
    document: { createElement: () => notice },
  };
  const connect = require("node:vm").runInNewContext(storage + "\nstudentDrafts", context);
  const drafts = connect(warning, () => {});
  assert.equal(drafts.open("a", "typed before login"), "typed before login");
  assert.equal(entries.get("a"), "newer");
  assert.equal(notice.hidden, false);
  drafts.close();
  drafts.open("b");
  entries.set("b", "from other tab");
  drafts.save("b", "mine");
  assert.equal(drafts.current("b"), false);
  assert.equal(entries.get("b"), "from other tab");
  assert.equal(drafts.open("a"), "typed before login");
  assert.equal(drafts.open("b"), "mine");
  drafts.save("b", "from other tab");
  assert.equal(drafts.current("b"), true);
  assert.equal(notice.hidden, true);
  context.window.localStorage.setItem = () => { throw Error("full"); };
  drafts.save("b", "in memory");
  assert.equal(warning.hidden, false);
  assert.equal(drafts.open("b"), "in memory");
  assert.equal(entries.get("b"), "from other tab");
});

function draftBrowser() {
  const entries = new Map(), tab = new Map();
  const area = data => ({
    getItem: key => data.get(key) ?? null,
    setItem: (key, value) => data.set(key, value),
    removeItem: key => data.delete(key),
  });
  const localStorage = area(entries), sessionStorage = area(tab);
  function reload() {
    const message = {};
    const notice = { querySelector: () => ({}) };
    const warning = { after() {}, querySelector: selector => selector === "p" ? message : {} };
    const context = {
      window: { localStorage, sessionStorage, addEventListener() {} },
      document: { createElement: () => notice },
    };
    const connect = require("node:vm").runInNewContext(storage + "\nstudentDrafts", context);
    return { drafts: connect(warning, () => {}), notice, warning, message };
  }
  return { entries, tab, localStorage, sessionStorage, reload };
}

test("pending edits survive reload per task and owner, including a reset or an empty editor", () => {
  const { entries, tab, reload } = draftBrowser();
  const first = reload();
  const values = ["print(31)", "", null];
  for (const [i, value] of values.entries()) {
    const key = "student:one:practice:draft:" + i;
    entries.set(key, "initial");
    first.drafts.open(key);
    entries.set(key, "other");
    first.drafts.save(key, value);
    first.drafts.close();
  }
  const second = reload();
  assert.equal(second.drafts.open("student:two:practice:draft:0"), null);
  assert.equal(second.drafts.open("student:one:exam:1:draft:0"), null);
  assert.equal(second.drafts.read("student:one:practice:draft:0"), "print(31)");
  for (const [i, value] of values.entries()) {
    const key = "student:one:practice:draft:" + i;
    assert.equal(second.drafts.open(key), value);
    assert.equal(second.notice.hidden, false);
    assert.equal(entries.get(key), "other");
    second.drafts.save(key, "other");
    assert.equal(second.notice.hidden, true);
  }
  assert.equal(tab.size, 0);
});

test("failed draft writes recover in this tab, clear on success and never replace the shared copy on read failure", () => {
  const { entries, tab, localStorage, reload } = draftBrowser();
  const read = localStorage.getItem;
  entries.set("a", "initial");
  const first = reload();
  first.drafts.open("a");
  localStorage.getItem = () => { throw Error("unavailable"); };
  first.drafts.save("a", "mine");
  assert.equal(first.warning.hidden, false);
  assert.equal(entries.get("a"), "initial");
  localStorage.getItem = read;
  const second = reload();
  assert.equal(second.drafts.open("a"), "mine");
  assert.equal(second.warning.hidden, false);
  second.drafts.save("a", "mine again");
  assert.equal(entries.get("a"), "mine again");
  assert.equal(tab.size, 0);
  assert.equal(second.warning.hidden, true);
});

test("damaged tab data and quota failures do not resurrect outdated edits", () => {
  const { entries, tab, localStorage, sessionStorage, reload } = draftBrowser();
  entries.set("a", "shared");
  localStorage.setItem = () => { throw Error("full"); };
  const first = reload();
  first.drafts.open("a");
  first.drafts.save("a", "unsaved");
  assert.equal(reload().drafts.open("a"), "unsaved");
  const [backup] = tab.keys();
  sessionStorage.setItem = () => { throw Error("full"); };
  first.drafts.save("a", "newer");
  assert.equal(first.drafts.read("a"), "newer");
  assert.match(first.message.textContent, /Не удалось сохранить/);
  assert.equal(tab.size, 0);
  for (const value of ["{", "null", '{"value":5,"base":""}']) {
    tab.set(backup, value);
    assert.equal(reload().drafts.open("a"), "shared");
    assert.equal(tab.size, 0);
  }
});

test("submitting a large control paper sends all drafts without the keepalive limit", async () => {
  const control = require("node:fs").readFileSync(require.resolve("../web/control.js"), "utf8");
  const requests = [];
  const dom = {
    cookie: "", addEventListener() {}, getElementById() { return this; },
    querySelectorAll() { return []; }, scrollIntoView() {}, classList: { remove() {} },
    studentAccount: { ready: Promise.resolve(null), loggedIn: () => true, csrf: () => "test" },
  };
  const ctx = {
    document: dom, window: dom, clearTimeout, clearInterval,
    fetch: async (url, opts) => {
      if (opts) requests.push([url, opts]);
      return { ok: true, json: async () => ({
        finished: true, passed: false, score: 0, percent: 0, total: 10,
        results: Array.from({length: 10}, (_, i) => ({id: String(i), ok: false})),
      }) };
    },
  };
  const graded = await require("node:vm").runInNewContext(storage + control + `
    function renderTask() {}
    function showScore() {}
    token = "test";
    tasks = Array.from({length: 10}, (_, i) => ({id: String(i)}));
    for (const task of tasks) drafts[task.id] = {code: "#".repeat(8000)};
    submitGrade();
  `, ctx);
  assert.equal(graded, true);
  assert.deepEqual(requests.map(([url]) => url), ["/api/control/progress", "/api/control/grade"]);
  for (const [, opts] of requests) {
    assert.ok(Buffer.byteLength(opts.body) > 65536);
    assert.ok(!opts.keepalive);
    assert.equal(Object.keys(JSON.parse(opts.body).drafts).length, 10);
  }
});

test("a late site response or offline check cannot reopen a closed classroom", async () => {
  const pending = [], observed = [], events = {};
  const dom = {
    hidden: false,
    addEventListener(name, fn) { events[name] = fn; },
    setInterval(fn, delay) { events.tick = fn; assert.ok(delay >= 7000 && delay < 10000); },
  };
  const ctx = {
    document: dom, window: dom, observed,
    fetch: url => new Promise((resolve, reject) => {
      pending.push({ url, fail: reject, reply: practice => resolve({ ok: true, json: async () => ({ practice }) }) });
    }),
  };
  require("node:vm").runInNewContext(storage + "\nwatchPractice(data => observed.push(data.practice), () => '?assist=1')", ctx);
  const first = events.pageshow();
  const second = events.focus();
  assert.equal(pending[0].url, "/api/site?assist=1");
  pending[1].reply(false);
  await second;
  pending[0].reply(true);
  await first;
  dom.hidden = true;
  await events.tick();
  assert.equal(pending.length, 2);
  dom.hidden = false;
  const third = events.visibilitychange();
  pending[2].fail(Error("offline"));
  await third;
  assert.deepEqual(observed, [false]);
  const fourth = events.online();
  pending[3].reply(true);
  await fourth;
  assert.deepEqual(observed, [false, true]);
});

function draftPage(tabEntries) {
  const control = require("node:fs").readFileSync(require.resolve("../web/control.js"), "utf8");
  const entries = new Map(), requests = [], timers = new Map();
  const nodes = {}, events = {};
  const dom = {
    cookie: "", studentAccount: { ready: Promise.resolve(null) },
    getElementById(id) {
      return nodes[id] ??= { hidden: true, addEventListener() {}, querySelectorAll: () => [] };
    },
    addEventListener(name, fn) {
      const previous = events[name];
      events[name] = previous ? () => Promise.all([previous(), fn()]) : fn;
    },
  };
  const ctx = {
    document: dom, window: dom,
    localStorage: {
      getItem: key => entries.get(key),
      setItem: (key, value) => entries.set(key, value),
    },
    setTimeout(fn, delay) { timers.set(fn, delay); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
    async fetch(url, opts) {
      if (url === "/api/site") return { json: async () => ({}) };
      return new Promise((resolve, reject) => {
        requests.push({
          keepalive: opts.keepalive,
          body: JSON.parse(opts.body),
          fail: reject, reply: (data, status = 200) => resolve({ ok: status === 200, status, json: async () => data }),
        });
      });
    },
  };
  dom.localStorage = ctx.localStorage;
  if (tabEntries) dom.sessionStorage = {
    getItem: key => tabEntries.get(key) ?? null,
    setItem: (key, value) => tabEntries.set(key, value),
    removeItem: key => tabEntries.delete(key),
  };
  const state = require("node:vm").runInNewContext(storage + control + `
    token = "example";
    clockOffset = -86400000;
    tasks = [{ id: "q" }];
    function renderTask() {}
    ({
      edit(value) { answers.q = value; persistProgress(); },
      acceptEdit,
      sendProgress, pickProgress, showTask, resetProgress,
    });
  `, ctx);
  return { ...state, entries, requests, timers, events, ctx, status: nodes["draft-status"], retry: nodes["retry-save"] };
}

test("incomplete or mismatched variants cannot replace a paper or its grade", () => {
  const { ctx } = draftPage();
  const tasks = Array.from({length: 10}, (_, i) => ({id: String(i), title: "Задача", statement: "Условие"}));
  const live = {token: "here", tasks, now: 1, deadline: 9};
  const results = tasks.map(({id}) => ({id, ok: true}));
  const graded = {...live, results, passed: true, finished: true, total: 10, score: 10, percent: 100};
  assert(ctx.validVariant(live));
  assert(ctx.validVariant(graded, "here"));
  for (const bad of [null, {}, {...live, now: null}, {...live, tasks: tasks.slice(1)},
    {...live, tasks: [...tasks.slice(1), tasks[1]]}, {...live, tasks: [null, ...tasks.slice(1)]},
    {...graded, results: []}, {...graded, score: 7}, {...graded, percent: 99},
    {...graded, results: [...results.slice(1), {id: "other", ok: true}]}]) {
    assert.equal(ctx.validVariant(bad), false);
  }
  assert.equal(ctx.validVariant(graded, "different"), false);
});

test("draft recovery keeps only differing pupil fields for the graded variant", () => {
  const { ctx } = draftPage();
  const tasks = [
    {id: "x", title: "Первая"},
    {id: "y", title: "Игра", parts: [{key:"19"}, {key:"20"}, {key:"21"}]},
    {id: "z", title: "Файл", file: "1_3.txt"},
  ];
  const local = {
    token: "PRIVATE",
    answers: {x: 0, y: {19: "1", 20: "2 4", 21: "9", key: "PRIVATE"}, other: "PRIVATE"},
    drafts: {x: {code: "print(0)"}, y: {code: "print(9)", stdin: "1\n2", secret: "PRIVATE"},
      z: {code: ctx.starter(tasks[2])}, other: {code: "PRIVATE"}},
  };
  const used = { answers: {x: "0", y: {19: "1", 20: "1 4", 21: "9"}},
    drafts: {x: {code: "print(0)"}, y: {code: "print(11)"}} };
  const rows = ctx.draftDifferences(tasks, local, used);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].title, "Задача 2 · Игра");
  assert.match(rows[0].content, /Ответ № 20\n2 4/);
  assert.match(rows[0].content, /Ввод\n1\n2/);
  assert.match(rows[0].content, /print\(9\)/);
  assert.doesNotMatch(JSON.stringify(rows), /PRIVATE|print\(11\)/);
  assert.equal(ctx.draftDifferences(tasks, local, local).length, 0);
  assert.equal(ctx.draftDifferences(tasks, {}, used).length, 0);
  assert.equal(ctx.draftDifferences(tasks, local, null).length, 0);
});

test("the runner and debugger cache files by paper revision", async () => {
  const { ctx } = draftPage();
  const hits = [];
  ctx.fetch = async url => {
    hits.push(url);
    return { ok: true, text: async () => String(hits.length) };
  };
  const a = { file: "1_3.txt", file_version: "first" }, b = { ...a, file_version: "second" };
  assert.equal((await ctx.taskFile(a)).file, "1");
  assert.equal((await ctx.taskFile(b)).file, "2");
  assert.equal((await ctx.taskFile(a)).file, "1");
  assert.deepEqual(hits, ["/api/control/file/1_3.txt?v=first", "/api/control/file/1_3.txt?v=second"]);
  ctx.fetch = async () => ({ status: 404, ok: false });
  await assert.rejects(ctx.taskFile({ ...a, file_version: "missing" }), /недоступен/);
});

test("student logout waits for the full control draft before revoking its session", async () => {
  const page = draftPage();
  page.edit("12");
  let save;
  page.events.beforestudentlogout({ detail: { waitUntil(task) { save = task; } } });
  assert.ok(save);
  assert.equal(page.requests.length, 1);
  assert.equal(page.requests[0].keepalive, false);
  assert.equal(page.requests[0].body.answers.q, "12");
  assert.equal(page.requests[0].body.token, "example");
  page.requests[0].reply({ ok: true, state: "saved", expired: false });
  assert.equal((await save).ok, true);
});

test("control field limits count Unicode characters and do not accept partial or invalid edits", () => {
  const page = draftPage();
  const notice = {};
  for (const [kind, size] of [["field", 200], ["code", 30000], ["stdin", 8000]]) {
    assert.equal(page.acceptEdit("я".repeat(size) + "!", kind, notice), false);
    assert.equal(notice.hidden, false);
    assert.match(notice.textContent, /Изменение отменено/);
    assert.equal(page.acceptEdit("🎓".repeat(size), kind, notice), true);
    assert.equal(notice.hidden, true);
    assert.equal(page.acceptEdit("print(\u0000)", kind, notice), false);
  }
});

test("typing does not postpone autosaves and an old acknowledgement cannot clear the new edit", async () => {
  const page = draftPage();
  page.showTask(0);
  page.events.pagehide();
  assert.equal(page.requests.length, 0);
  page.edit("1");
  const firstTimer = page.timers.keys().next().value;
  for (let i = 2; i < 50; i++) page.edit(String(i));
  assert.equal(page.timers.size, 1);
  assert.equal(page.timers.get(firstTimer), 2000);
  const first = firstTimer();
  assert.equal(page.requests[0].body.answers.q, "49");
  assert.ok(page.requests[0].body.savedAt < Date.now() - 86000000);
  page.edit("50");
  page.requests[0].reply({ ok: true, state: "saved", expired: false });
  await first;
  assert.doesNotMatch(page.status.textContent, /сохранён/);
  const second = page.sendProgress();
  assert.equal(page.requests[1].body.answers.q, "50");
  page.requests[1].reply({ ok: true, state: "saved", expired: false });
  await second;
  assert.match(page.status.textContent, /сохранён/);
  page.events.pagehide();
  assert.equal(page.requests.length, 2);
});

test("autosave retries the same draft after disconnection and works without local storage", async () => {
  const page = draftPage();
  page.ctx.localStorage.setItem = () => { throw Error("full"); };
  page.edit("0");
  const first = page.sendProgress();
  page.requests[0].fail(Error("offline"));
  await first;
  assert.equal(page.retry.hidden, false);
  assert.match(page.status.textContent, /Не закрывай/);
  assert.deepEqual([...page.timers.values()], [10000]);
  const retry = page.events.online();
  assert.deepEqual(page.requests[1].body, page.requests[0].body);
  page.requests[1].reply({ ok: true, state: "saved", expired: false });
  await retry;
  assert.equal(page.retry.hidden, true);
  assert.equal(page.timers.size, 0);
  assert.match(page.status.textContent, /сохранён/);
});

test("a control tab preserves its backup until the current edit has a complete acknowledgement", async () => {
  const entries = new Map();
  const key = "control-progress:example";
  const page = draftPage(entries);
  page.ctx.localStorage.setItem = () => { throw Error("full"); };
  page.edit("543");
  const earlier = page.sendProgress();
  page.edit("987");
  page.requests[0].reply({ ok: true, state: "saved", expired: false });
  await earlier;
  assert.equal(JSON.parse(entries.get(key)).answers.q, "987");
  const partial = page.sendProgress();
  page.requests[1].reply({ ok: true });
  await partial;
  assert.match(page.status.textContent, /только в этой вкладке/);
  const next = draftPage(entries);
  assert.equal(next.pickProgress({ savedAt: 123 }).answers.q, "987");
  const confirmed = next.sendProgress();
  next.requests[0].reply({ ok: true, state: "saved", expired: false });
  await confirmed;
  assert.equal(entries.has(key), false);
  assert.match(next.status.textContent, /Черновик сохранён/);
});

test("a control tab backs up only its own unconfirmed edits when shared storage works", async () => {
  const tab = new Map(), page = draftPage(tab);
  const key = "control-progress:example";
  require("node:vm").runInContext('tasks.push({id:"r"}); answers.r="peer"; editedAt.r=20', page.ctx);
  page.edit("410");
  assert.equal(JSON.parse(page.entries.get(key)).answers.r, "peer");
  assert.deepEqual(JSON.parse(tab.get(key)).answers, { q: "410" });
  const saving = page.sendProgress();
  assert.equal("ownEdits" in page.requests[0].body, false);
  assert.equal("ownEdits" in JSON.parse(page.entries.get(key)), false);
  page.edit("411");
  page.requests[0].reply({ ok: true, state: "saved", expired: false });
  await saving;
  assert.equal(JSON.parse(tab.get(key)).answers.q, "411");
  const current = page.sendProgress();
  page.requests[1].reply({ ok: true, state: "saved", expired: false });
  await current;
  assert.equal(tab.has(key), false);
});

test("showing a competing draft does not change the version queued for delivery", async () => {
  const key = "control-progress:example";
  const paper = (answer, stamp) => ({
    answers: {q:answer}, drafts: {q:{code:"print(" + answer + ")",stdin:answer}},
    editedAt:{q:stamp}, savedAt:stamp,
  });
  const tab = new Map([[key, JSON.stringify({...paper("410", 100), ownEdits:true})]]);
  const page = draftPage(tab);
  page.entries.set(key, JSON.stringify(paper("735", 200)));
  const vm = require("node:vm");
  page.ctx.selected = page.pickProgress(paper("10", 50));
  vm.runInContext("answers=selected.answers; drafts=selected.drafts; restoreChoices()",page.ctx);
  assert.equal(page.ctx.mySolution("q").answer, "410");
  assert.equal(page.ctx.savedChoices().q[1].answer,"735");
  const sending = page.sendProgress();
  const body = page.requests[0].body;
  assert.deepEqual([body.answers.q,body.drafts.q.code,body.drafts.q.stdin,body.editedAt.q],
    ["735","print(735)","735",200]);
  page.requests[0].reply({ok:true,state:"saved",expired:false});
  await sending;
  assert.equal(page.ctx.savedChoices().q[0].answer,"410");
  assert.equal(tab.has(key),false);
});

test("a control tab backup never supplants newer shared or server work", () => {
  const key = "control-progress:example";
  const copy = (q, savedAt) => JSON.stringify({ answers: { q }, savedAt });
  const entries = new Map([[key, copy("mine", 142)]]);
  const page = draftPage(entries);
  page.entries.set(key, copy("shared", 205));
  assert.equal(page.pickProgress({ savedAt: 183 }).answers.q, "shared");
  assert.equal(draftPage(entries).pickProgress({ answers: { q: "server" }, savedAt: 318 }).answers.q, "server");
  entries.set(key, copy("future", Date.now() + 86400000));
  assert.equal(page.pickProgress({ savedAt: 183 }).answers.q, "shared");
  entries.set(key, "{");
  assert.equal(page.pickProgress({ savedAt: 183 }).answers.q, "shared");
});

test("question timestamps combine delayed local edits with server work without mixing fields", () => {
  const page = draftPage();
  const { ctx } = page;
  require("node:vm").runInContext('tasks = [{id:"q"}, {id:"r"}, {id:"s"}]', ctx);
  const server = {
    savedAt: 200, current: 1, editedAt: {q: 120, r: 200},
    answers: {q: "12", r: "20"}, drafts: {q: {code: "print(12)"}, r: {code: "print(20)"}},
  };
  const local = {
    savedAt: 190, current: 2, editedAt: {q: 111, s: 190},
    answers: {q: "11", r: "", s: "19"}, drafts: {q: {code: "print(11)"}, s: {code: "print(19)", stdin: "1"}},
  };
  page.entries.set("control-progress:example", JSON.stringify(local));
  const merged = page.pickProgress(server);
  assert.equal(merged.answers.q, "12");
  assert.equal(merged.answers.r, "20");
  assert.equal(merged.answers.s, "19");
  assert.equal(merged.current, 1);
  assert.equal(merged.drafts.s.stdin, "1");
  assert.equal(merged.drafts.q.code, "print(12)");
  assert.equal(page.timers.size, 1);
  page.sendProgress();
  assert.deepEqual(page.requests[0].body.editedAt, { q:120, r:200, s:190 });
  assert.equal(page.requests[0].body.savedAt, 200);
  ctx.saveLocalProgress(server);
  const copy = JSON.parse(page.entries.get("control-progress:example"));
  assert.deepEqual(copy.answers, {q:"12", r:"20", s:"19"});
});

test("clearing an answer is an edit but reading an empty starter in another tab is not", () => {
  const { ctx } = draftPage();
  const old = { savedAt: 10, answers: {q: "1"}, drafts: {q: {code:"print(1)", stdin:"0"}} };
  const changed = { savedAt: 20, answers: {q: ""}, drafts: {q: {code:"", stdin:""}}, editedAt: {} };
  assert.equal(ctx.combineProgress(old, changed).answers.q, "1");
  changed.editedAt.q = 20;
  const merged = ctx.combineProgress(old, changed);
  assert.equal(merged.answers.q, "");
  assert.equal(merged.drafts.q.code, "");
  const later = {savedAt: 30, answers: {q: "1"}, editedAt: {q: 30}};
  assert.equal(ctx.combineProgress(old, later).drafts.q, undefined);
  const game = { parts: [{key:"19"}, {key:"20"}, {key:"21"}] };
  assert(!ctx.sameSolution(game, {answer:{"20":"1 2"}}, {answer:{"20":"1 3"}}));
  assert(!ctx.sameSolution({}, {answer:"—"}, {answer:""}));
});

test("restored local edits keep their timestamp and a stale save stops retrying", async () => {
  const page = draftPage();
  page.entries.set("control-progress:example", JSON.stringify({ answers: { q: "11" }, savedAt: 200 }));
  assert.equal(page.pickProgress({ savedAt: 123 }).answers.q, "11");
  const attempt = page.sendProgress();
  assert.equal(page.requests[0].body.savedAt, 200);
  page.requests[0].reply({ ok: false, state: "stale" });
  await attempt;
  assert.match(page.status.textContent, /свежий черновик/);
  await page.events.online();
  page.events.pagehide();
  assert.equal(page.requests.length, 1);
  assert.equal(page.timers.size, 0);
});

function teacherPage() {
  const teacher = require("node:fs").readFileSync(require.resolve("../web/teacher.js"), "utf8");
  const nodes = {};
  const dom = {
    cookie: "", body: { classList: { add() {}, remove() {} } },
    addEventListener() {}, querySelector() { return this; }, querySelectorAll: () => [],
    getElementById(id) {
      return nodes[id] ??= {
        addEventListener() {}, focus() {}, reset() {}, removeAttribute() {},
        querySelector(selector) { return dom.getElementById(id + " " + selector); },
        classList: { add() {}, remove() {} },
      };
    },
  };
  const ctx = { document: dom, window: dom, clearInterval };
  require("node:vm").runInNewContext(storage + statement + teacher + "\nfunction boot() {}", ctx);
  return { ctx, nodes };
}

test("the teacher sees the saved attempt's task with examples, files and code even if the task was archived", async () => {
  const { ctx, nodes } = teacherPage();
  const problem = {
    id: "original", title: "Задача <1>", statement: "Если a < b,\nвыведи a.",
    input_format: "a & b", output_format: "<число>", archived: true,
    examples: [{ stdin: "<пример>", stdout: "2" }],
    files: [{ name: "схема.png" }, { name: "1 2.csv" }],
  };
  const item = { id: 1, problem_id: problem.id, problem, code: 'print("<b>")' };
  ctx.api = async url => url.includes("brief=1") ? [item] : item;
  await ctx.openAttempt("Имя", "alias", 1);
  const html = nodes.attempt.innerHTML;
  assert.match(html, /<details class="practice-question" open>/);
  assert.equal(nodes["attempt .review-statement"].textContent, problem.statement);
  assert.ok(html.includes("Задача &lt;1&gt;") && html.includes("a &amp; b") && html.includes("&lt;число&gt;"));
  assert.ok(html.includes("&lt;пример&gt;") && html.includes("<code>2</code>"));
  assert.ok(html.includes('/api/problems/original/file/1%202.csv'));
  assert.ok(html.includes('<img src="/api/problems/original/file/' + encodeURIComponent("схема.png") + '"'));
  assert.ok(html.includes('id="attempt-code">print(&quot;&lt;b&gt;&quot;)</pre>'));
  assert.doesNotMatch(html, /data-copy-sample/);
  item.problem = null;
  await ctx.openAttempt("Имя", "original", "");
  assert.match(nodes.attempt.innerHTML, /Условие этой задачи не найдено/);
  assert.match(nodes.attempt.innerHTML, /id="attempt-code">print/);
  assert.doesNotMatch(nodes.attempt.innerHTML, /1%202.csv/);
});

test("the teacher's statement reflows prose while keeping paragraphs, lists and Python indentation", () => {
  const { ctx } = teacherPage();
  const blocks = "\n\n1. Сложи числа\n2. Напечатай сумму\n\ndef f(x):\n    return x";
  const line = "Напишите программу, которая считывает два числа и выводит сумму";
  assert.equal(ctx.reviewText(line + "\nдвух чисел." + blocks), line + " двух чисел." + blocks);
});

test("teacher countdown uses server time, rounds like the pupil clock and stops at zero", () => {
  const { ctx } = teacherPage();
  ctx.Date = { now: () => 1800000 };
  require("node:vm").runInContext("lastLoadedAt = 1799000; summary.now = 9000", ctx);
  assert.equal(ctx.clockLeft(14410), "04:00:00");
  assert.equal(ctx.clockLeft(14409), "03:59:59");
  assert.equal(ctx.clockLeft(70.001), "00:01:01");
  assert.equal(ctx.clockLeft(10.001), "00:00:01");
  assert.equal(ctx.clockLeft(10), "00:00:00");
  assert.equal(ctx.clockLeft(1), "00:00:00");
  assert.equal(ctx.controlClock(null), "—");
});

test("journal upload limits count UTF-8 bytes and only compress full copies", async () => {
  const { ctx } = teacherPage();
  ctx.Blob = Blob;
  const limit = "я".repeat(4_000_000);
  const exact = await ctx.journalBody(limit, "csv", false);
  assert.equal(exact.type, "text/csv");
  assert.equal(exact.size, 8_000_000);
  await assert.rejects(ctx.journalBody(limit + "1", "json", false), /Список попыток/);
  await assert.rejects(ctx.journalBody(limit + "1", "json", true), /Обновите браузер/);
  await assert.rejects(ctx.journalBody(limit.repeat(4) + "1", "json", true), /32 МБ/);
  Object.assign(ctx, { CompressionStream, Response });
  const body = await ctx.journalBody(limit + "1", "json", true);
  assert.equal(body.type, "application/gzip");
  assert.equal(require("node:zlib").gunzipSync(new Uint8Array(await body.arrayBuffer())).toString(), limit + "1");
});

test("a prepared backup never reaches another teacher session", async () => {
  const { ctx } = teacherPage();
  let release, sent = false;
  ctx.journalBody = () => new Promise(resolve => { release = resolve; });
  ctx.fetch = () => { sent = true; };
  const attempt = ctx.uploadJournal("{}", "json", {}, 0);
  ctx.clearTeacherState();
  release(new Blob(["{}"]));
  assert.equal(await attempt, undefined);
  assert.equal(sent, false);
});

test("teacher logout immediately clears private work and waits for a confirmed retry", async () => {
  const { ctx, nodes } = teacherPage();
  nodes.attempt.innerHTML = "paper";
  nodes["account-list"].innerHTML = "name";
  ctx.fetch = async () => { throw new Error("offline"); };
  await ctx.signOut();
  assert.equal(nodes.attempt.innerHTML, "");
  assert.equal(nodes["account-list"].innerHTML, "");
  assert.equal(nodes["login-form"].hidden, true);
  assert.equal(nodes["retry-logout"].hidden, false);
  assert.match(nodes["login-error"].textContent, /не подтверждён/);
  ctx.fetch = async () => ({ ok: true, json: async () => ({}) });
  await ctx.signOut();
  assert.equal(nodes["login-form"].hidden, true);
  ctx.fetch = async () => ({ ok: true, json: async () => ({ok: true}) });
  await ctx.signOut();
  assert.equal(nodes["retry-logout"].hidden, true);
  assert.equal(nodes["login-form"].hidden, false);
});

test("a late account save cannot populate the next teacher session", async () => {
  const { ctx, nodes } = teacherPage();
  const form = nodes["account-create"];
  const button = form.querySelector('button[type="submit"]');
  let release;
  let calls = 0;
  ctx.fetch = () => {
    calls++;
    return new Promise(resolve => { release = resolve; });
  };
  const details = { action: "create", student: "Пример", password: "temp-test" };
  const result = ctx.saveAccount(form, details);
  await ctx.saveAccount(form, details);
  assert.equal(calls, 1);
  assert.equal(button.disabled, true);
  ctx.clearTeacherState();
  assert.equal(button.disabled, false);
  nodes["account-note"].textContent = "Новый вход";
  release({ ok: true, json: async () => ({ ok: true, created: true, student: "Пример", accounts: [] }) });
  await result;
  assert.equal(nodes["account-list"].innerHTML, "");
  assert.equal(nodes["account-note"].textContent, "Новый вход");
});

test("the discussion list filters individual attempts and keeps the best result separate", () => {
  const { ctx, nodes } = teacherPage();
  const run = script => require("node:vm").runInContext(script, ctx);
  run(`
    problems = [{id: "p", title: "Сумма", topic: "Циклы"}];
    summary.students = [{name: "Имя <b>", id: "s", problems: {p: {
      ts: 500, attempts: 2, best_status: "ok", best_attempt_id: 8, discussion_id: 7
    }}}];
    summary.discussions = [{id: 7, problem_id: "p", student_id: "s", student: "Имя <b>", ts: 450, label: "Уточнить"}];
    renderDiscussions();
    renderGrid();
  `);
  assert.match(nodes["discuss-list"].innerHTML, /data-attempt="7"/);
  assert.match(nodes["discuss-list"].innerHTML, /Имя &lt;b&gt;/);
  assert.match(nodes.grid.innerHTML, /cell-result"[^>]+data-attempt="8"/);
  assert.match(nodes.grid.innerHTML, /discussion-mark"[^>]+data-attempt="7"/);
  run('query = "другой"; renderDiscussions()');
  assert.equal(nodes["discuss-count"].hidden, true);
  run('query = "сумма"; renderDiscussions()');
  assert.equal(nodes["discuss-count"].textContent, 1);
  run('period = "today"; loadedSince = 460; renderDiscussions()');
  assert.doesNotMatch(nodes["discuss-list"].innerHTML, /data-attempt/);
  ctx.clearTeacherState();
  assert.equal(nodes["discuss-list"].innerHTML, "");
});

test("only the relevant control program gets a discussion prompt and escaped line highlight", () => {
  const { ctx } = teacherPage();
  const rows = [
    { id: "n", ok: true, code: "print(42)" },
    { id: "game", part: "19", code: "# <chat>\nprint(12)", ok: true },
    { id: "game", part: "20", ok: false },
  ];
  const notes = [{ row: 1, line: 1, reason: "Подпись <b>", question: "Как работает цикл?" }];
  const [clean, marked] = ctx.controlReviewGroups(rows, notes);
  assert.doesNotMatch(ctx.controlReviewHtml(clean), /discussion-note/);
  const html = ctx.controlReviewHtml(marked);
  assert.equal(html.split("discussion-note").length, 2);
  assert.match(html, /Подпись &lt;b&gt;/);
  assert.match(html, /<mark># &lt;chat&gt;<\/mark>\nprint\(12\)/);
  assert.match(html, /не доказывает использование ИИ/);
});

test("the teacher sees the shared game code for a mistake in question 20", () => {
  const { ctx } = teacherPage();
  const groups = ctx.controlReviewGroups([
    { id: "g1", title: "Игра · Задание 19", part: "19", code: "print(19)", ok: true },
    { id: "g1", title: "Игра · Задание 20", part: "20", answer: "<20>", ok: false },
    { id: "g1", title: "Игра · Задание 21", part: "21", ok: true },
    { id: "g2", part: "19", answer: 0, ok: true, code: "print(22)" },
    { title: "Ранняя запись", ok: false },
  ]);
  assert.equal(groups.length, 3);
  assert.equal(groups[0].ok, false);
  assert.equal(groups[0].title, "Игра");
  assert.equal(groups[1].ok, true);
  const html = ctx.controlReviewHtml(groups[0]);
  assert.match(html, /class="bad"/);
  assert.match(html, /control-answer bad">№ 20/);
  assert.match(html, /&lt;20&gt;/);
  assert.equal(html.split("print(19)").length, 2);
  assert.match(ctx.controlReviewHtml(groups[1]), /ученика — 0/);
});

test("the teacher can only rerun programs with a known input and original file", () => {
  const { ctx } = teacherPage();
  const row = { id: "p", code: "\nprint(input())", archived: true, question: { file: "a.txt" } };
  const html = () => ctx.controlReviewHtml(ctx.controlReviewGroups([row])[0], 24);
  assert.doesNotMatch(html(), /data-check-output/);
  row.stdin = "\n<file>";
  assert.doesNotMatch(html(), /data-check-output/);
  row.question.file_version = "a".repeat(64);
  assert.match(html(), /data-check-output="p" data-paper="24"/);
  assert.match(html(), /<code>\n&lt;file&gt;/);
  row.stdin = "";
  assert.match(html(), /data-check-output/);
  delete row.stdin;
  assert.doesNotMatch(html(), /data-check-output/);
});

test("an interrupted replay cannot replace the output of the next one", async () => {
  const { ctx, nodes } = teacherPage();
  const button = ctx.document.getElementById("run");
  button.dataset = { paper: "17", checkOutput: "p" };
  button.closest = () => button;
  const requests = [];
  Object.assign(ctx, { AbortController, setTimeout, clearTimeout });
  ctx.fetch = (url, opts) => new Promise(resolve => requests.push({ opts, reply: data =>
    resolve({ ok: true, json: async () => data }) }));
  const old = ctx.checkControlOutput(button);
  await ctx.checkControlOutput(button);
  assert.ok(requests[0].opts.signal.aborted);
  assert.match(nodes["run [role=status]"].textContent, /остановлен/);
  const current = ctx.checkControlOutput(button);
  requests[0].reply({ ok: true, stdout: "17", stderr: "", status: "ok", comparison: "match" });
  await old;
  assert.equal(button.textContent, "Остановить");
  assert.equal(nodes["run pre"].textContent, "");
  requests[1].reply({ ok: true, stdout: "41", stderr: "", status: "ok", comparison: "different" });
  await current;
  assert.equal(nodes["run pre"].textContent, "41");
  assert.match(nodes["run [role=status]"].textContent, /отличается/);
  assert.throws(() => ctx.comparisonMessage({ ok: true, status: "ok", comparison: "match" }));
  assert.throws(() => ctx.comparisonMessage({ ok: true, status: "ok", stdout: "1", stderr: "" }));
});

test("the teacher can read one complete statement per game and download the pupil file", () => {
  const { ctx } = teacherPage();
  const parts = [19, 20, 21].map(key => ({ label: "Задание " + key, prompt: "S < " + key }));
  const question = { statement: "Игра <пример>", parts };
  const [game] = ctx.controlReviewGroups(parts.map((part, i) => ({
    id: "g1", title: "Игра · " + part.label, part: String(i + 19), question: i ? undefined : question,
  })));
  const html = ctx.controlReviewHtml(game);
  assert.equal(html.split("<details").length, 2);
  assert.match(ctx.controlReviewHtml({ ...game, code: "print(2)" }), /class="control-question" open/);
  assert.doesNotMatch(html, /class="control-question" open/);
  assert.match(html, /Игра &lt;пример&gt;/);
  for (const key of [19, 20, 21]) assert.ok(html.includes("S &lt; " + key));
  assert.equal(ctx.controlQuestionHtml(undefined), "");
  const file = ctx.controlQuestionHtml({ statement: "Найди пару", file: "1_3.txt" });
  assert.match(file, /текущего банка/);
  const saved = ctx.controlQuestionHtml({ statement: "Пары", file: "1_3.txt", file_version: "original" }, true);
  assert.match(saved, /Условие при сдаче/);
  assert.ok(saved.includes("1_3.txt?v=original"));
  assert.match(file, /href="\/api\/control\/file\/1_3.txt" download="1_3.txt"/);
});

function practicePage() {
  const app = require("node:fs").readFileSync(require.resolve("../web/app.js"), "utf8");
  const catalog = require("node:fs").readFileSync(require.resolve("../web/catalog.js"), "utf8");
  const dom = { addEventListener() {}, getElementById() { return this; } };
  const ctx = { document: dom, window: dom, studentDrafts: () => ({}), watchPracticePage() {},
    crypto: require("node:crypto").webcrypto };
  // Load page functions without starting the network client or mounting the tutor.
  require("node:vm").runInNewContext(statement + catalog + app +
    "\nfunction boot() {} function setupEditor() {} function bindTutorUi() {}", ctx);
  return ctx;
}

test("catalog keeps exact numbers and aliases distinct and normalizes Russian text", () => {
  const search = practicePage().catalogSearch(() => {});
  const rows = [
    { id: "ege19-157", title: "ЕГЭ 19.157 — Демо", topic: "ЕГЭ 19–21", exam_number: 19 },
    { id: "ege20-157", title: "ЕГЭ 20.157 — Демо", topic: "ЕГЭ 19–21", exam_number: 20 },
    { id: "ege27-98-2027", title: "ЕГЭ 27.98 — координаты", topic: "ЕГЭ 27", exam_number: 27 },
    { id: "a", aliases: ["author-io-13"], title: "Сумма трёх", topic: "ввод-вывод" },
  ];
  const results = text => Array.from(search.search(rows, text).items, row => row.id);
  for (const text of ["20", "№ 20", "ЕГЭ №20.157", "ege20-157", "20 157"]) {
    assert.deepEqual(results(text), ["ege20-157"]);
  }
  assert.deepEqual(results("20.15"), []);
  assert.deepEqual(results("27.98"), ["ege27-98-2027"]);
  assert.deepEqual(results("  ТРЕХ  сумма "), ["a"]);
  assert.deepEqual(results("author-io-13"), ["a"]);
});

test("pending check follows the exact code, student, exercise and exam until confirmed", () => {
  const entries = new Map();
  function page(student, exam) {
    const ctx = practicePage();
    ctx.sessionCache = {
      getItem: key => entries.get(key) ?? null,
      setItem: (key, value) => entries.set(key, value),
      removeItem: key => entries.delete(key),
    };
    require("node:vm").runInNewContext(`studentId=${JSON.stringify(student)}; examId=${exam}; examMode=!!examId`, ctx);
    return ctx;
  }
  const first = page("pupil", null);
  const key = first.beginCheck("sum-two", "print(2)");
  assert.match(key, /^[a-f0-9]{32}$/);
  const reload = page("pupil", null);
  assert.equal(reload.beginCheck("sum-two", "print(2)"), key);
  assert.notEqual(page("other", null).beginCheck("sum-two", "print(2)"), key);
  assert.notEqual(page("pupil", 1).beginCheck("sum-two", "print(2)"), key);
  assert.notEqual(reload.beginCheck("another", "print(2)"), key);
  assert.notEqual(reload.beginCheck("sum-two", "print(2)\n"), key);
  entries.set(reload.pendingCheckKey("sum-two"), "{");
  assert.equal(reload.pendingCheck("sum-two", "print(2)"), null);
});

test("practice check needs the right submission, verdict, counters and exam progress", () => {
  const ctx = practicePage();
  const { checkConfirmed } = ctx;
  const key = "a".repeat(32);
  const result = {submission_id: key, attempt_id: 1, status: "ok", message: "ok",
    tries: 1, failed_attempts: 0, passed: 5, total: 5, tests: [], practice_assist: false, solution_available: false};
  assert(checkConfirmed(result, key, null));
  assert(checkConfirmed({...result, status: "syntax", passed: 0}, key, null));
  for (const change of [{status: "pending"}, {attempt_id: null}, {tries: 0}, {failed_attempts: -1},
    {passed: 4}, {total: NaN}, {submission_id: "b".repeat(32)}, {tests: null}, {practice_assist: undefined}]) {
    assert(!checkConfirmed({...result, ...change}, key, null));
  }
  require("node:vm").runInNewContext(`
    examMode = true; examId = 17; examIds = ["sum-two", "sum-1-n"]; currentId = "sum-two";
  `, ctx);
  assert(!checkConfirmed(result, key, 17));
  result.exam = {id: 17, solved_ids: ["sum-two"], skipped_ids: [], status: "done"};
  assert(checkConfirmed(result, key, 17));
  assert(!checkConfirmed(result, key, 18));
  result.exam.solved_ids = ["sum-1-n"];
  assert(!checkConfirmed(result, key, 17));
  result.exam.solved_ids = ["sum-two", "other"];
  assert(!checkConfirmed(result, key, 17));
});

test("a delayed skip or another sitting cannot undo accepted exam work", () => {
  const ctx = practicePage();
  require("node:vm").runInNewContext(`
    examMode = true; examId = 9; examIds = ["a","b","c"]; currentId = "b";
    renderList = () => {}; els.result.querySelector = () => null;
    const sync = (id, status, solved_ids, skipped_ids) => syncExamProgress({id, status, solved_ids, skipped_ids});
    sync(9, "live", ["b"], ["a"]);
    sync(9, "live", [], ["b"]);
    sync(8, "done", ["a","b","c"], []);
  `, ctx);
  assert.equal(require("node:vm").runInNewContext(
    'JSON.stringify([[...examSolved], [...examSkip], examClosed])', ctx), '[["b"],["a"],false]');
  require("node:vm").runInNewContext('sync(9, "left", ["b"], ["a"]); sync(9, "live", ["a"], [])', ctx);
  assert.equal(require("node:vm").runInNewContext('examClosed && els.run.disabled && !examSolved.has("a")', ctx), true);
});

test("table starter and reading help use the same delimiter, file and cell type", () => {
  const ctx = practicePage();
  for (const [name, tags, row] of [
    ["9-187.csv", ["ege9", "letter_cells"], "line.strip().split(';')"],
    ["9-160.csv", ["ege9"], "list(map(int, line.strip().split(';')))"],
    ["9-228.txt", ["ege9"], "list(map(int, line.split()))"],
  ]) {
    const problem = { files: [{ name }], tags, title: "Задача" };
    const code = `for line in open('${name}'):\n    a = ${row}`;
    assert.equal(ctx.readingGuide(problem).code, code);
    assert.ok(ctx.starterFor(problem).includes(code));
  }
});

test("every published file exercise offers input help with its public filenames in practice only", () => {
  const page = practicePage();
  const ids = new Set(Object.values(require("../data/ege_bank.json")).flat());
  const tasks = require("../data/problems.json").filter(p => ids.has(p.id));
  const checked = [];
  for (const problem of tasks) {
    const files = problem.files?.map(path => ({ name: path.split("/").pop() })) || [];
    const card = { ...problem, files };
    if (!files.length || files.every(f => f.name.endsWith(".png"))) {
      if (/ввода нет/i.test(problem.input_format) && !problem.tags.includes("ip_restore")) {
        assert.equal(page.showReadingGuide(card), false, problem.id);
      }
      continue;
    }
    const guide = page.readingGuide(card);
    assert.equal(page.showReadingGuide(card), true, problem.id);
    for (const file of files) assert.ok(guide.code.includes(file.name), problem.id + " " + file.name);
    const locked = { ...card, practice_assist: false };
    assert.equal(page.showReadingGuide(locked), false, problem.id);
    assert.ok(!page.starterFor(locked).includes("open("));
    checked.push(problem.id);
  }
  assert.equal(checked.length, 211);
});

test("data guides handle headers, matrices, dependencies, multi-field records and decimal commas", () => {
  const page = practicePage();
  const code = (tag, name, ...extra) => page.readingGuide({tags:[tag, ...extra], files:[{name}]}).code;
  assert.match(code("ege18", "grid.txt"), /RIGHT[\s\S]+DOWN/);
  assert.match(code("ege22", "times.csv"), /\*deps[\s\S]+processes\[pid\] = \(duration, deps\)/);
  assert.match(code("ege26", "26-82.txt"), /line\.split\(\)/);
  assert.match(code("ege27", "27-66a.txt", "coordinates"), /map\(float, line.replace\(',', '\.'\).split\(\)\)/);
  const pictures = {files:[{name:"map.png"}], input_format:"Ввода нет."};
  assert.equal(page.showReadingGuide(pictures),false);
  assert.equal(page.fileAlias({ tags: ["ege3"], files: [{name:"Товар.csv"},{name:"Магазин.csv"}] }),"");
});

function hints(source, files = []) {
  return complete(analyze(source), source.length, files)?.items.map(item => item.name) || [];
}

test("complete by inferred type, including differently named objects", () => {
  assert.deepEqual(hints("суммы = []\nсуммы.ap"), ["append"]);
  assert.deepEqual(hints("a = input().strip()\na.sp"), ["split", "splitlines"]);
  assert.deepEqual(hints("x = [n for n in range(5)]\nx.so"), ["sort"]);
  assert.deepEqual(hints("with open('a.txt') as data:\n    data.re"), ["read", "readline", "readlines"]);
  assert.deepEqual(hints("visits = {}\nvisits.it"), ["items"]);
  assert.deepEqual(hints("k = set()\nk.di"), ["difference", "discard"]);
});

test("complete imports, aliases and local functions", () => {
  assert.deepEqual(hints("from itertools import perm"), ["permutations"]);
  assert.deepEqual(hints("import math as m\nm.sq"), ["sqrt"]);
  assert.deepEqual(hints("def squares(vals):\n    return vals\nsqu"), ["squares"]);
  assert.deepEqual(hints("total_sum = 0\nprint(total_s"), ["total_sum"]);
});

test("import lists, aliases, calls and constants have distinct completions", () => {
  const item = (s, name) => complete(analyze(s), s.length, [], true)?.items.find(x => x.name === name);
  assert.equal(item("from itertools import product as words, per", "permutations").kind, "импорт");
  assert.equal(item("from ipaddress import (ip_address,\n    ip_n", "ip_network").kind, "импорт");
  assert.equal(item("from itertools import product as words\nfor w in wo", "words").signature, "*iterables, repeat=1");
  assert.equal(item("from itertools import *\nfor w in pe", "permutations").kind, "функция");
  assert.equal(item("from functools import *\n@lr", "lru_cache").kind, "функция");
  assert.equal(item("from functools import cache\n@ca", "cache").kind, "декоратор");
  assert.equal(item("from math import ceil as up\nup", "up").kind, "функция");
  assert.equal(item("from math import *\npi", "pi").kind, "значение");
  assert.equal(item("from string import digits as numbers\nnu", "numbers").kind, "значение");
  assert.equal(item("from custom import ceil\nce", "ceil").kind, "импорт");
  assert.equal(item("from math import ceil\nceil = 0\nce", "ceil").kind, "переменная");
  assert.equal(item("from custom import *\npr", "product"), undefined);
  assert.equal(item("import math as m\nm.pi", "pi").kind, "значение");
  assert.equal(item("from math import (ceil as ce", "ceil"), undefined);
});

test("direct calls in published EGE programs complete with the imported function", () => {
  const ids = new Set(Object.values(require("../data/ege_bank.json")).flat());
  const checked = new Set();
  for (const { id, source } of require("../data/solution_manifest.json")) {
    if (!ids.has(id) || !source.includes("from ")) continue;
    const parsed = analyze(source);
    const imported = new Set();
    parsed.tree.iterate({ enter(cursor) {
      if (cursor.name === "ImportStatement" && cursor.node.getChild("from")) {
        const keyword = cursor.node.getChild("import");
        for (const entry of cursor.node.getChildren("VariableName")) {
          if (entry.from > keyword.to && entry.nextSibling?.name !== "as") imported.add(source.slice(entry.from, entry.to));
        }
      }
      const callee = cursor.name === "Decorator" ? cursor.node.getChild("ArgList")?.prevSibling
        : cursor.name === "CallExpression" ? cursor.node.firstChild : null;
      if (callee?.name !== "VariableName") return;
      const name = source.slice(callee.from, callee.to);
      if (!imported.has(name)) return;
      const match = complete(parsed, callee.to - 1, [], true)?.items.find(item => item.name === name);
      assert.equal(match?.kind, "функция", id + " " + name);
      checked.add(name);
    } });
  }
  for (const name of ["product", "ceil", "permutations", "ip_network", "lru_cache"]) assert.ok(checked.has(name), name);
});

test("locals, parameters and imports stay in the Python block that defines them", () => {
  const module = "net = ip_network(s)\n";
  const helper = "def aggregate(mask_length):\n    from math import ceil as round_up\n    net = []\n    local_count = 0\n";
  assert.deepEqual(hints(module + helper + "    net.ap"), ["append"]);
  assert.deepEqual(hints(module + helper + "net.netm"), ["netmask"]);
  assert.deepEqual(hints(module + helper + "def next_task():\n    net.br"), ["broadcast_address"]);
  assert.deepEqual(hints(helper + "mask_l"), []);
  assert.deepEqual(hints(helper + "round_u"), []);
  assert.deepEqual(hints(helper + "loca"), []);
  assert.deepEqual(hints("def outer():\n    def nested(): pass\n    nes"), ["nested"]);
  assert.deepEqual(hints("def outer():\n    def nested(): pass\nnes"), []);
  assert.deepEqual(hints("if True:\n    local_count = 0\nloca"), ["local_count"]);
  assert.deepEqual(hints(module + "def inspect(net):\n    net=[]\ncopy = net\ncopy.netm"), ["netmask"]);
});

test("typed IP parameters, closures, class bodies and inline functions use their own bindings", () => {
  assert.deepEqual(hints("def mask(net: IPv4Network):\n    return net.pref"), ["prefixlen"]);
  assert.deepEqual(hints("from ipaddress import IPv4Network as Network\ndef mask(net: Network):\n    return net.netm"), ["netmask"]);
  assert.deepEqual(hints("import ipaddress as ips\ndef make(s) -> ips.IPv4Network:\n    return ips.ip_network(s)\nmake(x).netm"), ["netmask"]);
  assert.deepEqual(hints("def mask(net: IPv4Network):\n    def inner():\n        return net.bro"), ["broadcast_address"]);
  assert.deepEqual(hints("def show(*args, **kwargs):\n    kwargs.ge"), ["get"]);
  const klass = "net = ip_network(s)\nclass Test:\n    net = []\n";
  assert.deepEqual(hints(klass + "    net.ap"), ["append"]);
  assert.deepEqual(hints(klass + "    def mask(self):\n        return net.netm"), ["netmask"]);
  assert.deepEqual(hints("fn = lambda network: netw"), ["network"]);
  assert.deepEqual(hints("fn = lambda network: network\nnetw"), []);
  assert.deepEqual(hints("net = ip_network(s)\nfor net in net.host"), ["hosts", "hostmask"]);
});

test("manual completion uses the indentation of an empty line after a function", () => {
  const has = (source, name) => !!complete(analyze(source), source.length, [], true)?.items.some(x => x.name === name);
  const body = "def outer(param):\n    def inner(local):\n        return local\n";
  assert(has(body + "        ", "local"));
  assert(!has(body + "    ", "local"));
  assert(has(body + "    ", "param"));
  assert(!has(body, "param"));
});

test("signature help and go-to-definition resolve the name at the cursor", () => {
  const src = "def score(x): return x\nscore(1)\ndef score(x, y): return x+y\nscore(1, 2)";
  assert.equal(callAt(analyze(src), src.indexOf("1)")).params, "x");
  assert.equal(callAt(analyze(src), src.lastIndexOf("2)")).params, "x, y");
  const shadow = "def score(x): return x\nscore = []\nscore(";
  assert.equal(callAt(analyze(shadow), shadow.length), null);
  const code = "mask = 24\ndef ip(mask):\n    return mask\nprint(mask)\nmask = 8";
  const parsed = analyze(code);
  assert.equal(definitionAt(parsed, code.indexOf("mask\n")), code.indexOf("mask):"));
  assert.equal(definitionAt(parsed, code.indexOf("mask)\n")), 0);
  const gen = "ip = 4\nsum(ip.is_private for ip in net)";
  assert.equal(definitionAt(analyze(gen), gen.indexOf("ip.")), gen.indexOf("ip in"));
  const prop = "netmask = 1\nprint(net.netmask)";
  assert.equal(definitionAt(analyze(prop), prop.lastIndexOf("netmask")), null);
});

test("EGE 13 imports names without parentheses, then offers the imported constructors as calls", () => {
  const item = (s, name) => complete(analyze(s), s.length)?.items.find(x => x.name === name);
  assert.equal(item("from ipaddress import ip_n", "ip_network").kind, "импорт");
  for (const header of ["from ipaddress import ip_address, ip_network", "from ipaddress import *"]) {
    assert.equal(item(header + "\nip_n", "ip_network").kind, "функция");
    assert.equal(item(header + "\nip_a", "ip_address").signature, "address");
    assert.deepEqual(hints(header + "\nx = ip_network(s, st").slice(0, 2), ["strict=False", "strict=True"]);
    assert.deepEqual(hints(header + "\nx = ip_network(s, strict=F"), ["False"]);
  }
  const alias = "from ipaddress import ip_network as network\nnetwork('192.0.2.10/28', ";
  assert.equal(callAt(analyze(alias), alias.length).index, 1);
  assert.equal(item(alias + "st", "strict=False").kind, "аргумент");
  assert.equal(item("import ipaddress as ips\nips.IPv4N", "IPv4Network").signature, "address, strict=True");
  assert(!hints("x = input('ip', st").includes("strict=False"));
});

test("network attributes, methods, masks and address loops use their actual type", () => {
  const start = "import ipaddress as ips\nсеть = ips.ip_network('192.0.2.10/28', strict=False)\n";
  const list = complete(analyze(start + "сеть."), start.length + 5).items;
  for (const name of ["network_address", "netmask", "hostmask", "prefixlen", "num_addresses", "broadcast_address"]) {
    assert.equal(list.find(x => x.name === name)?.kind, "свойство");
  }
  assert.equal(list.find(x => x.name === "hosts").kind, "метод");
  assert.deepEqual(hints(start + "сеть.host"), ["hosts", "hostmask"]);
  assert(!list.some(x => x.name === "append"));
  assert.deepEqual(hints("from ipaddress import ip_network as make\nmake(s).bro"), ["broadcast_address"]);
  assert.deepEqual(hints(start + "сеть.num_addresses.bit_"), ["bit_count", "bit_length"]);
  assert.deepEqual(hints(start + "сеть.netmask.p"), ["packed"]);
  assert.deepEqual(hints(start + "сеть[1].is_pr"), ["is_private"]);
  assert.deepEqual(hints(start + "list(сеть.hosts())[0].pa"), ["packed"]);
  assert.deepEqual(hints(start + "next(iter(сеть)).pa"), ["packed"]);
  assert.deepEqual(hints(start + "for адрес in сеть:\n    адрес.pa"), ["packed"]);
  assert.deepEqual(hints(start + "for a in сеть.hosts():\n    a.is_g"), ["is_global"]);
  assert.deepEqual(hints(start + "for n in сеть.subnets():\n    n.netm"), ["netmask"]);
  assert.deepEqual(hints(start + "for i, addr in enumerate(сеть):\n    addr.co"), ["compressed"]);
  assert.deepEqual(hints(start + "for ip in сеть:\n    int(ip).bit_c"), ["bit_count"]);
  assert.deepEqual(hints(start + "bin(int(сеть[0]))[2:].co"), ["count"]);
  assert.deepEqual(hints("n = IPv4Network(s)\nn = []\nn.ap"), ["append"]);
  assert.deepEqual(hints("n = ip_network(s)\n# n.ne"), []);
  assert.deepEqual(hints("ip_network('192.0.2."), []);
});

test("editing a previous line or a comprehension keeps the appropriate IP binding", () => {
  const atCursor = (s) => complete(analyze(s.replace("|", "")), s.indexOf("|"), [], true).items.map(x => x.name);
  const base = "net = ip_network(address, strict=False)\n";
  assert.deepEqual(atCursor(base + "print(net.netm|)\nnet = []"), ["netmask"]);
  assert.deepEqual(atCursor(base + "for addr in net:\n    addr = addr.pa|"), ["packed"]);
  assert.deepEqual(atCursor(base + "a = [addr.is_pr| for addr in net]"), ["is_private"]);
  assert.deepEqual(atCursor(base + "a = [addr.pa| for i, addr in enumerate(net)]"), ["packed"]);
  assert.deepEqual(atCursor(base + "a = sum(i.bit_c| for (i, addr) in enumerate(net))"), ["bit_count"]);
  assert.deepEqual(atCursor(base + "a = {addr.co|: i for i, addr in enumerate(net.hosts())}"), ["compressed"]);
  assert.deepEqual(hints(base + "for (i, addr) in enumerate(net):\n    addr.pa"), ["packed"]);
  assert.deepEqual(atCursor(base + "a = []\nsum(a.co| for a in net.hosts())"), ["compressed"]);
  assert.deepEqual(hints(base + "a = []\nsum(a.is_private for a in net.hosts())\na.ap"), ["append"]);
  assert.deepEqual(atCursor("ip_network(s, |)"), ["strict=False", "strict=True"]);
  assert.deepEqual(atCursor("ip_network(s, strict=|)"), ["False", "True"]);
  assert(!atCursor("ip_network(s, st|rict=True)").includes("strict=False"));
});

test("EGE 13 keeps addresses and subnet types through slices and iteration", () => {
  const net = "from ipaddress import *\nnet = ip_network('192.0.2.0/29')\n";
  const packed = [
    "for ip in list(net)[1:-1]:\n    ip.pa",
    "ips = tuple(net.hosts())[::-1]\nips[-1].pa",
    "ips = sorted(net, key=int)\nips[0].pa",
    "for ip in reversed(list(net)):\n    ip.pa",
    "for ip in set(net.hosts()):\n    ip.pa",
    "ip = next(filter(int, net))\nip.pa",
    "for i, ip in enumerate(sorted(net.hosts())[1:]):\n    ip.pa",
    "for ip, mask in zip(net, net.subnets()):\n    ip.pa",
    "def first(ips: list[IPv4Address]):\n    return ips[0].pa",
  ];
  for (const source of packed) assert.deepEqual(hints(net + source), ["packed"], source);
  assert.deepEqual(hints(net + "for ip, mask in zip(net, net.subnets()):\n    mask.netm"), ["netmask"]);
  assert.deepEqual(hints(net + "subs = sorted(net.subnets())\nsubs[0].pre"), ["prefixlen"]);
  assert.deepEqual(hints(net + "def size(n: tuple[IPv4Network, ...]):\n    n[0].bro"), ["broadcast_address"]);
  assert.deepEqual(hints(net + "net[1].packed[1:].he"), ["hex"]);
  assert.deepEqual(hints(net + "net[1].packed[0].bit_c"), ["bit_count"]);
  assert.deepEqual(hints(net + "for octet in net[0].packed:\n    octet.bit_c"), ["bit_count"]);
  assert.deepEqual(hints(net + "list(net)[1:-1].ap"), ["append"]);
  assert.deepEqual(hints(net + "list(net)[1:-1].is_pr"), []);
  assert.deepEqual(hints(net + "sorted = lambda it: []\nsorted(net)[0].is_pr"), []);
  assert.deepEqual(hints(net + "list(net.hosts())[0].netm"), []);
});

test("IP comprehensions keep the type of the expression and do not leak the loop name", () => {
  const net = "net = ip_network(s)\nip = []\n";
  const ips = net + "ips = [ip for ip in net if ip.is_private]\n";
  assert.deepEqual(hints(ips + "ips[-1].pa"), ["packed"]);
  assert.deepEqual(hints(ips + "ip.ap"), ["append"]);
  assert.deepEqual(hints(net + "bits = [int(ip) for ip in net]\nbits[0].bit_c"), ["bit_count"]);
  assert.deepEqual(hints(net + "bits = [int(ip) for ip in net]\nbits[0].is_pr"), []);
  assert.deepEqual(hints(net + "b = [n.broadcast_address for n in net.subnets()]\nb[0].pa"), ["packed"]);
  assert.deepEqual(hints(net + "hosts = [ip for n in net.subnets() for ip in n.hosts()]\nhosts[-1].pa"), ["packed"]);
  assert.deepEqual(hints(net + "hosts = {ip for ip in net}\nfor addr in hosts:\n    addr.pa"), ["packed"]);
  assert.deepEqual(hints(net + "g = (ip for ip in net)\nnext(g).pa"), ["packed"]);
  assert.deepEqual(hints(net + "next(ip for ip in net if ip.is_private).pa"), ["packed"]);
  assert.deepEqual(hints(net + "ips = [ip for ip in net]\nips = []\nips[0].is_pr"), []);
});

test("CSV, regular expressions and date helpers preserve Python call and value syntax", () => {
  const match = (s, name) => complete(analyze(s), s.length)?.items.find(x => x.name === name);
  assert.equal(match("import csv as table\ntable.rea", "reader").kind, "функция");
  assert.equal(match("from csv import rea", "reader").kind, "импорт");
  assert.equal(match("from csv import reader\nrea", "reader").kind, "функция");
  assert.equal(match("import re\nfor m in re.finditer(rx, s):\n    m.gr", "group").kind, "метод");
  assert.deepEqual(hints("import re\nm = re.search(rx, s)\nm.group().cou"), ["count"]);
  assert.deepEqual(hints("import re\nm = re.search(rx, s)\nm.ap"), []);
  const date = "import datetime as dt\n";
  assert.equal(match(date + "dt.da", "date").kind, "функция");
  assert.equal(match(date + "dt.tim", "timedelta").kind, "функция");
  const f = date + "def stamp(v):\n    return dt.date(2020, 1, 1) + dt.timedelta(days=v)\n";
  assert.equal(match(f + "stamp(1).ye", "year").kind, "свойство");
  assert.deepEqual(hints(f + "stamp(0).year.bit_"), ["bit_count", "bit_length"]);
  assert.deepEqual(hints("def subnet(s): return ip_network(s)\nsubnet(s).netm"), ["netmask"]);
  assert.deepEqual(hints("def pair(s): return ip_network(s), 1\npair(s).netm"), []);
  assert.deepEqual(hints("def amb(s):\n    if s: return []\n    return ip_network(s)\namb(s).netm"), []);
  assert.deepEqual(hints("def subnet(s) -> list: return ip_network(s)\nsubnet(s).ap"), ["append"]);
});

test("published Python attributes remain selectable while typing and when revisiting a line", () => {
  const bank = require("../data/ege_bank.json");
  const ips = new Set(bank["13"]);
  const ids = new Set(Object.values(bank).flat());
  const solutions = require("../data/solution_manifest.json").filter(x => ids.has(x.id));
  assert.equal(solutions.length, ids.size);
  let ipProperties = 0;
  for (const { id, source } of solutions) {
    const parsed = analyze(source);
    parsed.tree.iterate({ enter(cursor) {
      if (cursor.name !== "PropertyName") return;
      const property = source.slice(cursor.from, cursor.to);
      const owner = cursor.node.parent;
      const called = owner.parent.name === "CallExpression" && owner.parent.firstChild.to === cursor.to;
      for (const context of [parsed, analyze(source.slice(0, cursor.from))]) {
        const match = complete(context, cursor.from)?.items.find(item => item.name === property);
        assert.ok(match, id + " ." + property);
        // map(''.join, words) passes a method as a value. Elsewhere in the
        // bank bare attributes such as net.netmask and stamp.year are values.
        if (owner.parent.name !== "ArgList" || ips.has(id)) {
          assert.equal(["функция", "метод"].includes(match.kind), called, id + " ." + property);
        }
      }
      if (ips.has(id)) ipProperties++;
    } });
  }
  assert(ipProperties >= ips.size);
});

test("do not offer completions in strings or comments, or overwrite a full keyword", () => {
  for (const text of ["# pri", "msg = 'pri", "print('x.y", "for", "int", "if"]) assert.deepEqual(hints(text), []);
  assert.deepEqual(hints("open('17", ["17.txt", "4.txt"]), ["17.txt"]);
  assert.deepEqual(hints('open("', ["1.txt"]), ["1.txt"]);
  assert.deepEqual(hints('# open("', ["1.txt"]), []);
});

test("network keyword completion repairs the key without replacing a supplied strict value", () => {
  function choices(line, manual = true) {
    const source = line.replace("|", "");
    return complete(analyze(source), line.indexOf("|"), [], manual)?.items.map(i => i.name) || [];
  }
  for (const line of ["ip_network(s, stric|=False)", "ip_network(s, st|rict = True)",
    "ip_network(s, strct| = False)", "ip_network(s, |strict=False)",
    "import ipaddress as ip\nip.IPv4Network(s, STR|ICT = flag)",
    "from ipaddress import ip_network as make\nmake(\n    s,\n    str|ic = False,\n)"]) {
    assert.deepEqual(choices(line), ["strict"], line);
  }
  assert.deepEqual(choices("ip_network(s, strict=fal|se)"), ["False"]);
  assert.deepEqual(choices("ip_network(s, st|rict=True)", false), ["strict"]);
  assert(!choices("print(s, stric|=False)").includes("strict"));
  assert(!choices("ip_network(s, add|ress=s)").includes("strict"));
  assert(!choices("ip_network(s, foo|==True)").includes("strict"));
});

test("attachment completion replaces only the filename and recovers from typing errors on request", () => {
  const files = ["Товар.csv", "Магазин.csv", "Движение_товаров.csv", "", undefined];
  function lookup(example, manual = true) {
    const source = example.replace("|", "");
    const result = complete(analyze(source), example.indexOf("|"), files, manual);
    return {
      items: result?.items.map(it => it.name) || [],
      apply: () => source.slice(0, result.from) + result.items[0].name + source.slice(result.to),
    };
  }
  for (const [before, after] of [
    ["open('Ма|газн.csv', 'r')", "open('Магазин.csv', 'r')"],
    ['open (r"C:\\ЕГЭ\\Ма|газин.csv", encoding="utf-8")', 'open (r"C:\\ЕГЭ\\Магазин.csv", encoding="utf-8")'],
    ["open(\n    '/tmp/ма|.csv',\n)", "open(\n    '/tmp/Магазин.csv',\n)"],
    ['open(file="Магазн.csv|")', 'open(file="Магазин.csv")'],
  ]) {
    const r = lookup(before);
    assert.equal(r.items[0], "Магазин.csv", before);
    assert.equal(r.apply(), after, before);
  }
  assert.deepEqual(lookup("open('ошибка|')").items, files.slice(0, 3));
  assert.deepEqual(lookup("open('ошибка|')", false).items, []);
  assert.deepEqual(lookup("open('ма|')", false).items, ["Магазин.csv"]);
  for (const line of ['note = "open(\'Ма|"', "# open('Ма|", "open('a', 'Ма|')",
    "open('a', encoding='Ма|')", "db.open('Ма|')", "open('c:/пап|ка/Товар.csv')"]) {
    assert.deepEqual(lookup(line).items, [], line);
  }
});

test("the file picker only targets an unambiguous open literal on the reported line", () => {
  const { missingFileAt } = require("../web/python-tools.js");
  const files = ["Товар.csv", "Магазин.csv"];
  function target(source, line = 0) {
    const rows = source.split("\n");
    const start = rows.slice(0, line).reduce((n, row) => n + row.length + 1, 0);
    return missingFileAt(analyze(source), start, start + rows[line].length, files);
  }
  const src = "a = 1\nf = open(\n    '/tmp/Магазн.csv', 'r'\n)";
  assert.deepEqual(target(src, 1), { from: src.indexOf("Магазн"), to: src.indexOf(".csv") + 4 });
  assert.deepEqual(target("open('')"), { from: 6, to: 6 });
  assert.equal(target(src), null);
  for (const code of [
    "open(name)", "open(name, 'r')", "open('Товар.csv')", "open('archive/' + name)",
    "open('товар'), open('магазин')", "open(path); open('typo.csv')", "# open('typo.csv')",
  ]) assert.equal(target(code), null, code);
});

test("signature help follows nested calls and Python definitions", () => {
  const src = "def score(seq, mult=2):\n    return sum(seq) * mult\nscore([1, 2], )";
  assert.deepEqual(callAt(analyze(src), src.length - 1), { name: "score", params: "seq, mult=2", index: 1 });
  const nested = "print(max(1, 2), 3)";
  assert.equal(callAt(analyze(nested), nested.length - 1).index, 1);
  assert.equal(callAt(analyze(nested), nested.length), null);
});

test("proposed syntax fixes have precise positions and never change source on their own", () => {
  for (const source of ["if n > 0\n    print(n)", "if n = 2:\n    print(n)"]) {
    const result = analyze(source);
    assert.equal(result.source, source);
    const { at, fix } = result.errors[0];
    const updated = source.slice(0, at) + fix.insert + source.slice(at + fix.length);
    assert.equal(analyze(updated).errors.length, 0);
  }
  assert.ok(analyze("print(1").errors.length);
  assert.ok(analyze("if True:\nprint(0)").errors.length);
  assert.equal(analyze("print('[') # )").errors.length, 0);
});

test("editor state belongs to a single document, including large and empty drafts", () => {
  assert.equal(analyze("отметка = 1").names.get("отметка").at, 0);
  assert.equal(analyze("").names.size, 0);
  assert.equal(analyze("x=1\n".repeat(22000)).names.size, 0);
});

const draftImport = require("node:vm").runInNewContext(
  require("node:fs").readFileSync(require.resolve("../web/drafts.js"), "utf8") + "\nDraftImport"
);
test("legacy drafts accept only the current workspace and never import grades, tokens or assessment state", () => {
  const me = { student: "Оля", student_id: "one" };
  const draft = { owner: "one", drafts: [["practice:draft:a", "  print(1)\n"]] };
  assert.equal(draftImport.parse(draft, me, false)[0].code, "  print(1)\n");
  assert.equal(draftImport.parse({ ...draft, owner: "two" }, me, false), undefined);
  for (const suffix of ["student:two:playground", "practice:result:a", "control-progress:test",
    "practice:draft:a:b", "practice:draft:../x", "recovered:1:playground", "exam:1:pending-check:x"]) {
    assert.equal(draftImport.parse({ owner: "one", drafts: [[suffix, "print(2)"]] }, me, false), undefined);
  }
  const file = { format: "informatics-checker-progress", student: "Оля", drafts: { a: "print(2)" }, solved: ["a"] };
  assert.equal(draftImport.parse(file, me, true).length, 1);
  assert.equal(draftImport.parse({ ...file, student_id: "two" }, me, true), undefined);
  assert.equal(draftImport.parse({ ...file, drafts: { a: 12 } }, me, true), undefined);
  assert.equal(draftImport.parse({ ...file, drafts: { "a:topic": "text" } }, me, true), undefined);
});

test("a full store, empty editor, renamed task and retry never clobber prior work", () => {
  const key = "student:one:practice:draft:new";
  const values = new Map([[key, ""]]);
  let full = true;
  const disk = {
    getItem: name => values.get(name) ?? null,
    setItem(name, text) {
      if (full && name.endsWith("playground")) throw Error("full");
      assert(!values.has(name));
      values.set(name, text);
    },
  };
  const rows = [
    { suffix: "practice:draft:old", code: "  print(1)" },
    { suffix: "playground", code: "print(2)" },
    { suffix: "exam:34:draft:question", code: "print(3)" },
  ];
  const save = () => ({ ...draftImport.save(disk, "one", rows, new Map([["old", "new"]])) });
  assert.deepEqual(save(), { added: 0, copies: 2, same: 0, failed: 1 });
  assert.equal(values.get(key), "");
  assert.equal(values.get("student:one:recovered:1:practice:draft:new"), "  print(1)");
  assert(!values.has("student:one:exam:34:draft:question"));
  full = false;
  assert.deepEqual(save(), { added: 1, copies: 0, same: 2, failed: 0 });
  assert.deepEqual(save(), { added: 0, copies: 0, same: 3, failed: 0 });
});

function accountSync(storageFails = false) {
  const values = new Map(), pending = [], timers = new Map(), listeners = {};
  const status = { classList: { toggle() {} } };
  const dom = {
    localStorage: {
      getItem: key => values.get(key) ?? null,
      setItem(key, value) {
        if (storageFails) throw Error("blocked");
        values.set(key, value);
      },
      removeItem: key => values.delete(key),
    },
    getElementById: name => name === "draft-sync" ? status : null,
    addEventListener(name, fn) { listeners[name] = fn; },
    dispatchEvent() {}, setInterval() {},
  };
  let timer = 0;
  const ctx = {
    window: dom, document: dom, Blob, Event,
    setTimeout(fn) { timers.set(++timer, fn); return timer; },
    clearTimeout(id) { timers.delete(id); },
    fetch(url, opts) {
      return new Promise(resolve => pending.push({
        url, sent: opts.body ? JSON.parse(opts.body) : null,
        reply(data) { resolve({ ok: true, status: 200, json: async () => ({ student_id: "one", ...data }) }); },
      }));
    },
  };
  require("node:vm").runInNewContext(require("node:fs").readFileSync(require.resolve("../web/account-drafts.js"), "utf8"), ctx);
  const api = dom.accountDrafts;
  api.start({ ok: true, student_id: "one", csrf: "token" });
  const key = "student:one:playground";
  return { api, values, pending, listeners, status, key };
}

test("a delayed account acknowledgement cannot mark subsequent keystrokes as saved", async () => {
  const { api, key, values, pending } = accountSync();
  const write = code => {
    values.set(key, code);
    api.change(key, code);
  };
  write("first");
  const one = api.flush();
  write("newer");
  assert.equal(pending.length, 1);
  pending.shift().reply({ draft: { key: "playground", revision: "a".repeat(24), code: "first" } });
  await one;
  assert.equal(api.confirmed(key), false);
  assert.equal(values.get(key), "newer");
  const two = api.flush();
  assert.equal(pending[0].sent.revision, "a".repeat(24));
  pending.shift().reply({ draft: { key: "playground", revision: "b".repeat(24), code: "newer" } });
  await two;
  assert(api.confirmed(key));
  const read = api.pull(key);
  write("offline");
  pending.shift().reply({ drafts: [{ key: "playground", revision: "c".repeat(24), code: "stale" }] });
  await read;
  assert.equal(values.get(key), "offline");
  assert(!api.confirmed(key));
});

test("blocked browser storage still supports consecutive cloud edits and ignores post-logout reads", async () => {
  const { api, key, pending, listeners } = accountSync(true);
  for (const [prev, token] of [["", "d"], ["d", "e"]]) {
    api.change(key, token, false);
    const sent = api.flush();
    assert.equal(pending[0].sent.revision, prev.repeat(24));
    pending.shift().reply({ draft: { key: "playground", revision: token.repeat(24), code: token } });
    await sent;
    assert.equal(api.saved(key), token);
    assert(api.confirmed(key));
  }
  const read = api.pull(key);
  listeners.accountreset();
  pending.shift().reply({ drafts: [{ key: "playground", revision: "f".repeat(24), code: "someone" }] });
  await read;
  assert.equal(api.saved(key), null);
  api.change(key, "after logout");
  await api.flush();
  assert.equal(pending.length, 0);
});
