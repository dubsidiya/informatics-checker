// Look up numbers and titles immediately. Only fetch public statements for
// free text, once per page. Search terms never leave the browser.
function catalogSearch(refresh) {
  let index = null;
  let loading = null;
  let failed = false;
  const normalize = value => value.toLowerCase().replaceAll("ё", "е").replace(/\s+/g, " ").trim();

  function parse(text) {
    const query = normalize(text);
    const number = query.match(/^(?:(?:егэ|ege)\s*)?(?:№|#)?\s*(\d{1,2})(?:(?:\s*[.,–—-]\s*|\s+)(\d+))?$/);
    const words = query.split(" ");
    return { query, number, words, full: !number && query.length >= 3 && !query.startsWith("ege") };
  }

  async function load() {
    try {
      const response = await fetch("/api/problems?index=1", { signal: window.AbortSignal?.timeout?.(8000) });
      if (!response.ok) throw Error();
      const data = await response.json();
      if (!data || Array.isArray(data) || typeof data !== "object") throw Error();
      const entries = new Map();
      for (const [id, text] of Object.entries(data)) {
        const original = text.replace(/\s+/g, " ").trim();
        entries.set(id, { original, folded: normalize(original) });
      }
      index = entries;
    } catch {
      failed = true;
    } finally {
      loading = null;
      refresh();
    }
  }

  function search(items, text) {
    const { query, number, words, full } = parse(text);
    const snippets = new Map();
    if (!query) return { items, snippets };
    if (number) {
      const n = Number(number[1]);
      const id = number[2] && `ege${n}-${number[2]}`;
      const matches = items.filter(item => item.exam_number === n && (!id ||
        item.id === id || item.aliases?.includes(id) || item.title.includes(`${n}.${number[2]} `)));
      return { items: matches, snippets };
    }
    const exact = [], titles = [], matches = [];
    for (const item of items) {
      if (item.id === query || item.aliases?.includes(query)) {
        exact.push(item);
        continue;
      }
      const title = normalize(item.title + " " + item.topic + " " + item.id);
      if (title.includes(query) || words.every(word => title.includes(word))) {
        titles.push(item);
        continue;
      }
      const entry = full && index?.get(item.id);
      if (!entry || !words.every(word => title.includes(word) || entry.folded.includes(word))) continue;
      const word = words.find(token => !title.includes(token));
      const pos = entry.folded.indexOf(word);
      const start = Math.max(0, pos - 22);
      const end = pos + word.length + 36;
      const fragment = entry.original;
      snippets.set(item.id, [
        (start ? "…" : "") + fragment.slice(start, pos), fragment.slice(pos, pos + word.length),
        fragment.slice(pos + word.length, end) + (fragment.length > end ? "…" : ""),
      ]);
      matches.push(item);
    }
    return { items: [...exact, ...titles, ...matches], snippets };
  }
  return {
    parse, search,
    prepare(text) {
      if (parse(text).full && !index && !loading) {
        failed = false;
        loading = load();
      }
    },
    status(text) {
      if (!parse(text).full) return "";
      if (loading) return "Ищу в условиях…";
      return failed ? "Нет связи с банком. Поиск по названиям и номерам доступен." : "";
    },
    ready: () => loading,
  };
}
