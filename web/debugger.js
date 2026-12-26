/* Shared by practice, control and the playground. Only the server runs Python. */
window.PythonDebugger = (() => {
  "use strict";
  let watchListId = 0;

  function node(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text != null) el.textContent = text;
    return el;
  }

  const paths = {
    start: "M8 8h8a2 2 0 0 1 2 2v5a6 6 0 0 1-12 0v-5a2 2 0 0 1 2-2ZM9 8V6a3 3 0 0 1 6 0v2M12 13v8M3 6l3 4m15-4-3 4M2 14h4m12 0h4M3 21l4-4m14 4-4-4",
    restart: "M4 10a8 8 0 1 1 2 8M4 4v6h6",
    continue: "M6 4l13 8-13 8Z",
    pause: "M8 5v14M16 5v14",
    stop: "M5 5h14v14H5Z",
    next: "M3 12a9 9 0 0 1 17-2m0-5v6h-6M13 17a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
    step: "M12 3v11m-5-5 5 5 5-5M13 20a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
    out: "M12 14V3m-5 5 5-5 5 5M13 20a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
    cursor: "M3 6h12M3 12h10M3 18h6m0-10 4 4-4 4M17 9h4m-2 0v12m-2 0h4",
    close: "M6 6l12 12M6 18 18 6",
  };

  function button(id, title, key = "", label = "") {
    const el = node("button", "dbg-btn dbg-" + id);
    el.type = "button";
    el.title = title + (key ? ` (${key})` : "");
    el.setAttribute("aria-label", title);
    el.innerHTML = `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[id]}"/></svg>`;
    if (label) el.append(node("span", "", label));
    return el;
  }

  async function request(headers, data, keepalive) {
    const response = await fetch("/api/debug", {
      method: "POST", headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify(data), keepalive,
      signal: keepalive ? undefined : window.AbortSignal?.timeout?.(15000),
    });
    if (response.status === 413) throw new Error("Слишком большой файл или программа.");
    const result = await response.json().catch(() => null);
    if (!response.ok || !result?.ok) {
      throw Object.assign(new Error(result?.detail || "Сервер не подтвердил шаг. Перезапусти отладку."), {
        line: result?.line,
        notStarted: result?.ok === false && result.not_started === true,
      });
    }
    if (data.action !== "stop" && data.action !== "pause") {
      const live = ["ready", "paused", "input"].includes(result.status);
      if (result.ok !== true || !Array.isArray(result.frames) || typeof result.stdout !== "string" ||
          typeof result.session !== "string" ||
          (live ? !result.session || (data.session && data.session !== result.session)
                : !["done", "error"].includes(result.status) || result.session !== "")) {
        throw new Error("Сервер не подтвердил шаг. Перезапусти отладку.");
      }
    }
    return result;
  }

  function install(cm, shell, debugInput) {
    const post = (data, keepalive = false) => request(cm.executionHeaders?.(), data, keepalive);
    const start = button("start", "Отладка", "Shift+F9", "Отладка");
    shell.querySelector(".ide-file").after(start);
    const panel = node("section", "dbg");
    panel.hidden = true;
    panel.tabIndex = -1;
    panel.setAttribute("aria-label", "Отладчик Python");
    panel.innerHTML = `
      <div class="dbg-tools"></div>
      <div class="dbg-retry" hidden>
        <span role="status"></span>
        <button type="button"></button>
      </div>
      <div class="dbg-head">
        <nav aria-label="Панели отладки"></nav>
        <span class="dbg-hint">Нажми на номер строки для остановки</span>
        <select aria-label="Стек вызовов"></select>
      </div>
      <div class="dbg-body">
        <div class="dbg-vars">
          <div class="dbg-inspect">
            <div class="dbg-stack" aria-label="Вызовы"></div>
            <div class="dbg-list"></div>
          </div>
          <form class="dbg-page" hidden aria-label="Просмотр элементов">
            <button type="button" class="dbg-prev" aria-label="Предыдущие элементы">‹</button>
            <span role="status"></span>
            <button type="button" class="dbg-more" aria-label="Следующие элементы">›</button>
            <input type="number" step="1" required placeholder="Индекс" aria-label="Перейти к индексу">
            <button type="submit" aria-label="Перейти">→</button>
          </form>
          <form class="dbg-watch">
            <input aria-label="Выражение для наблюдения" maxlength="120" spellcheck="false"
              placeholder="Выражение, например a[i]" autocomplete="off">
            <button type="submit" title="Добавить выражение" aria-label="Добавить выражение">+</button>
            <button type="button" class="dbg-from-code" hidden aria-label="Наблюдать выделенное выражение"
              aria-keyshortcuts="Alt+F8">Из кода</button>
          </form>
        </div>
        <div class="dbg-terminal" hidden>
          <pre tabindex="0" aria-label="Вывод отладчика"></pre>
          <form class="dbg-prompt" hidden>
            <span>input()</span><input aria-label="Ввод для программы" maxlength="8000" autocomplete="off">
            <button type="submit">Ввести ↵</button>
          </form>
        </div>
        <div class="dbg-breaks" hidden></div>
        <div class="dbg-data" hidden>
          <label>Ввод после перезапуска отладчика<textarea aria-label="Ввод для отладки" spellcheck="false" maxlength="80000"></textarea></label>
        </div>
      </div>`;
    shell.append(panel);
    const find = sel => panel.querySelector(sel);
    const tools = find(".dbg-tools");
    const retry = find(".dbg-retry");
    const retryButton = retry.querySelector("button");
    const status = node("span", "dbg-status");
    status.setAttribute("role", "status");
    const stack = find("select");
    const calls = find(".dbg-stack");
    const list = find(".dbg-list");
    const pager = find(".dbg-page");
    const jump = pager.querySelector("input");
    const output = find("pre");
    const prompt = find(".dbg-prompt");
    const input = prompt.querySelector("input");
    const watch = find(".dbg-watch input");
    const fromCode = find(".dbg-from-code");
    const watchPlaceholder = watch.placeholder;
    const suggestions = node("datalist");
    suggestions.id = "dbg-watches-" + (++watchListId);
    watch.after(suggestions);
    const data = find("textarea");
    const tabs = {};
    const controls = {};
    const points = new Map();
    const drafts = new Map();
    let watches = [], current, previous, marked, session = "", sequence = 0, busy = false;
    let activeTab = "vars", selected = 0, override = false, rememberedInput = "";

    function control(id, name, key, label) {
      const btn = button(id, name, key, label);
      btn.onclick = () => execute(id);
      controls[id] = btn;
      tools.append(btn);
    }
    control("restart", "Перезапустить", "Shift+F9");
    control("stop", "Остановить отладку", "Ctrl+F2");
    tools.append(node("i"));
    control("continue", "Продолжить", "F9", "Продолжить");
    control("pause", "Приостановить");
    control("next", "Шаг с обходом", "F8", "Шаг");
    control("step", "Войти в функцию", "F7", "Войти");
    control("out", "Выйти из функции", "Shift+F8", "Выйти");
    control("cursor", "До курсора", "Alt+F9");
    tools.append(status);
    control("close", "Закрыть отладчик");

    function selectTab(key) {
      activeTab = key;
      for (const [id, tab] of Object.entries(tabs)) {
        tab.setAttribute("aria-pressed", String(key === id));
        find(".dbg-" + id).hidden = key !== id;
      }
      stack.hidden = key !== "vars" || !current?.frames?.length;
      if (key === "terminal") output.scrollTop = output.scrollHeight;
      if (key === "breaks") renderPoints();
    }
    for (const [key, name] of Object.entries({
      vars: "Переменные", terminal: "Консоль", breaks: "Точки", data: "Ввод",
    })) {
      const tab = node("button", "", name);
      tab.type = "button";
      tab.onclick = () => selectTab(key);
      tabs[key] = tab;
      find("nav").append(tab);
    }
    data.oninput = () => { override = true; };

    function syncControls() {
      const paused = current?.status === "paused" && !busy && session;
      const prepared = current?.status === "ready" && !busy && session;
      controls.continue.disabled = !paused && !prepared;
      for (const id of ["next", "step", "out", "cursor"]) controls[id].disabled = !paused;
      controls.out.disabled ||= current?.frames?.length < 2;
      controls.stop.disabled = !session && !busy;
      controls.restart.disabled = busy || !!cm.getOption("readOnly");
      controls.pause.hidden = !busy;
      controls.pause.disabled = !session;
      controls.continue.hidden = busy;
      start.disabled = !!cm.getOption("readOnly");
      start.setAttribute("aria-expanded", String(!panel.hidden));
      watch.disabled = busy || prepared;
      find(".dbg-watch button[type=submit]").disabled = watch.disabled || watches.length >= 10;
      syncSelection();
      input.disabled = busy;
      prompt.querySelector("button").disabled = busy;
      for (const el of list.querySelectorAll(".dbg-expand, .dbg-back")) el.disabled = busy;
      for (const el of pager.elements) el.disabled = busy || el.dataset.limit === "true";
    }

    function highlight(line, error = false) {
      if (marked) {
        cm.removeLineClass(marked, "background", "dbg-line");
        cm.removeLineClass(marked, "background", "dbg-fault");
      }
      marked = null;
      if (!Number.isInteger(line) || line < 1 || line > cm.lineCount()) return;
      const pos = { line: line - 1, ch: 0 };
      cm.foldCode?.(pos, null, "unfold");
      marked = cm.addLineClass(pos.line, "background", error ? "dbg-fault" : "dbg-line");
      cm.scrollIntoView(pos, 56);
    }

    function snapshotPoints() {
      const result = [];
      for (const [handle, point] of points) {
        const index = cm.getLineNumber(handle);
        if (index == null) points.delete(handle);
        else result.push({ line: index + 1, condition: point.condition });
      }
      return result.sort((a, b) => a.line - b.line);
    }

    function pin(index, condition = "") {
      const handle = cm.getLineHandle(index);
      if (!handle || points.size >= 100 || /^\s*(#|$)/.test(handle.text)) return;
      const marker = node("span", "dbg-dot");
      marker.title = condition || "Убрать точку останова";
      marker.classList.toggle("conditional", !!condition);
      cm.setGutterMarker(handle, "debug-points", marker);
      points.set(handle, { condition, marker });
    }

    function togglePoint(index) {
      const handle = cm.getLineHandle(index);
      if (points.delete(handle)) cm.setGutterMarker(handle, "debug-points", null);
      else pin(index);
      if (!panel.hidden && activeTab === "breaks") renderPoints();
    }
    cm.on("gutterClick", (_, line, gutter, event) => {
      if (gutter === "CodeMirror-linenumbers" || gutter === "debug-points") {
        event.preventDefault();
        togglePoint(line);
      }
    });
    shell.querySelector(".CodeMirror-gutters").title = "Нажми на номер строки, чтобы поставить точку останова";

    function renderPoints() {
      const box = find(".dbg-breaks");
      box.replaceChildren(node("div", "dbg-note", "Нажми на номер строки, чтобы поставить или убрать точку останова."));
      for (const { line, condition } of snapshotPoints()) {
        const entry = points.get(cm.getLineHandle(line - 1));
        const row = node("div", "dbg-row");
        const jump = node("button", "", "Строка " + line);
        jump.type = "button";
        jump.onclick = () => { cm.setCursor(line - 1, 0); cm.focus(); };
        const field = node("input");
        field.maxLength = 120;
        field.placeholder = "Условие, например i == 5";
        field.setAttribute("aria-label", "Условие для строки " + line);
        field.value = condition;
        field.oninput = () => {
          entry.condition = field.value.trim();
          entry.marker.title = entry.condition || "Убрать точку останова";
          entry.marker.classList.toggle("conditional", !!entry.condition);
        };
        const remove = button("close", "Убрать точку на строке " + line);
        remove.onclick = () => togglePoint(line - 1);
        row.append(jump, field, remove);
        box.append(row);
      }
    }

    function frameLabel(frame, index, frames) {
      if (frame.name === "<module>") return "main.py";
      const repeated = frames.some((other, i) => i !== index && other.name === frame.name);
      return (repeated ? `#${index} ` : "") + frame.name + "()";
    }

    function suggestWatches(frame) {
      const options = [];
      const seen = new Set();
      const rows = frame ? [...(frame.locals || []), ...(current.globals || [])] : [];
      for (const { name, type } of rows) {
        if (seen.has(name) || !/^[\p{ID_Start}_][\p{ID_Continue}]*$/u.test(name)) continue;
        seen.add(name);
        let expressions;
        if (type === "IPv4Network" || type === "IPv6Network") {
          expressions = ["netmask", "network_address", "broadcast_address", "prefixlen", "num_addresses", "hostmask"]
            .map(field => name + "." + field);
        } else if (type === "IPv4Address" || type === "IPv6Address") {
          const width = type === "IPv4Address" ? 32 : 128;
          expressions = [name + ".packed[-1]", "int(" + name + ")", "bin(int(" + name + "))",
            `format(int(${name}), '0${width}b')`, "int(" + name + ").bit_count()"];
        } else continue;
        for (const expression of expressions) {
          if (expression.length <= watch.maxLength && !watches.includes(expression)) options.push(expression);
        }
        if (options.length >= 20) break;
      }
      suggestions.replaceChildren(...options.slice(0, 20).map(text => new Option(text, text)));
      if (options.length) watch.setAttribute("list", suggestions.id);
      else watch.removeAttribute("list");
      watch.placeholder = options.length ? "Например, " + options[0] : watchPlaceholder;
    }

    function showBits(row, variable, key, expanded) {
      if (!["IPv4Address", "IPv4Network"].includes(variable.type)) return;
      const match = /^(\d{1,3}(?:\.\d{1,3}){3})(?:\/(\d{1,2}))?$/.exec(variable.value);
      if (!match || (match[2] != null) !== (variable.type === "IPv4Network")) return;
      const octets = match[1].split(".").map(Number);
      const prefix = Number(match[2] || 0);
      if (prefix > 32 || octets.some(n => n > 255)) return;
      const toggle = node("button", "dbg-bit-toggle", "32 бита");
      toggle.type = "button";
      toggle.dataset.key = key;
      toggle.setAttribute("aria-label", "Двоичная запись " + variable.name);
      const bits = node("div", "dbg-bits");
      bits.id = suggestions.id + "-bits-" + list.childElementCount;
      toggle.setAttribute("aria-controls", bits.id);
      for (const [i, octet] of octets.entries()) {
        const binary = octet.toString(2).padStart(8, "0");
        const group = node("span");
        const n = Math.max(0, Math.min(8, prefix - i * 8));
        if (n) group.append(node("span", "dbg-prefix", binary.slice(0, n)));
        group.append(binary.slice(n));
        bits.append(group);
      }
      if (match[2]) {
        bits.title = "Подчёркнутые биты задают сеть, остальные — номер узла";
        bits.append(node("small", "", `Сеть ${prefix} · Узел ${32 - prefix}`));
      }
      function expand(open) {
        toggle.setAttribute("aria-expanded", String(open));
        bits.hidden = !open;
      }
      toggle.onclick = () => {
        expand(bits.hidden);
        const overflow = bits.getBoundingClientRect().bottom - list.getBoundingClientRect().bottom;
        if (!bits.hidden && overflow > 0) list.scrollTop += overflow;
      };
      expand(expanded.has(key));
      row.append(toggle);
      list.append(bits);
    }

    function collectionRequest(page, start = page.start, path = page.path) {
      return { name: page.name, scope: page.scope, frame: page.frame, path, start };
    }

    function clearCollection() {
      pager.hidden = true;
      pager.onsubmit = null;
      pager.querySelector(".dbg-prev").onclick = pager.querySelector(".dbg-more").onclick = null;
      pager.querySelector("span").textContent = "";
      jump.value = jump.min = jump.max = jump.title = "";
      find(".dbg-watch").hidden = false;
    }

    function showCollection(page) {
      const { name, trail, size, items, path, start } = page;
      const head = node("div", "dbg-path");
      const back = node("button", "dbg-back", "← Назад");
      back.type = "button";
      back.onclick = () => {
        if (path.length) return execute("inspect", collectionRequest(page, path.at(-1), path.slice(0, -1)));
        delete current.collection;
        renderValues();
        syncControls();
        list.querySelectorAll(".dbg-expand").forEach(el => {
          if (el.dataset.scope === page.scope && el.dataset.name === name) el.focus();
        });
      };
      const title = node("b", "", name + trail.join(""));
      title.title = title.textContent;
      head.append(back, title);
      list.append(head);
      if (!size) list.append(node("div", "dbg-note", "Здесь пока нет элементов."));
      const prev = pager.querySelector(".dbg-prev");
      const more = pager.querySelector(".dbg-more");
      prev.dataset.limit = String(start === 0);
      more.dataset.limit = String(start + items.length >= size);
      const to = index => execute("inspect", collectionRequest(page, index));
      prev.onclick = () => to(Math.max(0, start - page.limit));
      more.onclick = () => to(start + items.length);
      const end = start + items.length - 1;
      pager.querySelector("span").textContent = size ? `[${start}${end === start ? "" : "–" + end}] · ${size}` : "Пусто";
      jump.min = -size;
      jump.max = size - 1;
      jump.value = "";
      jump.title = "Индекс от 0 до " + (size - 1) + ". Последний элемент — −1";
      jump.dataset.limit = pager.querySelector("[type=submit]").dataset.limit = String(!size);
      pager.onsubmit = event => {
        event.preventDefault();
        const index = jump.valueAsNumber;
        if (!busy && Number.isSafeInteger(index) && index >= -size && index < size) {
          to(index < 0 ? size + index : index);
        }
      };
    }

    function renderValues(keepPosition = false) {
      const scroll = list.scrollTop;
      const expanded = new Set(Array.from(list.querySelectorAll('.dbg-bit-toggle[aria-expanded="true"]'),
        button => button.dataset.key));
      list.replaceChildren();
      calls.replaceChildren(node("div", "dbg-label", "Стек вызовов"));
      for (const [index, frame] of (current?.frames || []).entries()) {
        const name = frameLabel(frame, index, current.frames);
        const call = node("button", "", name);
        call.type = "button";
        call.title = name;
        call.append(node("span", "", frame.line));
        call.setAttribute("aria-pressed", String(selected === index));
        call.onclick = () => { stack.selectedIndex = index; stack.onchange(); };
        calls.append(call);
      }
      calls.hidden = !current?.frames?.length;
      const frame = current?.frames?.[selected];
      suggestWatches(frame);
      const last = frame?.id == null ? undefined : previous?.frames?.find(f => f.id === frame.id);
      const page = current?.collection;
      if (!page) clearCollection();
      function group(label, rows, before, scope) {
        if (!rows?.length) return;
        if (label) list.append(node("div", "dbg-label", label));
        for (const v of rows) {
          const row = node("div", "dbg-value");
          const old = before?.find(item => item.name === v.name && item.index === v.index);
          const changed = old && (v.value !== old.value || v.type !== old.type);
          const value = node("code", changed ? "changed" : "", v.value);
          if (changed) value.title = "Было " + old.value;
          row.append(node("b", "", v.name), node("span", "", "="), value, node("small", "", v.reason || v.type));
          list.append(row);
          showBits(row, v, JSON.stringify([frame?.id, label, page?.name, page?.path, v.name]), expanded);
          if (session && scope && v.size > 0 && (!page || page.path.length < 6)) {
            const open = node("button", "dbg-expand", "Элементы · " + v.size);
            open.type = "button";
            open.dataset.scope = scope;
            open.dataset.name = v.name;
            open.setAttribute("aria-label", `Элементы ${v.name}, всего ${v.size}`);
            open.onclick = () => execute("inspect", page
              ? collectionRequest(page, 0, [...page.path, v.index])
              : { scope, name: v.name, frame: scope === "globals" ? 0 : frame.id, path: [], start: 0 });
            row.append(open);
          }
          if (scope === "watches") {
            const remove = button("close", "Убрать выражение " + v.name);
            remove.disabled = busy;
            remove.onclick = () => {
              watches = watches.filter(text => text !== v.name);
              refreshWatches();
            };
            row.append(remove);
          }
        }
      }
      if (page) {
        pager.hidden = false;
        find(".dbg-watch").hidden = true;
        showCollection(page);
        const old = previous?.collection;
        const same = old && old.scope === page.scope && old.frame === page.frame && old.name === page.name
          && JSON.stringify(old.trail) === JSON.stringify(page.trail);
        group("", page.items, same ? old.items : null, "items");
        list.scrollTop = keepPosition && same && old.start === page.start ? scroll : 0;
        return;
      }
      if (current?.returned && !selected) group("Возвращено", [current.returned]);
      group("Наблюдение", watches.map(name => frame?.watches?.find(w => w.name === name)
        || { name, value: "при запуске", type: "" }), last?.watches, "watches");
      group("Локальные", frame?.locals, last?.locals, "locals");
      group(frame?.name && frame.name !== "<module>" ? "Глобальные" : "", current?.globals, previous?.globals, "globals");
      if (!list.childElementCount) {
        list.append(node("div", "dbg-note", "Здесь появятся значения переменных после первого присваивания."));
      }
    }

    function refreshWatches() {
      if (session && !busy && current?.status !== "ready") execute("inspect", null);
      else { renderValues(); syncControls(); }
    }
    function syncSelection() {
      const paused = !panel.hidden && session && current?.status === "paused";
      const text = paused && cm.somethingSelected() ? cm.getSelection().trim() : "";
      fromCode.hidden = !text;
      if (!text) return "";
      const problem = cm.listSelections().length !== 1 || /[\r\n]/.test(text) ? "Выдели одно выражение в одной строке"
        : text.length > watch.maxLength ? "Выдели не больше 120 символов"
        : watches.includes(text) ? "Выражение уже в наблюдении"
        : watches.length >= 10 ? "Сначала убери одно из 10 выражений" : "";
      fromCode.title = problem || "Наблюдать выделенное выражение (Alt+F8)";
      fromCode.disabled = busy || !!problem;
      return text;
    }
    function observeSelection() {
      if (!session || busy || current?.status !== "paused") return;
      selectTab("vars");
      const text = syncSelection();
      if (!text) {
        if (current.collection) {
          delete current.collection;
          renderValues();
        }
        return watch.focus();
      }
      if (fromCode.disabled) return;
      // Keep any expression the pupil is still typing in the watch field.
      watches.unshift(text);
      list.scrollTop = 0;
      refreshWatches();
    }
    cm.on("cursorActivity", syncSelection);
    fromCode.onclick = observeSelection;
    find(".dbg-watch").onsubmit = event => {
      event.preventDefault();
      const text = watch.value.trim();
      if (!text || watch.disabled || watches.includes(text) || watches.length >= 10) return;
      watches.push(text);
      watch.value = "";
      refreshWatches();
    };
    prompt.onsubmit = event => { event.preventDefault(); execute("input"); };
    stack.onchange = () => {
      delete current.collection;
      selected = stack.selectedIndex;
      highlight(current.frames[selected].line, current.status === "error" && !selected);
      renderValues();
    };

    function display(result, action) {
      if (action !== "inspect") {
        previous = current;
        selected = 0;
      }
      current = result;
      const { frames = [], line, detail, steps } = result;
      if (!session || (result.collection?.frame && frames[selected]?.id !== result.collection.frame)) {
        delete result.collection;
      }
      const error = result.status === "error";
      const waiting = result.status === "input";
      const ended = result.status === "done";
      const labels = { done: "Завершено", error: "Ошибка", input: "Нужен ввод", stopped: "Остановлено" };
      const title = labels[result.status] || detail || "Пауза";
      status.textContent = title + (line && !ended ? " · стр. " + line : "");
      status.title = steps ? `Выполнено шагов: ${steps}` : title;
      status.classList.toggle("error", error);
      output.textContent = (result.stdout || "") + (error ? (result.stdout ? "\n" : "") + detail : "");
      tabs.terminal.classList.toggle("unread", !!output.textContent && !error && !ended && !waiting);
      stack.replaceChildren(...frames.map((f, index) => {
        const name = frameLabel(f, index, frames);
        return new Option(`${name} · ${f.line}`, index);
      }));
      stack.selectedIndex = selected;
      stack.disabled = frames.length < 2;
      highlight(ended ? null : frames[selected]?.line || line, error);
      renderValues(action !== "inspect");
      prompt.hidden = !waiting;
      if ((waiting && action !== "inspect") || error || ended) selectTab("terminal");
      else if (action === "input" || activeTab === "data") selectTab("vars");
      else selectTab(activeTab);
      syncControls();
      if (waiting && action !== "inspect") input.focus({ preventScroll: true });
    }

    function release(token) {
      if (token) post({ action: "stop", session: token }, true).catch(() => {});
    }

    function clearRetry() {
      retry.hidden = true;
      retryButton.onclick = null;
      retry.querySelector("span").textContent = "";
    }

    function offerRetry(action, message, collection) {
      // Only a rejection before dispatch is safe to repeat. In particular,
      // input() must never receive the same line twice after a lost reply.
      const labels = { restart: "Повторить запуск", continue: "Продолжить", inspect: "Обновить", cursor: "До курсора" };
      retryButton.hidden = action === "input";
      retryButton.textContent = labels[action] || "Повторить шаг";
      retryButton.onclick = () => execute(action, collection);
      retry.hidden = false;
      retry.querySelector("span").textContent = message;
      status.textContent = !session ? "Запуск отложен" : action === "input" ? "Ввод не отправлен" :
        current?.line ? `Пауза · стр. ${current.line}` : "Пауза";
      if (action === "inspect") renderValues();
      syncControls();
      if (action === "input") {
        selectTab("terminal");
        input.focus({ preventScroll: true });
      }
    }

    function cancel(close) {
      sequence++;
      clearRetry();
      release(session);
      session = "";
      busy = false;
      input.value = "";
      highlight(null);
      if (close) {
        panel.hidden = true;
        shell.classList.remove("debugging");
        previous = current = null;
        suggestWatches(null);
        clearCollection();
        stack.replaceChildren();
        list.replaceChildren();
        calls.replaceChildren();
        output.textContent = "";
        syncControls();
      } else {
        display({ ...current, status: "stopped", line: null, frames: [], detail: "" }, "stop");
      }
    }

    async function execute(action, collection = current?.collection && collectionRequest(current.collection)) {
      if (action === "close" || action === "stop") {
        cancel(action === "close");
        start.focus({ preventScroll: true });
        return;
      }
      if (action === "pause") {
        if (busy && session) post({ action, session }).catch(() => {});
        return;
      }
      if (busy || cm.getOption("readOnly")) return;
      const restoreFocus = document.activeElement;
      const starting = action === "restart";
      if (!starting && !session) return;
      clearRetry();
      if (starting) {
        collection = null;
        clearCollection();
        CodeMirror.signal(cm, "debugStart");
        cm.clearRunResult?.();
        release(session);
        session = "";
        current = previous = null;
        suggestWatches(null);
        panel.hidden = false;
        shell.classList.add("debugging");
        cm.closeHint();
        highlight(null);
        selectTab("vars");
        list.replaceChildren();
        calls.replaceChildren();
        output.textContent = input.value = "";
        prompt.hidden = true;
        tabs.terminal.classList.remove("unread");
        panel.scrollIntoView({ block: "nearest" });
      }
      const ticket = ++sequence;
      busy = true;
      status.classList.remove("error");
      status.textContent = action === "inspect" ? "Обновление…" : "Выполняется…";
      syncControls();
      try {
        const extras = {};
        if (starting) {
          Object.assign(extras, await debugInput());
          if (ticket !== sequence) return;
          if (!override || rememberedInput !== extras.stdin) {
            data.value = extras.stdin || "";
            override = false;
          }
          rememberedInput = extras.stdin;
          extras.stdin = data.value;
          extras.code = cm.getValue();
        }
        if (action === "cursor") extras.line = cm.getCursor().line + 1;
        if (action === "input") extras.value = input.value;
        const points = snapshotPoints();
        let result = await post({
          action: starting ? "start" : action, session, ...extras, watches, points, collection, prepare: !!points.length,
        });
        if (result.status === "ready") {
          if (ticket !== sequence) return release(result.session);
          session = result.session;
          current = result;
          action = "continue";
          syncControls();
          result = await post({ action, session, watches, points });
        }
        if (ticket !== sequence) return release(result.session);
        session = result.session;
        busy = false;
        if (action === "input") input.value = "";
        display(result, action);
      } catch (error) {
        if (ticket !== sequence) return;
        busy = false;
        if (error.notStarted === true) {
          offerRetry(action, error.message, collection);
          return;
        }
        release(session);
        session = "";
        const detail = error.name === "TimeoutError" || error instanceof TypeError
          ? "Связь с отладчиком прервалась. Проверь подключение и перезапусти отладку."
          : error.message;
        display({ status: "error", line: error.line, detail }, action);
      } finally {
        // Disabling a clicked step button while waiting moves focus to the page.
        // Keep subsequent function keys in the debugger, without stealing focus from input().
        if (ticket === sequence && document.activeElement === document.body &&
            (shell.contains(restoreFocus) || restoreFocus?.matches(".dbg-expand, .dbg-back"))) {
          const focus = restoreFocus.disabled || !restoreFocus.getClientRects().length
            ? find(".dbg-back") || panel : restoreFocus;
          focus.focus({ preventScroll: true });
        }
      }
    }

    start.onclick = () => {
      if (panel.hidden || (!session && !busy)) execute("restart");
      else panel.scrollIntoView({ block: "nearest" });
    };
    document.addEventListener("keydown", event => {
      if (!shell.contains(event.target) && (panel.hidden || event.target !== document.body)) return;
      const key = (event.ctrlKey || event.metaKey ? "Ctrl+" : "") + (event.shiftKey ? "Shift+" : "")
        + (event.altKey ? "Alt+" : "") + event.key;
      const action = {
        "Ctrl+F8": "point", "Shift+F9": "restart", F8: "next", F7: "step", F9: "continue",
        "Shift+F8": "out", "Alt+F8": "watch", "Alt+F9": "cursor", "Ctrl+F2": "stop",
      }[key];
      if (!action || (panel.hidden && !["restart", "point"].includes(action))) return;
      event.preventDefault();
      event.stopPropagation();
      if (action === "point") togglePoint(cm.getCursor().line);
      else if (action === "watch") observeSelection();
      else if (!controls[action].disabled) execute(action);
    }, true);
    cm.on("changes", () => {
      if (!panel.hidden) cancel(true);
      snapshotPoints();
    });
    cm.on("optionChange", (_, option) => {
      if (option !== "readOnly") return;
      if (cm.getOption("readOnly")) cancel(true);
      syncControls();
    });
    document.getElementById("run")?.addEventListener("click", () => {
      if (!panel.hidden) cancel(true);
    }, true);
    window.addEventListener("pagehide", () => cancel(true));
    window.addEventListener("accountreset", () => {
      drafts.clear();
      points.clear();
      cm.clearGutter("debug-points");
      watches = [];
      data.value = watch.value = "";
      cancel(true);
    });
    syncControls();

    return {
      invalidateInput() {
        override = false;
        data.value = "";
        if (panel.hidden) return false;
        cancel(true);
        return true;
      },
      leaveDraft(key, reset) {
        cancel(true);
        if (key && !reset) {
          drafts.set(key, { points: snapshotPoints(), watches, code: cm.getValue() });
          if (drafts.size > 12) drafts.delete(drafts.keys().next().value);
        }
        points.clear();
        cm.clearGutter("debug-points");
        watches = [];
        override = false;
        data.value = watch.value = "";
      },
      enterDraft(key, reset) {
        const saved = drafts.get(key);
        drafts.delete(key);
        if (!reset && saved?.code === cm.getValue()) {
          watches = saved.watches;
          for (const point of saved.points) pin(point.line - 1, point.condition);
        }
      },
    };
  }
  return { install };
})();
