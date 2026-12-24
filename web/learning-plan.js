/* Shared, deterministic learning routes. No network calls, grades or AI claims. */
(function (root) {
  "use strict";
  const levels = { "старт": 0, "средне": 1, "сложно": 2 };
  const difficulty = (item) => levels[item.level] ?? 1;
  const n = (value) => Math.max(0, Math.trunc(Number(value) || 0));
  const evidence = (cell) => {
    const attempts = n(cell?.attempts);
    const solved = Boolean(attempts && (cell?.solved === true || cell?.best_status === "ok"));
    return { attempts, solved, fails: solved ? 0 : attempts };
  };

  function build(catalog, progress = {}, options = {}) {
    const published = catalog.filter((item) => !item.archived && item.id && item.topic);
    const groups = new Map();
    for (const item of published) {
      if (!groups.has(item.topic)) groups.set(item.topic, { topic: item.topic, attempted: 0, solved: 0, stuck: 0, items: [] });
      const group = groups.get(item.topic), cell = evidence(progress[item.id]);
      group.items.push({ item, cell });
      if (cell.attempts) group.attempted++;
      if (cell.solved) group.solved++;
      if (cell.fails >= 2) group.stuck++;
    }
    const observed = [...groups.values()].filter((g) => g.attempted);
    const difficulties = observed
      .filter((g) => g.attempted > g.solved)
      .sort((a, b) => b.stuck - a.stuck ||
        (b.attempted - b.solved) - (a.attempted - a.solved) ||
        (a.solved / a.attempted) - (b.solved / b.attempted) ||
        a.topic.localeCompare(b.topic, "ru"));
    const unfinished = (g) => g?.items.some(({ cell }) => !cell.solved);
    const preferred = groups.get(options.preferredTopic);
    const target = difficulties[0] || (unfinished(preferred) && preferred) ||
      observed.find(unfinished) || [...groups.values()].find(unfinished);
    const topics = observed.map(({ topic, attempted, solved, stuck }) => ({ topic, attempted, solved, stuck }));
    const result = { focus: target?.topic || "", topics, steps: [], confidence: "Наблюдения по сдачам, не оценка знаний." };
    if (!target) {
      result.reason = published.length ? "Все опубликованные задачи сданы." : "Каталог пока пуст.";
      return result;
    }
    const next = target.items.filter(({ cell }) => !cell.solved);
    const unsolvedAttempts = next.filter(({ cell }) => cell.attempts);
    const retry = unsolvedAttempts.sort((a, b) => b.cell.fails - a.cell.fails || difficulty(a.item) - difficulty(b.item))[0];
    const fresh = next.filter(({ cell }) => !cell.attempts).sort((a, b) => difficulty(a.item) - difficulty(b.item));
    const used = new Set();
    function add(entry, kind, reason) {
      if (!entry || used.has(entry.item.id) || result.steps.length >= 3) return;
      used.add(entry.item.id);
      const { id, title, topic, level } = entry.item;
      result.steps.push({ id, title, topic, level, kind, reason });
    }
    if (retry && retry.cell.fails >= 2) {
      const simpler = fresh.find((e) => difficulty(e.item) <= difficulty(retry.item));
      add(simpler, "warmup", "Разминка по той же теме: отработай базовый приём.");
      add(retry, "retry", "Вернись к задаче после разбора ошибки с @ans или преподавателем.");
    } else if (retry) {
      add(retry, "retry", "Есть незавершённая попытка — проверь свой подход ещё раз.");
    }
    for (const entry of fresh) add(entry, "practice", "Новая задача по выбранной теме.");
    for (const entry of unsolvedAttempts) add(entry, "retry", "Закрепи материал на незавершённой задаче.");
    if (!result.steps.length) {
      for (const group of groups.values()) {
        for (const entry of group.items) {
          if (!entry.cell.solved) add(entry, "practice", "Попробуй новую тему.");
        }
      }
    }
    result.reason = target.attempted
      ? `По теме «${target.topic}»: сдано ${target.solved} из ${target.attempted} начатых.`
      : "Пока нет попыток по этой теме. Начни с диагностики на простых задачах.";
    return result;
  }

  // Local teacher-only display names are never placed in the export. Aliases
  // are scoped to this report snapshot; no stable student identifiers or code.
  function teacherRows(catalog, students, aliases = new Map()) {
    return students.map((student) => {
      const key = student.id ? `id:${student.id}` : `name:${student.name}`;
      if (!aliases.has(key)) aliases.set(key, `Ученик ${aliases.size + 1}`);
      return {
      alias: aliases.get(key),
      name: student.name,
      plan: build(catalog, student.problems || {}),
      };
    });
  }

  function report(rows) {
    return {
      format: "informatics-checker-mentor-report",
      version: 1,
      exported_at: new Date().toISOString(),
      scope: "Все время: только опубликованные задачи и наблюдения по сдачам.",
      caution: "Псевдонимы относятся только к текущей сессии учителя. Сдача не доказывает самостоятельное владение темой. Не выводить оценку, диагноз или личные характеристики.",
      students: rows.map(({ alias, plan }) => ({
        alias,
        focus: plan.focus,
        evidence: plan.topics.map(({ topic, attempted, solved, stuck }) => ({ topic, attempted, solved, stuck })),
        next_tasks: plan.steps.map(({ id, topic, level, kind, reason }) => ({ id, topic, level, kind, reason })),
      })),
    };
  }
  const api = { build, teacherRows, report };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.CheckerLearningPlan = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
