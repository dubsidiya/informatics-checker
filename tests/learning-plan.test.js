const test = require("node:test");
const assert = require("node:assert/strict");
const { build, teacherRows, report } = require("../web/learning-plan.js");
const item = (id, topic, level, extra = {}) => ({ id, title: id, topic, level, ...extra });
const catalog = [
  item("basic", "Циклы", "старт"),
  item("medium", "Циклы", "средне"),
  item("hard", "Циклы", "сложно"),
  item("strings", "Строки", "старт"),
  item("archive", "Циклы", "старт", { archived: true }),
];
test("no evidence is labelled diagnosis, never mastery", () => {
  const plan = build(catalog);
  assert.deepEqual(plan.topics, []);
  assert.match(plan.reason, /Пока нет попыток/);
  assert.equal(plan.steps[0].id, "basic");
});
test("repeated failure produces easier same-topic warmup followed by retry", () => {
  const plan = build(catalog, { medium: { attempts: 4, fails: 4 }, strings: { attempts: 1, solved: true } });
  assert.equal(plan.focus, "Циклы");
  assert.deepEqual(plan.steps.map(({ id, kind }) => [id, kind]), [["basic", "warmup"], ["medium", "retry"], ["hard", "practice"]]);
});
test("solved problems, archive and other topic are not suggested for retry", () => {
  const plan = build(catalog, { medium: { attempts: 4, solved: true }, archive: { attempts: 8 } });
  assert.equal(plan.topics.length, 1);
  assert.ok(!plan.steps.some((step) => ["medium", "archive"].includes(step.id)));
});
test("explicit topic preference only applies without an observed unresolved topic", () => {
  assert.equal(build(catalog, {}, { preferredTopic: "Строки" }).focus, "Строки");
  assert.equal(build(catalog, { hard: { attempts: 2 } }, { preferredTopic: "Строки" }).focus, "Циклы");
});
test("teacher and student evidence formats yield identical route", () => {
  const student = build(catalog, { medium: { attempts: 3, solved: false }, basic: { attempts: 1, solved: true } });
  const teacher = build(catalog, { medium: { attempts: 3, best_status: "wrong" }, basic: { attempts: 1, best_status: "ok" } });
  assert.deepEqual(teacher, student);
});
test("aliases are stable within the session despite reordering", () => {
  const a = { id: "private-a-id", name: "private-A", problems: {} };
  const b = { id: "private-b-id", name: "private-B", problems: {} };
  const aliases = new Map();
  const first = teacherRows(catalog, [a, b], aliases);
  const reordered = teacherRows(catalog, [b, a], aliases);
  assert.equal(first[0].alias, reordered[1].alias);
  assert.equal(first[1].alias, reordered[0].alias);
});
test("report excludes names, IDs, code, drafts and private tests", () => {
  const rows = teacherRows(catalog, [{ id: "person-secret-id", name: "person-secret-name",
    problems: { medium: { attempts: 3, best_status: "wrong", code: "secret-code", tests: ["secret-test"] } } }]);
  const data = report(rows), raw = JSON.stringify(data);
  for (const secret of ["person-secret-id", "person-secret-name", "secret-code", "secret-test"]) assert.ok(!raw.includes(secret));
  assert.equal(data.students[0].alias, "Ученик 1");
  assert.equal(data.students[0].next_tasks[1].id, "medium");
});
test("empty or completed curriculum gives no steps", () => {
  assert.equal(build([]).steps.length, 0);
  const solved = Object.fromEntries(catalog.map(p => [p.id, { attempts: 1, solved: true }]));
  assert.equal(build(catalog, solved).steps.length, 0);
});
