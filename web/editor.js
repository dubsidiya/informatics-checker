/* Shared CodeMirror integration for practice, control and the playground. */
const PythonEditor = (() => {
"use strict";
const IS_MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
const SNIPPETS = [
  { label: "for", snippet: "for i in range(|):\n    " },
  { label: "for-enum", snippet: "for i, x in enumerate(|):\n    " },
  { label: "while", snippet: "while |:\n    " },
  { label: "if", snippet: "if |:\n    " },
  { label: "elif", snippet: "elif |:\n    " },
  { label: "else", snippet: "else:\n    |" },
  { label: "def", snippet: "def |():\n    " },
  { label: "try", snippet: "try:\n    |\nexcept Exception:\n    " },
  { label: "with", snippet: "with open(|) as f:\n    " },
  { label: "print", snippet: "print(|)" },
  { label: "input", snippet: "input()" },
  { label: "int-input", snippet: "int(input())" },
  { label: "map-input", snippet: "list(map(int, input().split()))" },
  { label: "open", snippet: "open(|)" },
  { label: "lru", snippet: "@lru_cache(None)\ndef f(|):\n    " },
];
function pickCompletion(cm) {
  const active = cm.state.completionActive;
  if (active && active.widget && typeof active.widget.pick === "function") {
    active.widget.pick();
    return true;
  }
  return false;
}

function lineIndent(line) {
  return (line.match(/^[ \t]*/) || [""])[0];
}

function growIndent(pad) {
  const unit = pad.includes("\t") && !pad.includes(" ") ? "\t" : "    ";
  return pad + unit;
}

function shrinkIndent(pad) {
  if (pad.endsWith("\t")) return pad.slice(0, -1);
  if (pad.endsWith("    ")) return pad.slice(0, -4);
  return pad.replace(/[ \t]+$/, "");
}

function scanPythonPrefix(left) {
  let quote = "";
  let code = "";
  const stack = [];
  const pairs = { ")": "(", "]": "[", "}": "{" };
  for (let i = 0; i < left.length; i += 1) {
    const ch = left[i];
    if (quote) {
      if (ch === "\\" && quote.length === 1) {
        i += 1;
        continue;
      }
      if (left.startsWith(quote, i)) {
        i += quote.length - 1;
        quote = "";
      }
      continue;
    }
    if (ch === "#") break;
    if (ch === "'" || ch === '"') {
      quote = left.startsWith(ch.repeat(3), i) ? ch.repeat(3) : ch;
      i += quote.length - 1;
      continue;
    }
    code += ch;
    if ("([{".includes(ch)) stack.push(ch);
    else if (pairs[ch] && stack[stack.length - 1] === pairs[ch]) stack.pop();
  }
  return { code: code.trimEnd(), open: stack.length > 0 };
}

function indentForEnter(line, ch) {
  const pad = lineIndent(line);
  if (ch < pad.length) return null;
  const scanned = scanPythonPrefix(line.slice(0, ch));
  if (scanned.open || /:\s*$/.test(scanned.code)) return growIndent(pad);
  const atEnd = ch >= line.trimEnd().length;
  if (atEnd && /^(return|break|continue|pass|raise)\b/.test(scanned.code.trim())) return shrinkIndent(pad);
  return pad;
}

function indentFromPrevious(cm, lineNo) {
  let prev = lineNo - 1;
  while (prev >= 0 && /^[ \t]*$/.test(cm.getLine(prev))) prev -= 1;
  if (prev < 0) return "";
  const text = cm.getLine(prev);
  const pad = indentForEnter(text, text.length);
  return pad == null ? lineIndent(text) : pad;
}

function insertSnippet(cm, data, completion) {
  const from = completion.from || data.from;
  const to = completion.to || data.to;
  const pad = lineIndent(cm.getLine(from.line));
  const raw = (completion.snippet || "").split("\n").map((part, index) => (index === 0 ? part : pad + part)).join("\n");
  const mark = raw.indexOf("|");
  const text = raw.replace("|", "");
  cm.replaceRange(text, from, to);
  const pos = cm.posFromIndex(cm.indexFromPos(from) + (mark < 0 ? text.length : mark));
  cm.setCursor(pos);
}

function smartTab(cm) {
  if (pickCompletion(cm)) return;
  if (cm.somethingSelected()) {
    cm.indentSelection("add");
    return;
  }
  const cursor = cm.getCursor();
  const left = cm.getLine(cursor.line).slice(0, cursor.ch).trim();
  if (left && cm.listSelections().length === 1) {
    const hit = SNIPPETS.find((item) => item.label === left);
    if (hit) {
      insertSnippet(cm, { from: { line: cursor.line, ch: cursor.ch - left.length }, to: cursor }, hit);
      return;
    }
  }
  cm.replaceSelection(" ".repeat(4 - (cursor.ch % 4) || 4), "end");
}

function smartBackspace(cm) {
  if (cm.somethingSelected() || cm.listSelections().length > 1) return CodeMirror.Pass;
  const cursor = cm.getCursor();
  if (cursor.ch === 0) return CodeMirror.Pass;
  const before = cm.getLine(cursor.line).slice(0, cursor.ch);
  if (!/^ +$/.test(before) || before.length < 4) return CodeMirror.Pass;
  const n = before.length % 4 === 0 ? 4 : before.length % 4;
  cm.replaceRange("", { line: cursor.line, ch: cursor.ch - n }, cursor);
}

function pythonEnter(cm) {
  if (pickCompletion(cm)) return;
  const primary = cm.getCursor();
  const ranges = cm.listSelections().map((range) => ({
    anchor: range.anchor,
    head: range.head,
    from: range.from(),
    to: range.to(),
  }));
  ranges.sort((a, b) => CodeMirror.cmpPos(b.from, a.from));
  const marks = [];
  cm.operation(() => {
    for (const range of ranges) {
      const from = range.from;
      const to = range.to;
      const line = cm.getLine(from.line);
      const sameLine = from.line === to.line;
      const empty = sameLine && from.ch === to.ch;
      const left = line.slice(0, from.ch);
      const right = sameLine ? line.slice(to.ch) : "";
      const closers = { "(": ")", "[": "]", "{": "}" };
      const open = left.slice(-1);
      let cursor = null;
      if (empty && closers[open] && right.startsWith(closers[open])) {
        const pad = lineIndent(line);
        const inner = growIndent(pad);
        cm.replaceRange(`\n${inner}\n${pad}`, from, to, "+input");
        cursor = CodeMirror.Pos(from.line + 1, inner.length);
      } else {
        let pad = indentForEnter(line, from.ch);
        if (pad == null) {
          cm.replaceRange("\n", from, to, "+input");
          cursor = CodeMirror.Pos(from.line, from.ch);
        } else {
          const restBlank = sameLine && /^[ \t]*$/.test(line.slice(to.ch));
          if (!pad && restBlank && /^[ \t]*$/.test(left)) pad = indentFromPrevious(cm, from.line);
          cm.replaceRange(`\n${pad}`, from, to, "+input");
          cursor = CodeMirror.Pos(from.line + 1, pad.length);
        }
      }
      marks.push({
        mark: cm.setBookmark(cursor),
        primary: CodeMirror.cmpPos(range.head, primary) === 0,
      });
    }
    const placed = marks.map((item) => ({ pos: item.mark.find(), primary: item.primary }));
    marks.forEach((item) => item.mark.clear());
    const ordered = placed.filter((item) => item.pos).sort((a, b) => CodeMirror.cmpPos(a.pos, b.pos));
    if (!ordered.length) return;
    const prim = Math.max(0, ordered.findIndex((item) => item.primary));
    cm.setSelections(ordered.map((item) => ({ anchor: item.pos, head: item.pos })), prim);
  });
}

function duplicateLine(cm) {
  cm.operation(() => {
    if (cm.somethingSelected()) {
      const selected = cm.getSelection();
      cm.replaceSelection(selected + selected, "around");
      return;
    }
    const cursor = cm.getCursor();
    const line = cm.getLine(cursor.line);
    cm.replaceRange(`\n${line}`, { line: cursor.line, ch: line.length });
    cm.setCursor({ line: cursor.line + 1, ch: cursor.ch });
  });
}

function moveLines(cm, dir) {
  const selections = cm.listSelections();
  const from = Math.min(...selections.map((item) => Math.min(item.anchor.line, item.head.line)));
  const to = Math.max(...selections.map((item) => Math.max(item.anchor.line, item.head.line)));
  if (from + dir < 0 || to + dir >= cm.lineCount()) return;
  const block = [];
  for (let line = from; line <= to; line += 1) block.push(cm.getLine(line));
  cm.operation(() => {
    if (dir > 0) {
      const next = cm.getLine(to + 1);
      cm.replaceRange(`${next}\n${block.join("\n")}`, { line: from, ch: 0 }, { line: to + 1, ch: next.length });
    } else {
      const prev = cm.getLine(from - 1);
      cm.replaceRange(`${block.join("\n")}\n${prev}`, { line: from - 1, ch: 0 }, { line: to, ch: cm.getLine(to).length });
    }
    const head = selections[0].head;
    const anchor = selections[0].anchor;
    cm.setSelection(
      { line: anchor.line + dir, ch: anchor.ch },
      { line: head.line + dir, ch: head.ch },
    );
  });
}

function insertLineAfter(cm) {
  const cursor = cm.getCursor();
  const line = cm.getLine(cursor.line);
  const indent = indentForEnter(line, line.length) || "";
  cm.replaceRange(`\n${indent}`, { line: cursor.line, ch: line.length });
  cm.setCursor({ line: cursor.line + 1, ch: indent.length });
}

function selectNextOccurrence(cm) {
  const selected = cm.getSelection();
  if (!selected) {
    const word = cm.findWordAt(cm.getCursor());
    cm.setSelection(word.anchor, word.head);
    return;
  }
  let cursor = cm.getSearchCursor(selected, cm.getCursor("to"));
  if (!cursor.findNext()) {
    cursor = cm.getSearchCursor(selected, { line: 0, ch: 0 });
    if (!cursor.findNext()) return;
  }
  cm.addSelection(cursor.from(), cursor.to());
}


function element(tag, cls, label) {
  const node = document.createElement(tag);
  node.className = cls;
  if (label) node.textContent = label;
  return node;
}

function iconButton(name, label) {
  return `<button type="button" class="ide-icon" data-action="${name}" aria-label="${label}" title="${label}"><svg class="ui-icon" aria-hidden="true"><use href="/static/icons.svg#${name}"/></svg></button>`;
}

function buildPanel(textarea) {
  const outer = textarea.closest(".editor-wrap");
  const shell = element("div", "ide");
  const mod = IS_MAC ? "⌘" : "Ctrl";
  const actions = outer.querySelector(".editor-actions");
  const keys = [
    [mod + " + Enter / Shift + F10", actions ? "Проверить" : "Запустить"],
    ...(outer.querySelector("#trial-run") ? [[mod + " + Shift + Enter", "Пробный запуск в тренировке"]] : []),
    ["Ctrl / Alt + Space", "Подсказки"], ["Tab", "Принять подсказку или раскрыть шаблон"],
    ["Shift + Tab", "Уменьшить отступ"], ["Shift + Enter", "Добавить строку ниже"],
    [mod + " + /", "Комментарий"], [mod + " + D", "Дублировать"],
    [IS_MAC ? "⌘ + Shift + K" : "Ctrl + Y", "Удалить строку"],
    ["Alt + ↑ / ↓", "Переместить строки"], ["Alt + J", "Выделить следующее совпадение"],
    ["Alt + клик", "Ещё один курсор"], [mod + " + B", "Перейти к определению"],
    [mod + " + F", "Найти"], [IS_MAC ? "⌘ + Alt + F" : "Ctrl + H", "Заменить"],
    [mod + " + L", "Перейти к строке"], ["F2", "Следующая ошибка"],
    ["Alt + Enter", "Применить предложенную правку"], ["F11 / Esc", "На весь экран / вернуться"],
    ["Shift + F9", "Запустить отладку"], ["Ctrl + F8", "Точка останова"],
    ["F8 / F7", "Шаг / Войти в функцию"], ["Shift + F8", "Выйти из функции"],
    ["Alt + F8", "Наблюдать выделенное выражение на паузе"],
    ["F9 / Alt + F9", "Продолжить / До курсора"], ["Ctrl + F2", "Остановить программу"],
    ["Esc, затем Tab", "Выйти из поля кода"],
  ];
  shell.innerHTML = `
    <div class="ide-bar">
      <div class="ide-file"><svg class="ui-icon" aria-hidden="true"><use href="/static/icons.svg#term"/></svg>main.py</div>
      <div class="ide-tools">
        ${iconButton("find", "Найти в коде")}
        ${iconButton("filter", "Настройки редактора")}
        ${iconButton("expand", "На весь экран")}
      </div>
    </div>
    <div class="ide-options" hidden>
      <div class="ide-font">Размер шрифта
        <button type="button" aria-label="Уменьшить шрифт">−</button><span></span><button type="button" aria-label="Увеличить шрифт">+</button>
      </div>
      <label><input type="checkbox" data-preference="wrap">Перенос строк</label>
      <label><input type="checkbox" data-preference="guides">Линии отступов</label>
      <label><input type="checkbox" data-preference="automatic">Автодополнение</label>
      <label><input type="checkbox" data-preference="light">Светлый редактор</label>
    </div>
    <div class="ide-search" role="search" aria-label="Поиск по коду" hidden>
      <div class="ide-find">
        ${iconButton("down", "Показать замену")}
        <input type="text" placeholder="Найти" aria-label="Найти в коде" autocomplete="off" spellcheck="false">
        <span class="ide-count" aria-live="polite"></span>
        <button type="button" class="ide-icon" aria-label="Учитывать регистр" title="Учитывать регистр" aria-pressed="false">Aa</button>
        ${iconButton("down", "Предыдущее совпадение")}
        ${iconButton("down", "Следующее совпадение")}
        ${iconButton("close", "Закрыть поиск")}
      </div>
      <div class="ide-replace" hidden>
        <input type="text" placeholder="Заменить на" aria-label="Заменить на" autocomplete="off" spellcheck="false">
        <button type="button">Заменить</button><button type="button">Все</button>
      </div>
    </div>
    <div class="ide-jump" hidden>
      <label>Строка <input type="number" min="1" inputmode="numeric"></label>
      <button type="button">Перейти</button>${iconButton("close", "Закрыть переход")}
    </div>
    <div class="ide-content"></div>
    <div class="ide-issue" hidden>
      <button type="button" class="ide-message"></button>
      <button type="button" class="ide-fix" hidden></button>
    </div>
    <div class="ide-bottom">
      <button type="button" class="ide-position" title="Перейти к строке"></button>
      <span class="ide-meta">4 пробела</span><span class="ide-language">Python 3</span>
      ${iconButton("keyboard", "Горячие клавиши")}
    </div>
    <div class="ide-shortcuts" hidden>
      <div>Горячие клавиши ${iconButton("close", "Закрыть список")}</div>
      <dl>${keys.map(([combo, desc]) => `<dt><kbd>${combo}</kbd></dt><dd>${desc}</dd>`).join("")}</dl>
    </div>`;
  if (actions) shell.querySelector(".ide-tools").prepend(actions);
  textarea.before(shell);
  shell.querySelector(".ide-content").append(textarea);
  return shell;
}

function bindFind(cm, shell) {
  const bar = shell.querySelector(".ide-search");
  const replace = bar.querySelector(".ide-replace");
  const [query, value] = bar.querySelectorAll("input");
  const [toggle, sensitive, prev, next, exit, one, all] = bar.querySelectorAll("button");
  const count = bar.querySelector(".ide-count");
  const jumpBar = shell.querySelector(".ide-jump");
  const line = jumpBar.querySelector("input");
  let hits = [], marks = [], index = -1;
  function clear() {
    marks.forEach(mark => mark.clear());
    hits = [];
    marks = [];
    index = -1;
  }
  function select(i, move = true) {
    index = hits.length ? (i + hits.length) % hits.length : -1;
    count.textContent = !query.value ? "" : index < 0 ? "0" : `${index + 1}/${hits.length}`;
    prev.disabled = next.disabled = !hits.length;
    one.disabled = all.disabled = !hits.length || !!cm.getOption("readOnly");
    if (move && hits[index]) {
      const { from, to } = hits[index];
      cm.setSelection(from, to, { scroll: false });
      cm.scrollIntoView({ from, to }, 40);
    }
  }
  function search(move = true, start = cm.getCursor("from")) {
    cm.operation(() => {
      clear();
      if (query.value) {
        const cursor = cm.getSearchCursor(query.value, { line: 0, ch: 0 }, sensitive.getAttribute("aria-pressed") !== "true");
        while (cursor.findNext()) {
          const from = cursor.from(), to = cursor.to();
          hits.push({ from, to });
          if (hits.length <= 500) marks.push(cm.markText(from, to, { className: "ide-match" }));
        }
      }
      const i = hits.findIndex(hit => CodeMirror.cmpPos(hit.from, start) >= 0);
      select(i < 0 ? 0 : i, move);
    });
  }
  function close(focus = true) {
    bar.hidden = jumpBar.hidden = true;
    cm.operation(clear);
    if (focus) cm.focus();
  }
  function setReplace(show) {
    replace.hidden = !show || !!cm.getOption("readOnly");
    toggle.setAttribute("aria-expanded", String(!replace.hidden));
  }
  function open(showReplace = false) {
    cm.closeHint();
    jumpBar.hidden = true;
    bar.hidden = false;
    const selection = cm.getSelection();
    if (selection && !selection.includes("\n")) query.value = selection;
    setReplace(showReplace);
    query.focus();
    query.select();
    search();
  }
  function substitute(every) {
    if (cm.getOption("readOnly") || index < 0) return;
    const hit = hits[index];
    const start = cm.indexFromPos(hit.from) + value.value.length;
    cm.operation(() => {
      if (!every) {
        cm.replaceRange(value.value, hit.from, hit.to, "replace");
        return;
      }
      const source = cm.getValue();
      const parts = [];
      let end = 0;
      for (const item of hits) {
        parts.push(source.slice(end, cm.indexFromPos(item.from)), value.value);
        end = cm.indexFromPos(item.to);
      }
      parts.push(source.slice(end));
      cm.replaceRange(parts.join(""), { line: 0, ch: 0 }, cm.posFromIndex(source.length), "replace");
    });
    search(true, cm.posFromIndex(every ? 0 : start));
  }
  function jump() {
    close(false);
    jumpBar.hidden = false;
    line.max = cm.lineCount();
    line.value = cm.getCursor().line + 1;
    line.focus();
    line.select();
  }
  function go() {
    if (!line.value || !line.reportValidity()) return;
    cm.setCursor(Number(line.value) - 1, 0);
    close();
  }
  shell.querySelector(".ide-position").onclick = jump;
  shell.querySelector('[data-action="find"]').onclick = () => bar.hidden ? open() : close();
  jumpBar.querySelector("button").onclick = go;
  jumpBar.querySelector('[data-action="close"]').onclick = () => close();
  line.onkeydown = event => {
    if (event.key === "Enter") { event.preventDefault(); go(); }
  };
  toggle.onclick = () => { setReplace(replace.hidden); (replace.hidden ? query : value).focus(); };
  query.oninput = () => search();
  sensitive.onclick = () => {
    sensitive.setAttribute("aria-pressed", String(sensitive.getAttribute("aria-pressed") !== "true"));
    search();
  };
  prev.onclick = () => select(index - 1);
  next.onclick = () => select(index + 1);
  exit.onclick = () => close();
  one.onclick = () => substitute(false);
  all.onclick = () => substitute(true);
  bar.onkeydown = event => {
    if (event.key !== "Enter" || event.target.tagName !== "INPUT") return;
    event.preventDefault();
    if (event.target === query) select(index + (event.shiftKey ? -1 : 1));
    else substitute(false);
  };
  cm.on("changes", (_, changes) => {
    if (changes.some(change => change.origin === "setValue")) {
      close(false);
      query.value = value.value = "";
    } else if (!bar.hidden) search(false);
  });
  return { open, jump, close, isOpen: () => !bar.hidden || !jumpBar.hidden };
}


function hintFor(cm, analysis, files, manual) {
  const pos = cm.getCursor();
  const offset = cm.indexFromPos(pos);
  const match = PythonTools.complete(analysis, offset, files(), manual);
  if (!match) return null;
  const from = cm.posFromIndex(match.from);
  const items = match.items.slice();
  const left = cm.getLine(pos.line).slice(0, from.ch);
  if (manual && !left.trim()) {
    for (const snippet of SNIPPETS) {
      if (snippet.label.startsWith(match.prefix)) {
        items.push({ ...snippet, name: snippet.label, kind: "шаблон" });
      }
    }
  }
  if (!items.length) return null;
  const list = items.map(item => ({
    text: item.name, displayText: item.name,
    render(row) {
      const label = element("span", "ide-hint-name", item.name);
      const detail = item.signature != null ? `(${item.signature})`
        : item.snippet ? "  " + item.snippet.split("\n")[0].replace("|", "…") : "";
      label.append(element("span", "ide-hint-params", detail));
      row.append(label, element("span", "ide-hint-type", item.type || item.kind));
    },
    hint(instance, data) {
      if (instance.getOption("readOnly")) return;
      if (item.snippet) return insertSnippet(instance, data, item);
      const rest = instance.getLine(pos.line).slice(pos.ch);
      // Ctrl+Space can open mid-identifier. Keep arguments and punctuation
      // after that identifier, instead of duplicating its remaining letters.
      const replaceWord = item.kind !== "файл" && (match.prefix || left.endsWith(".") || item.kind === "аргумент");
      const suffix = !replaceWord ? "" : rest.match(/^[\p{L}\p{N}_]+/u)?.[0] || "";
      const end = item.kind === "файл" ? instance.posFromIndex(match.to)
        : suffix ? { line: pos.line, ch: pos.ch + suffix.length } : pos;
      const after = rest.slice(suffix.length);
      const callable = ["функция", "метод", "класс"].includes(item.kind);
      const addParens = callable && !/^\s*\(/.test(after) && !/\b(?:map|filter)\(\s*$|\bkey\s*=\s*$/.test(left);
      const name = item.kind === "файл" ? item.name.replace(/[\\'"]/g, "\\$&") : item.name;
      instance.replaceRange(name + (addParens ? "()" : ""), from, end, "complete");
      instance.setCursor(from.line, from.ch + name.length + (addParens ? 1 : 0));
    },
  }));
  return { list, from, to: pos };
}

function bindAnalysis(cm, shell, files, settings) {
  const panel = shell.querySelector(".ide-issue");
  const message = shell.querySelector(".ide-message");
  const fix = shell.querySelector(".ide-fix");
  const position = shell.querySelector(".ide-position");
  const tip = element("div", "ide-tip");
  tip.hidden = true;
  shell.append(tip);
  let analysis, lintTimer, signatureTimer;
  let pendingMember = null;
  let errors = [], marks = [], selected = 0;
  let serverResult = null;
  function inspect() {
    const source = cm.getValue();
    if (!analysis || analysis.source !== source) analysis = PythonTools.analyze(source);
    return analysis;
  }
  function showError(i) {
    selected = i;
    const error = errors[i];
    panel.hidden = !error;
    if (!error) return;
    const number = cm.posFromIndex(error.at).line + 1;
    const reason = error.message.replace(/^На строке \d+:\s*/i, "");
    message.textContent = `Строка ${number} · ${reason}`;
    message.title = message.textContent + (errors.length > 1 ? ` (${i + 1} из ${errors.length})` : "");
    fix.hidden = !error.fix || !!cm.getOption("readOnly");
    if (error.fix) {
      fix.textContent = error.fix.explain ? "Разобрать" : error.fix.file ? "Выбрать файл" : `Вставить «${error.fix.insert}»`;
      if (error.fix.explain) fix.setAttribute("aria-haspopup", "dialog");
      else fix.removeAttribute("aria-haspopup");
    }
  }
  function visit(i) {
    if (!errors.length) return;
    showError(i);
    cm.setCursor(cm.posFromIndex(errors[i].at));
    cm.focus();
  }
  function nextError() {
    const at = cm.indexFromPos(cm.getCursor());
    const next = errors.findIndex(error => error.at > at);
    visit(next === -1 ? 0 : next);
  }
  function correct() {
    const error = errors[selected];
    if (!error?.fix || cm.getOption("readOnly")) return;
    const { at, fix } = error;
    if (fix.explain) return fix.explain();
    if (fix.file) {
      cm.focus();
      cm.setCursor(cm.posFromIndex(fix.file.to));
      suggest(true);
      return;
    }
    cm.replaceRange(fix.insert, cm.posFromIndex(at), cm.posFromIndex(at + fix.length), "fix");
    cm.setCursor(cm.posFromIndex(at + fix.insert.length));
    cm.focus();
  }
  message.onclick = () => visit(selected);
  fix.onclick = correct;
  function clearErrors() {
    cm.clearGutter("ide-problems");
    marks.forEach(mark => mark.clear());
    errors = [];
    marks = [];
    message.textContent = message.title = "";
    panel.hidden = true;
  }
  function lint() {
    cm.operation(() => {
      clearErrors();
      errors = serverResult || inspect().errors;
      if (!serverResult && pendingMember != null) errors = errors.filter(error => error.at !== pendingMember);
      errors.forEach((error, i) => {
        const pos = cm.posFromIndex(error.at);
        const length = cm.getLine(pos.line).length;
        const marker = element("button", "ide-error-pin", "!");
        marker.type = "button";
        marker.title = error.message;
        marker.setAttribute("aria-label", `Строка ${pos.line + 1}. ${error.message}`);
        marker.onclick = () => visit(i);
        cm.setGutterMarker(pos.line, "ide-problems", marker);
        if (!length) return;
        const start = error.whole ? 0 : Math.min(pos.ch, length - 1);
        const file = error.fix?.file;
        const span = file && file.from < file.to;
        const from = span ? cm.posFromIndex(file.from) : { line: pos.line, ch: start };
        const to = span ? cm.posFromIndex(file.to) : { line: pos.line, ch: error.whole ? length : start + 1 };
        marks.push(cm.markText(from, to, { className: "cm-python-error", title: error.message }));
      });
      showError(0);
    });
  }
  cm.clearRunResult = () => {
    if (!serverResult) return;
    serverResult = null;
    clearTimeout(lintTimer);
    lint();
  };
  cm.showRunResult = (data, practice = false, explain) => {
    const assist = practice && data.practice_assist === true;
    const guided = assist && data.explanation?.action === "ip_help" && explain;
    const format = assist && data.explanation?.kind === "format";
    const line = data.syntax?.line || data.line || ((guided || format || data.explanation?.kind === "runtime") && data.explanation.line);
    const reason = data.syntax?.explanation || data.translation || data.detail || data.explanation?.headline || data.message;
    serverResult = [];
    if (data.status !== "ok" && line > 0 && line <= cm.lineCount() && reason) {
      const at = cm.indexFromPos({ line: line - 1, ch: 0 });
      const error = { at, message: reason, whole: true };
      if (guided) error.fix = { explain };
      if (assist && data.explanation?.action === "choose_file") {
        const file = PythonTools.missingFileAt(inspect(), at, at + cm.getLine(line - 1).length, files());
        if (file) error.fix = { file };
      }
      serverResult.push(error);
    }
    clearTimeout(lintTimer);
    lint();
  };
  function signature() {
    tip.hidden = true;
    if (!cm.hasFocus() || cm.somethingSelected() || cm.state.completionActive?.widget || !settings.automatic) return;
    if (cm.getValue().length > 16000) return;
    const call = PythonTools.callAt(inspect(), cm.indexFromPos(cm.getCursor()));
    if (!call) return;
    tip.replaceChildren(call.name + "(");
    call.params.split(", ").forEach((arg, i) => {
      if (i) tip.append(", ");
      tip.append(i === call.index ? element("strong", "", arg) : arg);
    });
    tip.append(")");
    const rect = shell.getBoundingClientRect();
    const cursor = cm.cursorCoords(null, "window");
    const box = cm.getWrapperElement().getBoundingClientRect();
    if (cursor.bottom < box.top || cursor.top > box.bottom) return;
    tip.hidden = false;
    tip.style.left = Math.max(4, Math.min(cursor.left - rect.left, rect.width - tip.offsetWidth - 8)) + "px";
    tip.style.top = (cursor.top - rect.top - tip.offsetHeight - 3) + "px";
  }
  function updateStatus() {
    const pos = cm.getCursor();
    position.textContent = `Стр. ${pos.line + 1}, ст. ${pos.ch + 1}`;
    const current = errors.findIndex(e => cm.posFromIndex(e.at).line === pos.line);
    if (current >= 0) showError(current);
    clearTimeout(signatureTimer);
    tip.hidden = true;
    signatureTimer = setTimeout(signature, 120);
  }
  function suggest(manual) {
    if (cm.somethingSelected() || cm.listSelections().length > 1 || cm.getOption("readOnly")) return;
    if (!manual && cm.getValue().length > 16000) return;
    const hint = instance => hintFor(instance, inspect(), files, manual);
    if (!hint(cm)) return;
    cm.showHint({ hint, completeSingle: false, extraKeys: { Tab: pickCompletion, Enter: pickCompletion } });
  }
  function definition() {
    const cursor = cm.getCursor();
    const word = cm.findWordAt(cursor);
    const at = PythonTools.definitionAt(inspect(), cm.indexFromPos(word.anchor));
    if (at != null) cm.setCursor(cm.posFromIndex(at));
  }
  cm.on("cursorActivity", updateStatus);
  cm.on("blur", () => { tip.hidden = true; });
  cm.on("scroll", () => { tip.hidden = true; });
  cm.on("startCompletion", () => {
    tip.hidden = true;
    const cursor = cm.getCursor();
    if (cm.getLine(cursor.line)[cursor.ch - 1] !== ".") return;
    pendingMember = cm.indexFromPos(cursor);
    if (!serverResult && errors.some(error => error.at === pendingMember)) lint();
  });
  cm.on("endCompletion", () => {
    if (pendingMember != null) {
      pendingMember = null;
      clearTimeout(lintTimer);
      lintTimer = setTimeout(lint, 180);
    }
    updateStatus();
  });
  cm.on("changes", (_, changes) => {
    clearTimeout(lintTimer);
    if (changes.some(change => change.origin === "setValue")) cm.closeHint();
    serverResult = null;
    if (marks.length || errors.length) cm.operation(clearErrors);
    updateStatus();
    lintTimer = setTimeout(lint, 550);
  });
  cm.on("inputRead", (_, change) => {
    if (cm.state.completionActive?.widget || !settings.automatic || change.origin !== "+input") return;
    if (change.text.length !== 1 || !/^[\p{L}_."'0-9]$/u.test(change.text[0])) return;
    const pos = cm.getCursor();
    if (/[\p{L}\d_]/u.test(cm.getLine(pos.line).charAt(pos.ch))) return;
    suggest(false);
  });
  updateStatus();
  lintTimer = setTimeout(lint, 300);
  return { suggest, correct, nextError, definition };
}


function bindDisplay(cm, shell, settings, find) {
  const full = shell.querySelector('[data-action="expand"]');
  const menu = shell.querySelector(".ide-options");
  const help = shell.querySelector(".ide-shortcuts");
  const options = shell.querySelector('[data-action="filter"]');
  const keyboard = shell.querySelector('[data-action="keyboard"]');
  const [smaller, larger] = menu.querySelectorAll("button");
  const run = document.getElementById("run");
  const outer = shell.closest(".editor-wrap");
  const task = document.querySelector("[data-editor-task]");
  const statement = task?.querySelector("#statement-fold");
  let pageBeforeFull;
  const moves = new Map();
  const inputs = menu.querySelectorAll("input");
  function paint() {
    shell.classList.toggle("ide-light", settings.light);
    document.body.classList.toggle("ide-light-hints", settings.light);
    shell.classList.toggle("ide-guides", settings.guides);
    shell.style.setProperty("--ide-size", settings.size + "px");
    menu.querySelector("span").textContent = settings.size;
    smaller.disabled = settings.size <= 12;
    larger.disabled = settings.size >= 24;
    inputs.forEach(box => { box.checked = settings[box.dataset.preference]; });
    cm.setOption("lineWrapping", settings.wrap);
    cm.refresh();
  }
  function save() {
    paint();
    try { localStorage.setItem("editor.preferences", JSON.stringify(settings)); } catch { /* session only */ }
  }
  smaller.onclick = () => { settings.size--; save(); };
  larger.onclick = () => { settings.size++; save(); };
  inputs.forEach(box => {
    box.onchange = () => { settings[box.dataset.preference] = box.checked; save(); };
  });
  function panels(show) {
    menu.hidden = show !== menu;
    help.hidden = show !== help;
    options.setAttribute("aria-expanded", String(!menu.hidden));
    keyboard.setAttribute("aria-expanded", String(!help.hidden));
  }
  panels(null);
  options.onclick = () => panels(menu.hidden ? menu : null);
  keyboard.onclick = () => panels(help.hidden ? help : null);
  help.querySelector("button").onclick = () => { panels(null); keyboard.focus(); };
  document.addEventListener("pointerdown", event => {
    if (![help, menu, options, keyboard].some(node => node.contains(event.target))) panels(null);
  });

  // Keep the real clock, input and output attached to the existing run logic.
  function move(id, parent) {
    const node = document.getElementById(id);
    if (!node) return;
    const slot = document.createComment(id);
    node.before(slot);
    moves.set(node, slot);
    parent.append(node);
  }
  function fullscreen(enabled) {
    if (enabled === document.body.classList.contains("editor-full")) return;
    cm.closeHint();
    panels(null);
    // Both panels leave the page flow, which can reset the window's scroll.
    if (enabled) pageBeforeFull = { x: window.scrollX, y: window.scrollY, open: statement?.open };
    if (statement) statement.open = enabled || pageBeforeFull.open;
    document.body.classList.toggle("editor-full", enabled);
    if (task && enabled) {
      task.tabIndex = 0;
      task.scrollTop = 0;
    } else if (task) {
      task.removeAttribute("tabindex");
    }
    full.title = enabled ? "Свернуть" : "На весь экран";
    full.setAttribute("aria-label", full.title);
    full.querySelector("use").setAttribute("href", "/static/icons.svg#" + (enabled ? "shrink" : "expand"));
    if (enabled && !outer.contains(run)) {
      const consolePanel = element("div", "ide-console");
      const bar = element("div", "run-bar");
      const io = element("div", "ide-io");
      const input = element("label", "", "Ввод для input()");
      const output = element("div", "", "Вывод");
      outer.append(consolePanel);
      consolePanel.append(bar, io);
      io.append(input, output);
      move("clock", bar);
      move("timer", bar);
      move("run", bar);
      move("stop-run", bar);
      move("stdin", input);
      move("output", output);
    } else if (!enabled) {
      moves.forEach((slot, node) => slot.replaceWith(node));
      moves.clear();
      outer.querySelector(".ide-console")?.remove();
    }
    cm.refresh();
    cm.focus();
    if (!enabled) window.scrollTo(pageBeforeFull.x, pageBeforeFull.y);
  }
  full.onclick = () => fullscreen(!document.body.classList.contains("editor-full"));
  cm.exitFull = () => fullscreen(false);
  cm.on("optionChange", (_, option) => {
    if (option === "readOnly" && cm.getOption("readOnly")) {
      cm.closeHint();
      find.close(false);
      cm.exitFull();
    }
  });
  cm.on("changes", (_, changes) => {
    if (changes.some(change => change.origin === "setValue")) panels(null);
  });
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape" || event.defaultPrevented || document.querySelector("dialog[open]")) return;
    if (cm.state.completionActive?.widget) cm.closeHint();
    else if (!menu.hidden || !help.hidden) { panels(null); cm.focus(); }
    else if (find.isOpen()) find.close();
    else if (document.body.classList.contains("editor-full")) cm.exitFull();
    else if (cm.hasFocus()) {
      // Escape followed by Tab leaves the editor, even with custom indentation.
      const tab = e => {
        if (e.key === "Tab") e.stopImmediatePropagation();
      };
      cm.getInputField().addEventListener("keydown", tab, { capture: true, once: true });
      return;
    } else return;
    event.preventDefault();
    event.stopPropagation();
  }, true);
  if (window.ResizeObserver) {
    const resize = new ResizeObserver(() => cm.refresh());
    resize.observe(shell.querySelector(".ide-content"));
  }
  paint();
  return full;
}

// Draft text still comes from the page. History never leaves this tab and can
// only be restored for the same workspace, task and unchanged draft.
function bindDrafts(cm) {
  const views = new Map();
  let active;
  cm.loadDraft = (key, source, reset = false) => {
    if (active && !reset) {
      const { left, top } = cm.getScrollInfo();
      const value = cm.getValue();
      views.delete(active);
      if (value.length < 80000) {
        views.set(active, { value, left, top, ranges: cm.listSelections(), history: cm.getHistory() });
        if (views.size > 12) views.delete(views.keys().next().value);
      }
    }
    cm.debugger?.leaveDraft(active, reset);
    active = key;
    const saved = views.get(key);
    views.delete(key);
    cm.setValue(source);
    cm.debugger?.enterDraft(key, reset);
    cm.clearHistory();
    if (!reset && saved?.value === source) {
      cm.setSelections(saved.ranges, 0, { scroll: false });
      cm.setHistory(saved.history);
      cm.scrollTo(saved.left, saved.top);
    } else if (source.startsWith("#") && source.endsWith("\n\n") && cm.lineCount() <= 8) {
      cm.setCursor(cm.lastLine(), 0, { scroll: false });
    }
    cm.refresh();
  };
}

function create(textarea, { files, debugInput, executionHeaders }) {
  const settings = { size: 15, light: false, guides: true, wrap: true, automatic: true };
  try {
    const saved = JSON.parse(localStorage.getItem("editor.preferences"));
    if (saved) {
      for (const key of ["light", "guides", "wrap", "automatic"]) {
        if (typeof saved[key] === "boolean") settings[key] = saved[key];
      }
      if (Number.isInteger(saved.size)) settings.size = Math.min(24, Math.max(12, saved.size));
    }
  } catch { /* Ignore disabled storage. */ }
  const shell = buildPanel(textarea);
  const cm = CodeMirror.fromTextArea(textarea, {
    mode: { name: "python", version: 3 }, theme: "classroom",
    screenReaderLabel: "Редактор Python",
    spellcheck: false, autocorrect: false, autocapitalize: false,
    lineNumbers: true, indentUnit: 4, tabSize: 4, indentWithTabs: false, lineWrapping: settings.wrap,
    matchBrackets: true, autoCloseBrackets: { pairs: "()[]{}''\"\"", triples: "'\"", explode: "" },
    styleActiveLine: true, foldGutter: { foldOnChangeTimeSpan: 220 }, scrollPastEnd: true,
    gutters: ["ide-problems", "debug-points", "CodeMirror-linenumbers", "CodeMirror-foldgutter"],
    highlightSelectionMatches: { minChars: 2, showToken: /[\w\u0400-\u04ff]/ },
    configureMouse(_cm, _repeat, event) {
      return event.altKey ? { addNew: true } : {};
    },
  });
  cm.on("renderLine", (_, line, node) => {
    const width = CodeMirror.countColumn(line.text, null, 4);
    if (width >= 4) node.style.setProperty("--ide-indent", Math.floor(width / 4) * 4 + "ch");
    if (width >= 8) node.classList.add("ide-deep");
  });
  const find = bindFind(cm, shell);
  const tools = bindAnalysis(cm, shell, files, settings);
  const full = bindDisplay(cm, shell, settings, find);
  bindDrafts(cm);
  cm.executionHeaders = executionHeaders;
  if (debugInput && window.PythonDebugger) cm.debugger = PythonDebugger.install(cm, shell, debugInput);
  const run = document.getElementById("run");
  const edit = fn => instance => {
    if (!instance.getOption("readOnly")) return fn(instance);
  };
  cm.setOption("extraKeys", {
    Tab: edit(smartTab), "Shift-Tab": "indentLess", Backspace: edit(smartBackspace),
    Enter: edit(pythonEnter), "Shift-Enter": edit(insertLineAfter),
    "Ctrl-Space": () => tools.suggest(true), "Alt-Space": () => tools.suggest(true),
    "Ctrl-/": "toggleComment", "Cmd-/": "toggleComment",
    "Ctrl-D": edit(duplicateLine), "Cmd-D": edit(duplicateLine),
    "Ctrl-Y": "deleteLine", "Cmd-Shift-K": "deleteLine",
    "Alt-Up": edit(instance => moveLines(instance, -1)), "Alt-Down": edit(instance => moveLines(instance, 1)),
    "Ctrl-F": () => find.open(), "Cmd-F": () => find.open(),
    "Ctrl-H": () => find.open(true), "Cmd-Alt-F": () => find.open(true),
    "Ctrl-L": find.jump, "Cmd-L": find.jump, "Alt-J": selectNextOccurrence,
    "Ctrl-B": tools.definition, "Cmd-B": tools.definition,
    "Ctrl-Enter": () => run.click(), "Cmd-Enter": () => run.click(),
    "Shift-F10": () => run.click(), F11: () => full.click(), F2: tools.nextError, "Alt-Enter": tools.correct,
  });
  document.fonts?.ready.then(() => cm.refresh());
  return cm;
}

// The console always belongs to one exact run of the current draft. A
// discarded file read or a late HTTP reply must not paint the next task.
function bindRunner(cm, { run, stop, stdin, timer, output, upload, readFile, canRun, beforeRun,
                          endpoint = "/api/playground", onResult, onReset }) {
  const empty = output.textContent;
  let active = null;
  let hasOutput = false;

  function sync() {
    run.hidden = !!active;
    run.disabled = !!active || !!cm.getOption("readOnly") || (canRun && !canRun());
    stop.hidden = !active;
  }
  function finish(text, elapsedMs) {
    if (active) {
      clearInterval(active.tick);
      clearTimeout(active.timeout);
      active = null;
    }
    const focused = document.activeElement === stop;
    output.textContent = text;
    timer.textContent = Number.isFinite(elapsedMs)
      ? `Время: ${(elapsedMs / 1000).toFixed(3)} с` : "Время: —";
    sync();
    if (focused && !run.disabled) run.focus({ preventScroll: true });
  }
  function reset(text = empty) {
    active?.controller.abort();
    hasOutput = false;
    finish(text);
    onReset?.();
  }
  function changed(inputChanged) {
    const debugClosed = inputChanged && cm.debugger?.invalidateInput();
    if (inputChanged) cm.clearRunResult();
    if (active || hasOutput || debugClosed) {
      reset("Код или ввод изменились. Запусти программу ещё раз.");
    }
  }
  async function launch() {
    if (active || run.disabled || cm.getOption("readOnly") || (canRun && !canRun())) return;
    beforeRun?.();
    const source = cm.getValue();
    const input = stdin.value;
    const job = { controller: new AbortController() };
    active = job;
    const focused = document.activeElement === run;
    sync();
    if (focused) stop.focus({ preventScroll: true });
    const started = performance.now();
    timer.textContent = "Время: 0.0 с";
    output.textContent = "Запускаю…";
    cm.clearRunResult();
    job.tick = setInterval(() => {
      timer.textContent = `Время: ${((performance.now() - started) / 1000).toFixed(1)} с`;
    }, 100);
    job.timeout = setTimeout(() => {
      if (active === job) reset("Сервер не ответил вовремя. Проверь связь и повтори запуск.");
    }, 20000);
    try {
      const file = await readFile(job.controller.signal);
      if (active !== job) return;
      const response = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...cm.executionHeaders?.() },
        signal: job.controller.signal,
        body: JSON.stringify({ code: source, stdin: input, ...file }),
      });
      const data = await response.json().catch(() => ({}));
      if (active !== job) return;
      if (cm.getValue() !== source || stdin.value !== input) return changed(true);
      hasOutput = true;
      if (!response.ok || data?.ok !== true) {
        if (data?.line) cm.showRunResult(data);
        const reason = response.status === 413 ? "Программа, ввод и файл вместе превышают 2 МБ."
          : "Не удалось запустить программу. Проверь связь и повтори запуск.";
        finish(data?.detail || reason);
        onResult?.(data);
        return;
      }
      if (!["ok", "timeout", "error"].includes(data.status) || typeof data.stdout !== "string" ||
          typeof data.stderr !== "string" || !Number.isFinite(data.elapsed_ms) || data.elapsed_ms < 0) {
        finish("Сервер не подтвердил результат. Повтори запуск.");
        return;
      }
      cm.showRunResult(data);
      const parts = [data.stdout, data.stderr, data.detail, data.translation].filter(Boolean);
      if (data.status === "timeout" && !data.detail) parts.push("Программа остановлена по ограничению времени.");
      finish(parts.join("\n") || "Программа завершилась без вывода.", data.elapsed_ms);
      onResult?.(data);
    } catch (error) {
      if (active !== job) return;
      hasOutput = true;
      finish(error instanceof TypeError ? "Не удалось связаться с сервером. Повтори запуск."
        : error.message || "Не удалось запустить программу.");
    }
  }
  run.addEventListener("click", launch);
  stop.addEventListener("click", () => reset("Запуск остановлен."));
  document.addEventListener("keydown", event => {
    if (active && (event.ctrlKey || event.metaKey) && event.key === "F2") {
      event.preventDefault();
      stop.click();
    }
  });
  cm.on("changes", () => changed(false));
  cm.on("debugStart", () => { if (active) reset(); });
  cm.on("optionChange", (_, option) => { if (option === "readOnly") sync(); });
  stdin.addEventListener("input", () => changed(true));
  upload?.addEventListener("change", () => changed(true));
  window.addEventListener("pagehide", () => { if (active) reset(); });
  window.addEventListener("accountreset", () => reset());
  sync();
  return { reset, sync };
}

return { create, bindRunner };
})();
