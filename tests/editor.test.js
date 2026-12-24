const test = require("node:test");
const assert = require("node:assert/strict");
const { analyze, complete, callAt } = require("../web/python-tools.js");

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

test("do not offer completions in strings or comments, or overwrite a full keyword", () => {
  for (const text of ["# pri", "msg = 'pri", "print('x.y", "for", "int", "if"]) assert.deepEqual(hints(text), []);
  assert.deepEqual(hints("open('17", ["17.txt", "4.txt"]), ["17.txt"]);
  assert.deepEqual(hints('open("', ["1.txt"]), ["1.txt"]);
  assert.deepEqual(hints('# open("', ["1.txt"]), []);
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
