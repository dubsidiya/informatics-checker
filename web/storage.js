// A classroom browser can forbid access entirely, or allow reads but reject
// writes. Keep failed edits in this tab, ahead of any older on-disk value.
function pageStorage(name) {
  const pending = new Map();
  function write(key, value) {
    try {
      if (value === null) window[name].removeItem(key);
      else window[name].setItem(key, value);
      pending.delete(key);
      return true;
    } catch {
      pending.set(key, value);
      return false;
    }
  }
  return {
    getItem(key) {
      if (pending.has(key)) return pending.get(key);
      try { return window[name].getItem(key); } catch { return null; }
    },
    setItem: (key, value) => write(key, String(value)),
    removeItem: key => write(key, null),
  };
}

const localCache = pageStorage("localStorage");
const sessionCache = pageStorage("sessionStorage");
