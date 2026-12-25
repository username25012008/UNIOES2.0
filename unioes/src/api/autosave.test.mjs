// Запуск: node src/api/autosave.test.mjs
import assert from "node:assert/strict";
import { createAutosaver, localStore } from "./autosave.js";

const tick = (ms = 30) => new Promise((r) => setTimeout(r, ms));
const mem = () => { const m = new Map(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k), m }; };
const net = () => Object.assign(new Error("network"), {}); // без status = обрыв сети
const opts = { debounceMs: 1, retries: 1, backoffMs: 1, retryEveryMs: 20 };

// 1. Обрыв сети: ответ лежит на устройстве и уходит сам, когда связь вернулась
{
  const ls = mem(), store = localStore(7, ls), sent = [], states = [];
  let online = false;
  const a = createAutosaver({ ...opts, store, onStatus: (s) => states.push(s), send: async (b) => { if (!online) throw net(); sent.push(b); } });
  a.set(1, { selected: [2], text: "" }, { immediate: true });
  await tick(80);
  assert.equal(states.at(-1), "offline");
  assert.ok(ls.m.get("uniexam:pending:7"), "ответ сохранён на устройстве");
  online = true;
  await tick(80);
  assert.equal(sent.length, 1);
  assert.equal(states.at(-1), "saved");
  assert.equal(ls.m.get("uniexam:pending:7"), undefined, "после доставки копия стёрта");
  a.dispose();
}

// 2. Свет выключили: страница закрыта, потом открыта снова. Ответы подхватываются и доходят
{
  const ls = mem(), sent = [];
  const a1 = createAutosaver({ ...opts, store: localStore(8, ls), send: async () => { throw net(); } });
  a1.set(5, { selected: [1], text: "" }, { immediate: true });
  a1.set(6, { selected: [], text: "эссе" });
  await tick(50);
  a1.dispose(); // «питание отключено»
  const a2 = createAutosaver({ ...opts, store: localStore(8, ls), send: async (b) => { sent.push(b); } });
  const restored = a2.restore();
  assert.deepEqual(Object.keys(restored).sort(), ["5", "6"]);
  assert.equal(restored[6].text, "эссе");
  await tick(50);
  assert.deepEqual(sent.map((x) => x.question).sort(), [5, 6]);
  assert.equal(ls.m.get("uniexam:pending:8"), undefined);
  a2.dispose();
}

// 3. Новое значение во время обрыва не теряется и не затирается старым
{
  const sent = []; let online = false;
  const a = createAutosaver({ ...opts, send: async (b) => { if (!online) throw net(); sent.push(b); } });
  a.set(1, { selected: [0], text: "" }, { immediate: true });
  await tick(30);
  a.set(1, { selected: [1], text: "" }, { immediate: true });
  await tick(30);
  online = true;
  await tick(80);
  assert.equal(sent.at(-1).selected[0], 1);
  assert.ok(sent.at(-1).ts > 0);
  a.dispose();
}

// 4. Ответ отклонён сервером (4xx): не повторяем бесконечно, статус error, копия не копится
{
  let calls = 0; const states = [];
  const ls = mem();
  const a = createAutosaver({ ...opts, store: localStore(9, ls), onStatus: (s) => states.push(s), send: async () => { calls++; throw Object.assign(new Error("closed"), { status: 400 }); } });
  a.set(1, { selected: [1], text: "" }, { immediate: true });
  await tick(100);
  assert.equal(calls, 1);
  assert.equal(states.at(-1), "error");
  assert.equal(ls.m.get("uniexam:pending:9"), undefined);
  a.dispose();
}

// 5. flush при сдаче ждёт доставки; snapshot содержит всё
{
  const sent = [];
  const a = createAutosaver({ ...opts, send: async (b) => { await tick(5); sent.push(b); } });
  a.set(1, { selected: [1], text: "" }); a.set(2, { selected: [0], text: "" });
  await a.flush();
  assert.equal(sent.length, 2);
  assert.equal(a.snapshot().length, 2);
  a.dispose();
}

// 6. kick() отправляет сразу, не дожидаясь таймера
{
  let online = false; const sent = [];
  const a = createAutosaver({ ...opts, retryEveryMs: 60000, send: async (b) => { if (!online) throw net(); sent.push(b); } });
  a.set(3, { selected: [1], text: "" }, { immediate: true });
  await tick(50);
  online = true; a.kick();
  await tick(30);
  assert.equal(sent.length, 1);
  a.dispose();
}

// 7. Недоступный localStorage не ломает автосохранение
{
  const broken = { getItem() { throw new Error("denied"); }, setItem() { throw new Error("denied"); }, removeItem() { throw new Error("denied"); } };
  const sent = [];
  const a = createAutosaver({ ...opts, store: localStore(1, broken), send: async (b) => { sent.push(b); } });
  a.set(1, { selected: [1], text: "" }, { immediate: true });
  await tick(30);
  assert.equal(sent.length, 1);
  assert.deepEqual(a.restore(), {});
  a.dispose();
}
console.log("autosave: 7 сценариев OK");
