import { useCallback, useEffect, useState } from "react";
import { App as AntApp, Alert, Button, Card, Empty, Input, Popconfirm, Segmented, Select, Spin, Switch, Tag } from "antd";
import { ThunderboltOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { api } from "../../api/client.js";
import Grouped from "../../components/common/Grouped.jsx";

const hm = (v) => dayjs(v).format("HH:mm");

/* Распределение наблюдателей: поток = предмет + аудитория + время. Случайно или вручную. */
export default function ObserversPlan() {
  const { message } = AntApp.useApp();
  const [d, setD] = useState(null);
  const [date, setDate] = useState("");
  const [per, setPer] = useState(2);
  const [keep, setKeep] = useState(true);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => api("/admin/observer-plan/", { params: { date } }).then(setD).catch((e) => { message.error(e.message); setD({ observers: [], flows: [] }); }), [date, message]);
  useEffect(() => { load(); }, [load]);

  const auto = async () => {
    setBusy(true);
    try {
      const r = await api("/admin/observer-plan/auto/", { method: "POST", body: { date: date || undefined, per_flow: per, keep_manual: keep } });
      if (r.short.length) message.warning(`Распределено, но наблюдателей не хватило на ${r.short.length} поток(а): в это время они заняты в других аудиториях`, 8);
      else message.success("Наблюдатели распределены");
      load();
    } catch (e) { message.error(e.message); } finally { setBusy(false); }
  };
  const save = async (f, ids) => {
    try { await api(`/admin/observer-plan/flows/${f.id}/`, { method: "PUT", body: { observers: ids } }); message.success("Сохранено"); }
    catch (e) { message.error(e.message); }
    load();
  };

  if (!d) return <Spin />;
  const free = d.flows.filter((f) => !f.observers.length).length;
  return (
    <div className="space-y-3">
      <h1 className="text-xl font-semibold">Наблюдатели</h1>
      <Alert type="info" showIcon title="Поток — это экзамены одного предмета в одной аудитории и в одно время (несколько групп вместе). Наблюдателей назначают на поток целиком: случайно или вручную. Если на экзамен никого не назначено, его видят все наблюдатели." />
      <Card size="small">
        <div className="flex flex-wrap items-center gap-3">
          <Input type="date" style={{ width: 170 }} value={date} onChange={(e) => setDate(e.target.value)} />
          {date && <Button type="link" onClick={() => setDate("")}>Все предстоящие</Button>}
          <span>Наблюдателей на поток:</span>
          <Segmented value={per} onChange={setPer} options={[1, 2]} />
          <span className="flex items-center gap-2"><Switch checked={keep} onChange={setKeep} /> не менять назначенное вручную</span>
          <Popconfirm title={keep ? "Распределить случайно потоки без ручных назначений?" : "Перераспределить ВСЕ потоки, включая назначенные вручную?"} okText="Да" cancelText="Отмена" onConfirm={auto}>
            <Button type="primary" icon={<ThunderboltOutlined />} loading={busy} disabled={!d.flows.length}>Распределить случайно</Button>
          </Popconfirm>
        </div>
      </Card>
      <div className="flex flex-wrap gap-2">
        {d.observers.map((o) => <Tag key={o.id} color={o.flows ? "blue" : "default"}>{o.name}: потоков {o.flows}</Tag>)}
        {!d.observers.length && <Alert type="warning" showIcon title="Нет активных наблюдателей. Создайте их в разделе «Пользователи»." />}
      </div>
      {d.flows.length > 0 && <p className="text-sm text-gray-500">Потоков: {d.flows.length}{free ? `, без наблюдателей: ${free}` : ", у всех есть наблюдатели"}</p>}
      <Grouped rows={d.flows} openAll by={(f) => ({ key: dayjs(f.start_at).format("YYYY-MM-DD"), label: dayjs(f.start_at).format("DD.MM.YYYY") })}
        empty={<Empty description="Опубликованных экзаменов на выбранный период нет" />}>
        {(flows) => (
          <div className="grid gap-3 lg:grid-cols-2">
            {[...flows].sort((a, b) => a.start_at.localeCompare(b.start_at) || a.room.localeCompare(b.room)).map((f) => (
              <Card key={f.id} size="small" title={<span>{f.subject}</span>}
                extra={<span>{hm(f.start_at)}–{hm(f.end_at)} {f.room ? <Tag color="geekblue">{f.room}</Tag> : <Tag color="orange">аудитория не указана</Tag>}</span>}>
                <div className="mb-2 flex flex-wrap gap-1">{f.groups.map((g) => <Tag key={g}>{g}</Tag>)}</div>
                <div className="mb-2 text-xs text-gray-500">{f.exams.map((e) => `${e.title} (${e.teacher})`).join(" · ")}</div>
                <Select mode="multiple" className="w-full" placeholder="Наблюдатели не назначены" maxCount={5}
                  value={f.observers.map((o) => o.id)} onChange={(ids) => save(f, ids)}
                  options={d.observers.map((o) => ({ value: o.id, label: o.name }))} />
                {f.observers.some((o) => o.manual) && <div className="mt-1 text-xs text-gray-500">Назначено вручную — случайное распределение не изменит.</div>}
                {f.needs_room && <div className="mt-1 text-xs text-orange-600">Без аудитории такие экзамены в одно время считаются одним потоком только по предмету.</div>}
              </Card>
            ))}
          </div>
        )}
      </Grouped>
    </div>
  );
}
