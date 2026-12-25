import { useEffect, useState } from "react";
import { Alert, App, Button, Descriptions, Drawer, Empty, Image, Input, InputNumber, Radio, Skeleton, Table, Tag, Timeline } from "antd";
import { api, fetchBlob } from "../../api/client.js";
import { fmtDate } from "../common/constants.js";

const EV = {
  tab_hidden: "Ушёл со вкладки", window_blur: "Окно потеряло фокус", fullscreen_exit: "Вышел из полноэкранного режима",
  copy_attempt: "Попытка копирования", paste_attempt: "Попытка вставки", print_attempt: "Попытка печати",
  devtools_key: "Клавиши инструментов разработчика", context_menu: "Контекстное меню", camera_off: "Камера отключена",
  ip_changed: "Сменился IP-адрес", device_changed: "Сменилось устройство", no_face: "Нет лица в кадре",
  multiple_faces: "Несколько лиц в кадре", face_mismatch: "Лицо не совпало с эталоном", proctor_gap: "Снимки перестали приходить",
  late_sync: "Ответы дошли после сбоя связи", time_extended: "Наблюдатель продлил время",
};

function Snap({ s }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    let u = "";
    fetchBlob(`/proctor/snapshots/${s.id}/image/`).then((b) => { u = URL.createObjectURL(b); setUrl(u); }).catch(() => {});
    return () => u && URL.revokeObjectURL(u);
  }, [s.id]);
  const bad = s.matched === false || s.faces > 1 || s.faces === 0;
  return (
    <div className={`w-32 rounded border p-1 ${bad ? "border-red-400" : "border-gray-200"}`}>
      {url ? <Image src={url} width="100%" /> : <Skeleton.Image active style={{ width: 120, height: 90 }} />}
      <div className="mt-1 text-xs">{new Date(s.created_at).toLocaleTimeString("ru-RU")}{s.kind === "face_check" ? " · вход" : ""}</div>
      <div className="flex flex-wrap gap-1">
        {s.matched === true && <Tag color="green" className="m-0">совпало</Tag>}
        {s.matched === false && <Tag color="red" className="m-0">не совпало</Tag>}
        {s.matched !== null && <Tag className="m-0">{s.source === "server" ? "сервер" : "браузер"}</Tag>}
        {s.faces !== null && s.faces !== 1 && <Tag color="orange" className="m-0">лиц: {s.faces}</Tag>}
      </div>
    </div>
  );
}

// Продление времени при сбое света/связи: минуты и причина (причина попадает в журнал аудита)
export function ExtendForm({ url, onDone, label = "Продлить время" }) {
  const { message } = App.useApp();
  const [minutes, setMinutes] = useState(10);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try {
      const r = await api(url, { method: "POST", body: { minutes, reason } });
      message.success(r.extended !== undefined ? `Продлено попыток: ${r.extended}` : `Продлено на ${minutes} мин`);
      setReason(""); onDone?.(r);
    } catch (e) { message.error(e.message); } finally { setBusy(false); }
  };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <InputNumber min={1} max={60} value={minutes} onChange={(v) => setMinutes(v || 1)} addonAfter="мин" style={{ width: 120 }} />
      <Input style={{ width: 260 }} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Причина (например: отключение света)" />
      <Button type="primary" loading={busy} disabled={reason.trim().length < 3} onClick={go}>{label}</Button>
    </div>
  );
}

export default function ProctorDetail({ attemptId, onClose }) {
  const { message } = App.useApp();
  const [d, setD] = useState(null);
  const [decision, setDecision] = useState("");
  const [note, setNote] = useState("");
  useEffect(() => {
    if (!attemptId) return undefined;
    let alive = true;
    api(`/proctor/attempts/${attemptId}/`).then((x) => { if (!alive) return; setD(x); setDecision(x.review.decision); setNote(x.review.note); })
      .catch((e) => message.error(e.message));
    return () => { alive = false; setD(null); };
  }, [attemptId, message]);

  const save = async () => {
    try { await api(`/proctor/attempts/${attemptId}/review/`, { method: "POST", body: { decision, note } }); message.success("Решение сохранено"); }
    catch (e) { message.error(e.message); }
  };

  return (
    <Drawer open={!!attemptId} onClose={onClose} size="large" title={d ? `${d.student.name} · ${d.exam.title}` : "Загрузка…"} destroyOnHidden>
      {!d ? <Skeleton active /> : (
        <div className="space-y-4">
          <Descriptions size="small" column={2} items={[
            { key: "l", label: "Логин", children: d.student.login }, { key: "g", label: "Группа", children: d.student.group },
            { key: "s", label: "Начало", children: fmtDate(d.started_at) }, { key: "e", label: "Сдано", children: d.submitted_at ? fmtDate(d.submitted_at) : "—" },
          ]} />
          {!d.server_face_check && d.settings.face_verify !== "off" &&
            <Alert type="warning" showIcon title="Серверная сверка лиц не включена: «совпало» означает только слова браузера студента. Смотрите снимки сами." />}
          {d.flags.length ? <div className="flex flex-wrap gap-1">{d.flags.map((f) => <Tag key={f} color="red">{f}</Tag>)}</div> : <Tag color="green">Сигналов нет</Tag>}

          {d.status === "in_progress" && (
            <section><h3 className="mb-2 font-medium">Сбой света или связи</h3>
              <ExtendForm url={`/proctor/attempts/${attemptId}/extend/`} />
              <div className="mt-1 text-xs text-gray-500">До 60 минут за раз, не больше 180 на попытку. Решение записывается в журнал.</div>
            </section>
          )}

          <section><h3 className="mb-2 font-medium">Снимки ({d.snapshots.length})</h3>
            {d.snapshots.length ? <div className="flex flex-wrap gap-2">{d.snapshots.map((s) => <Snap key={s.id} s={s} />)}</div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Снимков нет" />}
          </section>

          {!!d.gaps.length && <Alert type="error" showIcon title="Периоды без снимков (камера выключена или подменён скрипт)"
            description={d.gaps.map((g) => `${new Date(g.from).toLocaleTimeString("ru-RU")} → ${new Date(g.to).toLocaleTimeString("ru-RU")} (${Math.round(g.seconds / 60)} мин)`).join("; ")} />}

          <section><h3 className="mb-2 font-medium">Откуда и с чего</h3>
            <Table size="small" pagination={false} rowKey={(r) => r.created_at + r.kind} dataSource={d.clients} columns={[
              { title: "Когда", dataIndex: "created_at", render: fmtDate },
              { title: "Тип", dataIndex: "kind", render: (v) => ({ start: "старт", resume: "возврат", change: "смена IP" })[v] },
              { title: "IP", dataIndex: "ip", render: (v, r) => <>{v}{r.geo ? ` · ${r.geo}` : ""}</> },
              { title: "Браузер", dataIndex: "agent" },
              { title: "Устройство", dataIndex: "meta", render: (m) => [m.platform, m.screen, m.tz, m.webdriver ? "webdriver!" : ""].filter(Boolean).join(" · ") },
            ]} />
            {!!d.shared_ip.length && <Alert className="mt-2" type="warning" showIcon title="Тот же IP у других студентов этого экзамена"
              description={d.shared_ip.map((x) => `${x.name} (${x.login})`).join(", ")} />}
          </section>

          <section><h3 className="mb-2 font-medium">События</h3>
            {d.events.length ? <Timeline items={d.events.map((e) => ({ color: e.server ? "red" : "blue", children: <>{new Date(e.created_at).toLocaleTimeString("ru-RU")} — {EV[e.kind] || e.kind}{e.server && <Tag className="ml-2">зафиксировал сервер</Tag>}</> }))} /> : <span className="text-gray-500">Событий нет</span>}
          </section>

          <section><h3 className="mb-2 font-medium">Решение проверяющего</h3>
            <Radio.Group value={decision} onChange={(e) => setDecision(e.target.value)} optionType="button"
              options={[{ value: "", label: "Не просмотрено" }, { value: "ok", label: "Нарушений нет" }, { value: "suspicious", label: "Подозрительно" }]} />
            <Input.TextArea className="mt-2" rows={3} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Заметка (видна наблюдателям и администратору)" />
            <Button className="mt-2" type="primary" onClick={save}>Сохранить</Button>
            {d.review.by && <div className="mt-1 text-xs text-gray-500">Последнее решение: {d.review.by}</div>}
          </section>
        </div>
      )}
    </Drawer>
  );
}
