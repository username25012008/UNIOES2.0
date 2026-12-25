// Автосохранение ответов, которое переживает обрыв связи и отключение света.
//  • debounce, один запрос на вопрос за раз, метка времени ts (сервер не принимает более старую, порядок доставки не важен);
//  • неотправленные ответы лежат в store (localStorage) и отправляются заново после обрыва сети, перезагрузки страницы
//    или включения компьютера: restore() подхватывает их при открытии экзамена;
//  • при сетевой ошибке повтор каждые retryEveryMs, пока связь не вернётся (и сразу по событию «online», см. kick()).
// Статусы: saved | saving | offline (нет связи, ответы на устройстве) | error (сервер отклонил ответ).
export function createAutosaver({
  send, onStatus = () => {}, store = null, debounceMs = 600, retries = 2, backoffMs = 800, retryEveryMs = 5000, clock = Date.now,
}) {
  let dead = false;
  const state = new Map(); // questionId -> { value, ts, timer, retryTimer, running, dirty, offline, rejected }

  const persist = () => {
    if (!store || dead) return;
    const pending = {};
    for (const [qid, s] of state) if (s.value && (s.dirty || s.running || s.offline)) pending[qid] = { value: s.value, ts: s.ts };
    try { store.write(pending); } catch { /* хранилище недоступно: работаем только в памяти */ }
  };

  const status = () => {
    const all = [...state.values()];
    onStatus(all.some((s) => s.offline) ? "offline" : all.some((s) => s.rejected) ? "error"
      : all.some((s) => s.dirty || s.running) ? "saving" : "saved");
  };

  async function run(qid) {
    const s = state.get(qid);
    if (dead || !s || s.running) return;
    clearTimeout(s.retryTimer);
    s.running = true;
    try {
      while (s.dirty) {
        const { value, ts } = s;
        s.dirty = false;
        let ok = false, net = false;
        for (let k = 0; k <= retries && !ok; k++) {
          try {
            await send({ question: qid, ...value, ts });
            ok = true;
          } catch (e) {
            net = !(e?.status >= 400 && e?.status < 500 && e.status !== 429); // сеть/5xx — можно повторить
            if (!net) break;
            await new Promise((r) => setTimeout(r, backoffMs * 2 ** k));
          }
        }
        s.rejected = !ok && !net;
        s.offline = !ok && net;
        if (!ok && net && ts === s.ts) s.dirty = true;  // оставляем в очереди; новое значение (ts больше) уже dirty
        if (!ok) break;
      }
    } finally {
      s.running = false;
      if (s.offline && !dead) { // сеть не вернулась: пробуем снова позже
        s.retryTimer = setTimeout(() => run(qid), retryEveryMs);
      }
      persist();
      status();
    }
  }

  const put = (qid, value, ts, immediate) => {
    const s = state.get(qid) || {};
    s.value = value; s.ts = ts; s.dirty = true; s.rejected = false;
    state.set(qid, s);
    clearTimeout(s.timer);
    s.timer = setTimeout(() => run(qid), immediate ? 0 : debounceMs);
    persist();
    status();
  };

  return {
    // монотонный ts: даже в одну миллисекунду значения различаются
    set(qid, value, { immediate = false } = {}) {
      put(qid, value, Math.max(clock(), (state.get(qid)?.ts || 0) + 1), immediate);
    },
    // Подхватить ответы, не дошедшие до сервера в прошлый раз. Возвращает {qid: value} для показа в форме.
    restore() {
      let saved;
      try { saved = store?.read() || {}; } catch { saved = {}; }
      const out = {};
      for (const [qid, e] of Object.entries(saved)) {
        const id = Number(qid);
        if (!e?.value || state.has(id)) continue;
        put(id, e.value, e.ts || clock(), true);
        out[id] = e.value;
      }
      return out;
    },
    // Связь могла вернуться: отправить всё накопленное немедленно
    kick() {
      for (const [qid, s] of state) if (s.dirty && !s.running) { clearTimeout(s.retryTimer); run(qid); }
    },
    // дождаться отправки всего, что накоплено (перед сдачей)
    async flush() {
      await Promise.all([...state.entries()].map(async ([qid, s]) => {
        clearTimeout(s.timer);
        if (s.dirty) await run(qid);
        while (s.running) await new Promise((r) => setTimeout(r, 20));
      }));
      status();
    },
    // все ответы одним списком — уходит вместе со сдачей как страховка
    snapshot() {
      return [...state.entries()].filter(([, s]) => s.value).map(([qid, s]) => ({ question: qid, ...s.value, ts: s.ts }));
    },
    // после успешной сдачи локальную копию можно стереть
    clearStore() { try { store?.write({}); } catch { /* ничего */ } },
    pending: () => [...state.values()].some((s) => s.dirty || s.running),
    dispose: () => { dead = true; state.forEach((s) => { clearTimeout(s.timer); clearTimeout(s.retryTimer); }); },
  };
}

// Хранилище в localStorage на одну попытку; любые ошибки доступа (приватный режим и т.п.) гасятся
export function localStore(attemptId, ls = typeof localStorage !== "undefined" ? localStorage : null) {
  const key = `uniexam:pending:${attemptId}`;
  return {
    read: () => { try { return JSON.parse(ls.getItem(key) || "{}"); } catch { return {}; } },
    write: (map) => {
      try { if (Object.keys(map).length) ls.setItem(key, JSON.stringify(map)); else ls.removeItem(key); } catch { /* ничего */ }
    },
  };
}
