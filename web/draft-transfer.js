// The HTTP page has no opener and never receives credentials or a name.
// A short-lived HTTPS relay connects it to the initiating profile tab.
// No drafts, account identifiers or session tokens go in URLs or requests.
(() => {
  const secure = "https://77.90.25.82";
  const legacy = "http://77.90.25.82";
  const path = "/static/draft-transfer.html";
  const match = /^#(receive-)?([a-f0-9]{32})$/.exec(location.hash);
  if (!match || location.pathname !== path || window.top !== window) return;
  const [, receive, id] = match;
  const message = document.getElementById("message");
  const button = document.getElementById("action");
  const completed = "Вернись в «Мой кабинет» и проверь результат поиска. Эту вкладку можно закрыть.";

  if (location.origin === secure && !receive) {
    // Some browsers go straight to HTTPS before requesting the old page.
    message.textContent = "Браузер сразу открыл HTTPS. Скопируй адрес старой страницы и вставь его в адресную строку этой вкладки. Если снова видишь этот текст, используй файл прогресса.";
    button.hidden = false;
    button.textContent = "Скопировать адрес";
    button.onclick = async () => {
      try {
        await navigator.clipboard.writeText(legacy + path + "#" + id);
        button.textContent = "Адрес скопирован";
      } catch {
        message.textContent = "Копирование недоступно. Вернись в кабинет и выбери файл прогресса.";
      }
    };
  } else if (location.origin === legacy && !receive && !window.opener) {
    let relay;
    message.textContent = "Найди черновики своего аккаунта в этом браузере. Старые записи останутся на месте.";
    button.hidden = false;
    button.onclick = () => {
      relay = window.open(secure + path + "#receive-" + id, "_blank");
      if (!relay) message.textContent = "Новая вкладка не открылась. Вернись в кабинет и выбери файл прогресса.";
    };
    window.addEventListener("message", event => {
      if (!relay || event.source !== relay || event.origin !== secure || event.data?.id !== id) return;
      if (event.data.done) {
        relay = null;
        message.textContent = completed;
        button.hidden = true;
        window.close();
        return;
      }
      const selector = event.data.selector;
      if (typeof selector !== "string" || !/^[0-9a-f]{16}$/.test(selector)) return;
      try {
        const drafts = [];
        let owner;
        for (const key of Object.keys(localStorage)) {
          const parts = /^student:([a-f0-9]{32}|legacy-[a-f0-9]{40}):(playground|(?:practice|exam:[1-9]\d{0,15}):draft:[a-zA-Z0-9_-]{1,128})$/.exec(key);
          if (!parts || !parts[1].endsWith(selector)) continue;
          if (owner && owner !== parts[1]) throw Error("Ambiguous account");
          owner = parts[1];
          const code = localStorage.getItem(key);
          if (code !== null) drafts.push([parts[2], code]);
        }
        relay.postMessage({ id, result: owner ? { owner, drafts } : { empty: true } }, secure);
      } catch {
        relay.postMessage({ id, result: { error: true } }, secure);
      }
    });
  } else if (location.origin === secure && receive && window.opener) {
    const source = window.opener;
    window.opener = null;
    const channel = new BroadcastChannel("checker-transfer-" + id);
    message.textContent = "Ищу черновики. Оставь кабинет открытым.";
    const timer = setTimeout(() => {
      channel.close();
      message.textContent = "Нет связи с кабинетом. Вернись в него и начни поиск ещё раз.";
    }, 30000);
    window.addEventListener("message", event => {
      if (event.origin === legacy && event.source === source && event.data?.id === id && event.data.result) {
        channel.postMessage(event.data.result);
      }
    });
    channel.onmessage = ({ data }) => {
      if (data?.selector) source.postMessage({ id, selector: data.selector }, legacy);
      if (data === "received") {
        clearTimeout(timer);
        channel.close();
        source.postMessage({ id, done: true }, legacy);
        message.textContent = completed;
        window.close();
      }
    };
    channel.postMessage("ready");
  }
})();
