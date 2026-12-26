function renderProblemStatement(box, problem) {
  const text = problem.statement;
  const table = text.match(/^\|[^\n]+\|\n\|(?:---\|)+\n(?:\|[^\n]+\|(?:\n|$))+/m);
  if (!table) {
    box.textContent = text;
    return;
  }
  box.replaceChildren(document.createTextNode(text.slice(0, table.index).trimEnd()));
  const wrap = document.createElement("div");
  wrap.className = "statement-table";
  const grid = document.createElement("table");
  const machine = problem.tags.includes("turing");
  grid.setAttribute("aria-label", machine ? "Переходы машины Тьюринга" : "Фрагмент таблицы истинности");
  const head = grid.createTHead(), body = grid.createTBody();
  table[0].trim().split("\n").forEach((line, i) => {
    if (i === 1) return;
    const row = (i === 0 ? head : body).insertRow();
    line.slice(1, -1).split("|").forEach((value, j) => {
      const header = i === 0 || (machine && j === 0);
      const cell = document.createElement(header ? "th" : "td");
      if (header) cell.scope = i === 0 ? "col" : "row";
      cell.textContent = value.trim();
      if (!cell.textContent) cell.setAttribute("aria-label", "Неизвестно");
      row.append(cell);
    });
  });
  wrap.append(grid);
  box.append(wrap, document.createTextNode(text.slice(table.index + table[0].length).trimStart()));
}

function isProblemImage(file) {
  return /\.(png|jpe?g|gif|webp|svg)$/i.test(file.name);
}

function dataFilesFor(problem) {
  return (problem?.files || []).filter(file => !isProblemImage(file));
}

function problemFilesHtml(problem, { review = false } = {}) {
  const href = file => `/api/problems/${encodeURIComponent(problem.id)}/file/${encodeURIComponent(file.name)}`;
  const images = (problem.files || []).filter(isProblemImage);
  const dataFiles = dataFilesFor(problem);
  const parts = [];
  if (images.length) {
    parts.push(`<div class="file-images">${images.map(file =>
      `<a href="${href(file)}" target="_blank" rel="noopener"><img src="${href(file)}" alt="Рисунок к задаче"></a>`
    ).join("")}</div>`);
  }
  if (dataFiles.length) {
    const links = dataFiles.map(file => `<a href="${href(file)}">${escapeHtml(file.name)}</a>`).join(", ");
    if (review) parts.push(`Скачать ${links}`);
    else parts.push(dataFiles.length > 1
      ? `Файлы уже доступны программе. Скачать ${links}.`
      : `Приложен файл ${links}. Открой <code>open('${escapeHtml(dataFiles[0].name)}')</code>.`);
  } else if (images.length) {
    parts.push("Рисунок к задаче открывается по клику.");
  }
  return parts.join("");
}

function problemExamplesHtml(examples, { copy = false } = {}) {
  function column(label, example, index, part) {
    const title = "Скопировать " + label.toLowerCase();
    const button = copy ? `<button type="button" class="icon-btn" aria-label="${title}" title="${title}" data-copy-sample="${index}" data-part="${part}"><svg class="ui-icon" aria-hidden="true"><use href="/static/icons.svg#copy"/></svg></button>` : "";
    return `<div>
      <div class="example-tools"><strong>${label}</strong>${button}</div>
      <code>${escapeHtml(example[part])}</code>
    </div>`;
  }
  return (examples || []).map((example, index) => `
    <div class="example">
      ${column("Вход", example, index, "stdin")}
      ${column("Выход", example, index, "stdout")}
    </div>
  `).join("");
}

// Share only the public task ID, even from a teacher's private attempt.
function problemUrl(id) {
  const url = new URL("/", location.href);
  url.hash = id;
  return url.href;
}

async function copyClassroomText(button, value) {
  let copied = false;
  try {
    await navigator.clipboard.writeText(value);
    copied = true;
  } catch {
    // Plain HTTP on a classroom network can lack the Clipboard API.
    const temp = document.createElement("textarea");
    temp.className = "sr-only";
    temp.value = value;
    temp.readOnly = true;
    button.after(temp);
    temp.focus({ preventScroll: true });
    temp.select();
    try { copied = document.execCommand("copy"); } catch { /* use manual selection */ }
    temp.remove();
    button.focus({ preventScroll: true });
  }
  return copied;
}
