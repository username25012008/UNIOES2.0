import { useCallback, useEffect, useState } from "react";
import { App, Card, Input, Segmented, Select, Statistic, Table, Tabs, Tag } from "antd";
import { api } from "../../api/client.js";
import { fmtDate } from "../../components/common/constants.js";
import ProctorDetail, { ExtendForm } from "../../components/proctor/ProctorDetail.jsx";
import RollCall from "../../components/proctor/RollCall.jsx";

const RISK = { high: ["Высокий", "red"], medium: ["Средний", "orange"], low: ["Низкий", "green"] };
const FACE = { none: ["—", "default"], verified: ["Совпало (сервер)", "green"], client_ok: ["Совпало (только браузер)", "gold"], review: ["Не проверено", "orange"], failed: ["Не совпало", "red"] };
const REVIEW = { "": ["Не просмотрено", "default"], ok: ["Нарушений нет", "green"], suspicious: ["Подозрительно", "red"] };

function Attempts() {
  const { message } = App.useApp();
  const [rows, setRows] = useState(null);
  const [q, setQ] = useState("");
  const [mode, setMode] = useState("flagged");
  const [review, setReview] = useState();
  const [open, setOpen] = useState(null);

  const load = useCallback(() => {
    const params = { q, review, flagged: mode === "flagged" ? "1" : "" };
    api("/proctor/attempts/", { params }).then((d) => setRows(d.results)).catch((e) => { message.error(e.message); setRows([]); });
  }, [q, review, mode, message]);
  useEffect(() => { load(); }, [load]);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <Segmented value={mode} onChange={setMode} options={[{ value: "flagged", label: "Только с рисками" }, { value: "all", label: "Все попытки" }]} />
        <Input.Search allowClear placeholder="ФИО или логин" onSearch={setQ} style={{ width: 240 }} />
        <Select allowClear placeholder="Решение" value={review} onChange={setReview} style={{ width: 200 }}
          options={[{ value: "pending", label: "Не просмотрено" }, { value: "ok", label: "Нарушений нет" }, { value: "suspicious", label: "Подозрительно" }]} />
      </div>
      <Table rowKey="id" size="small" loading={!rows} dataSource={rows || []} scroll={{ x: 900 }}
        onRow={(r) => ({ onClick: () => setOpen(r.id), style: { cursor: "pointer" } })}
        columns={[
          { title: "Студент", render: (_, r) => <div>{r.student}<div className="text-xs text-gray-500">{r.login} · {r.group}</div></div> },
          { title: "Экзамен", dataIndex: "exam" },
          { title: "Начало", dataIndex: "started_at", render: fmtDate },
          { title: "Риск", dataIndex: "risk", render: (v) => <Tag color={RISK[v][1]}>{RISK[v][0]}</Tag> },
          { title: "Лицо", dataIndex: "face_status", render: (v) => <Tag color={FACE[v]?.[1]}>{FACE[v]?.[0] || v}</Tag> },
          { title: "Сигналы", dataIndex: "flags", render: (f) => f.length ? f.map((x) => <Tag key={x}>{x}</Tag>) : "—" },
          { title: "Снимков", dataIndex: "snapshots", width: 90 },
          { title: "Решение", dataIndex: "review", render: (v) => <Tag color={REVIEW[v][1]}>{REVIEW[v][0]}</Tag> },
        ]} />
      <ProctorDetail attemptId={open} onClose={() => { setOpen(null); load(); }} />
    </div>
  );
}

function Logins() {
  const { message } = App.useApp();
  const [rows, setRows] = useState(null);
  const [q, setQ] = useState("");
  const [ok, setOk] = useState();
  useEffect(() => {
    api("/proctor/logins/", { params: { q, ok } }).then((d) => setRows(d.results)).catch((e) => { message.error(e.message); setRows([]); });
  }, [q, ok, message]);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <Input.Search allowClear placeholder="Логин или ФИО" onSearch={setQ} style={{ width: 240 }} />
        <Select allowClear placeholder="Результат" value={ok} onChange={setOk} style={{ width: 180 }} options={[{ value: "1", label: "Успешные" }, { value: "0", label: "Неудачные" }]} />
      </div>
      <Table rowKey="id" size="small" loading={!rows} dataSource={rows || []} scroll={{ x: 700 }} columns={[
        { title: "Время", dataIndex: "created_at", render: fmtDate },
        { title: "Логин", render: (_, r) => <div>{r.login}<div className="text-xs text-gray-500">{r.name}</div></div> },
        { title: "Результат", dataIndex: "ok", render: (v) => <Tag color={v ? "green" : "red"}>{v ? "Вход" : "Ошибка"}</Tag> },
        { title: "IP", dataIndex: "ip" },
        { title: "Откуда", dataIndex: "geo", render: (v) => v || "—" },
        { title: "Браузер", dataIndex: "agent" },
      ]} />
    </div>
  );
}

function ExtendAll() {
  const [live, setLive] = useState([]);
  const [sel, setSel] = useState();
  const load = useCallback(() => api("/proctor/live-exams/").then(setLive).catch(() => setLive([])), []);
  useEffect(() => { load(); }, [load]);
  if (!live.length) return null;
  return (
    <Card size="small" title="Сбой в аудитории: продлить время всем">
      <div className="space-y-2">
        <Select placeholder="Экзамен, который сдают сейчас" value={sel} onChange={setSel} style={{ width: 360 }}
          options={live.map((x) => ({ value: x.id, label: `${x.title} (сдают: ${x.in_progress})` }))} />
        {sel && <ExtendForm url={`/proctor/exams/${sel}/extend/`} label="Продлить всем" onDone={load} />}
      </div>
    </Card>
  );
}

export default function Observer() {
  const [o, setO] = useState(null);
  useEffect(() => { api("/observer/overview/").then(setO).catch(() => setO(null)); }, []);
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Наблюдатель</h1>
      {o && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Card><Statistic title="Активных экзаменов" value={o.active_exams} /></Card>
          <Card><Statistic title="Сдают сейчас" value={o.in_progress} /></Card>
          <Card><Statistic title="Сдано работ" value={o.submitted} /></Card>
          <Card><Statistic title="Открытых апелляций" value={o.appeals_open} /></Card>
        </div>
      )}
      <ExtendAll />
      <Tabs items={[
        { key: "r", label: "Перекличка и коды", children: <RollCall /> },
        { key: "a", label: "Прокторинг", children: <Attempts /> },
        { key: "l", label: "Журнал входов", children: <Logins /> },
      ]} />
    </div>
  );
}
