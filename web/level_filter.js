(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.levelFilterApi = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  const LEVELS = ["все", "старт", "средне", "сложно"];

  function levelHasTasks(problems, topic, level) {
    if (level === "все") return true;
    return (problems || []).some(function (item) {
      return (topic === "все" || item.topic === topic) && item.level === level;
    });
  }

  // A saved level that this topic does not contain falls back to «все».
  // The saved preference itself stays in localStorage for topics that do have it.
  function levelForTopic(problems, topic, savedLevel) {
    const saved = LEVELS.indexOf(savedLevel) >= 0 ? savedLevel : "все";
    return levelHasTasks(problems, topic, saved) ? saved : "все";
  }

  function emptyLevels(problems, topic) {
    return LEVELS.filter(function (level) {
      return level !== "все" && !levelHasTasks(problems, topic, level);
    });
  }

  return {
    LEVELS: LEVELS,
    levelHasTasks: levelHasTasks,
    levelForTopic: levelForTopic,
    emptyLevels: emptyLevels,
  };
});
