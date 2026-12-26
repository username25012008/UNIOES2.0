import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { App, Button, Card, Dropdown, Empty, Form, Input, Modal, Popconfirm, Select, Space, Table, Tag, Upload } from "antd";
import { ArrowLeftOutlined, DeleteOutlined, DownloadOutlined, EditOutlined, PlusOutlined, UploadOutlined } from "@ant-design/icons";
import { api, downloadFile, uploadFile } from "../../api/client.js";
import RichText from "../../components/common/RichText.jsx";
import QuestionFormModal from "../../components/bank/QuestionFormModal.jsx";
import { DIFFICULTY, QUESTION_TYPE } from "../../components/common/constants.js";
import Grouped from "../../components/common/Grouped.jsx";

// Список баз вопросов преподавателя
export function BankList() {
  const { message } = App.useApp();
  const nav = useNavigate();
  const [rows, setRows] = useState(null);
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm();
  const load = useCallback(() => api("/banks/").then(setRows).catch((e) => { message.error(e.message); setRows([]); }), [message]);
  useEffect(() => { load(); }, [load]);
  const create = async (v) => {
    try { const b = await api("/banks/", { method: "POST", body: v }); setOpen(false); form.resetFields(); nav(`/teacher/bank/${b.id}`); }
    catch (e) { message.error(e.message); }
  };
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-xl font-semibold">База вопросов</h1>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setOpen(true)}>Новая база</Button>
      </div>
      <p className="text-gray-500">В базе может быть сколько угодно вопросов: лимит баллов экзамена здесь не действует. Экзамен собирается из базы кнопкой «Собрать из базы» на странице вопросов экзамена.</p>
      <Grouped rows={rows || []} by={(r) => r.subject || "Без предмета"} openAll empty={<Empty description={rows ? "Баз пока нет" : "Загрузка…"} />}>{(data) => <Table rowKey="id" size="small" pagination={false} dataSource={data} scroll={{ x: true }}
        onRow={(r) => ({ onClick: () => nav(`/teacher/bank/${r.id}`), style: { cursor: "pointer" } })} columns={[
          { title: "Название", dataIndex: "title" },
          { title: "Всего", dataIndex: "total" },
          { title: "По сложности", render: (_, r) => Object.entries(DIFFICULTY).map(([k, d]) => <Tag key={k} color={d.color}>{d.label}: {r.counts[k]}</Tag>) },
        ]} />}</Grouped>
      <Modal open={open} title="Новая база вопросов" onCancel={() => setOpen(false)} onOk={() => form.submit()} okText="Создать" cancelText="Отмена" destroyOnHidden forceRender>
        <Form form={form} layout="vertical" onFinish={create}>
          <Form.Item name="title" label="Название" rules={[{ required: true, message: "Введите название" }]}><Input maxLength={150} /></Form.Item>
          <Form.Item name="subject" label="Предмет"><Input maxLength={150} /></Form.Item>
        </Form>
      </Modal>
    </div>
  );
}

// Одна база: вопросы, шаблон файла, загрузка из Excel/JSON
export function BankDetail() {
  const { id } = useParams();
  const nav = useNavigate();
  const { message, modal } = App.useApp();
  const [bank, setBank] = useState(null);
  const [data, setData] = useState({ count: 0, results: [] });
  const [page, setPage] = useState({ current: 1, size: 20 });
  const [flt, setFlt] = useState({ difficulty: undefined, type: undefined, search: "" });
  const [editing, setEditing] = useState(null); // null | "new" | question
  const [importing, setImporting] = useState(false);
  const [loading, setLoading] = useState(true);
  const { current, size } = page;

  const loadBank = useCallback(() => api(`/banks/${id}/`).then(setBank).catch((e) => message.error(e.message)), [id, message]);
  const loadQs = useCallback(() => api(`/banks/${id}/questions/`, { params: { ...flt, limit: size, offset: (current - 1) * size } })
    .then(setData).catch((e) => message.error(e.message)).finally(() => setLoading(false)), [id, flt, current, size, message]);
  useEffect(() => { loadBank(); }, [loadBank]);
  useEffect(() => { loadQs(); }, [loadQs]);
  const refresh = () => { loadBank(); loadQs(); };
  const setFilter = (patch) => { setLoading(true); setPage((p) => ({ ...p, current: 1 })); setFlt((f) => ({ ...f, ...patch })); };

  const save = async (body) => {
    try {
      if (editing === "new") await api(`/banks/${id}/questions/`, { method: "POST", body });
      else await api(`/banks/${id}/questions/${editing.id}/`, { method: "PATCH", body });
      message.success("Вопрос сохранён"); setEditing(null); refresh();
    } catch (e) { message.error(e.message); }
  };
  const remove = async (qid) => {
    try { await api(`/banks/${id}/questions/${qid}/`, { method: "DELETE" }); refresh(); } catch (e) { message.error(e.message); }
  };
  const importFile = async (file) => {
    setImporting(true);
    try {
      const r = await uploadFile(`/banks/${id}/import/`, file);
      message.success(`Загружено вопросов: ${r.imported}`);
      if (r.warnings?.length) modal.warning({ title: `Предупреждений: ${r.warnings_total}`, width: 640, content: <ul className="m-0 max-h-72 overflow-auto pl-4">{r.warnings.map((w) => <li key={w}>{w}</li>)}</ul> });
      refresh();
    } catch (e) {
      if (e.data?.problems) modal.error({ title: e.data.detail, width: 620, content: <ul className="m-0 max-h-72 overflow-auto pl-4">{e.data.problems.map((p) => <li key={p}>{p}</li>)}</ul> });
      else message.error(e.message);
    } finally { setImporting(false); }
    return false;
  };
  const delBank = async () => {
    try { await api(`/banks/${id}/`, { method: "DELETE" }); nav("/teacher/bank"); } catch (e) { message.error(e.message); }
  };

  return (
    <div className="space-y-3">
      <Button type="text" icon={<ArrowLeftOutlined />} onClick={() => nav("/teacher/bank")}>Все базы</Button>
      {bank && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div><h1 className="text-xl font-semibold">{bank.title}</h1><div className="text-gray-500">{bank.subject || "Предмет не указан"} · вопросов: {bank.total}</div></div>
          <Popconfirm title="Удалить базу? Экзамены, уже собранные из неё, не изменятся" onConfirm={delBank} okText="Удалить" cancelText="Нет"><Button danger>Удалить базу</Button></Popconfirm>
        </div>
      )}
      <Card variant="borderless" title="Вопросы" extra={
        <Space wrap>
          <Dropdown menu={{ items: [{ key: "xlsx", label: "Шаблон Excel (.xlsx)" }, { key: "json", label: "Шаблон JSON" }],
            onClick: ({ key }) => downloadFile(`/banks/template/?type=${key}`, `questions_template.${key}`).catch((e) => message.error(e.message)) }}>
            <Button icon={<DownloadOutlined />}>Шаблон файла</Button>
          </Dropdown>
          <Upload accept=".xlsx,.json" showUploadList={false} beforeUpload={importFile}><Button icon={<UploadOutlined />} loading={importing}>Загрузить из Excel / JSON</Button></Upload>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing("new")}>Добавить вопрос</Button>
        </Space>}>
        <div className="mb-3 flex flex-wrap gap-2">
          <Select allowClear placeholder="Сложность" style={{ width: 160 }} value={flt.difficulty} onChange={(v) => setFilter({ difficulty: v })}
            options={Object.entries(DIFFICULTY).map(([value, d]) => ({ value, label: d.label }))} />
          <Select allowClear placeholder="Тип" style={{ width: 200 }} value={flt.type} onChange={(v) => setFilter({ type: v })}
            options={Object.entries(QUESTION_TYPE).map(([value, label]) => ({ value, label }))} />
          <Input.Search allowClear placeholder="Поиск по тексту" style={{ width: 240 }} onSearch={(v) => setFilter({ search: v })} />
        </div>
        <Table rowKey="id" size="small" loading={loading} dataSource={data.results} scroll={{ x: 700 }}
          locale={{ emptyText: <Empty description="Вопросов нет: добавьте или загрузите файл" /> }}
          pagination={{ current, pageSize: size, total: data.count, showSizeChanger: true, onChange: (c, s) => { setLoading(true); setPage({ current: c, size: s }); } }}
          columns={[
            { title: "Вопрос", dataIndex: "text", render: (t) => <div className="max-h-24 overflow-hidden"><RichText text={t.length > 300 ? `${t.slice(0, 300)}…` : t} /></div> },
            { title: "Тип", dataIndex: "question_type", width: 150, render: (v) => QUESTION_TYPE[v] },
            { title: "Сложность", dataIndex: "difficulty", width: 110, render: (v) => <Tag color={DIFFICULTY[v].color}>{DIFFICULTY[v].label}</Tag> },
            { title: "", width: 100, render: (_, q) => <Space>
              <Button icon={<EditOutlined />} aria-label="Редактировать" onClick={() => setEditing(q)} />
              <Popconfirm title="Удалить вопрос из базы?" onConfirm={() => remove(q.id)} okText="Удалить" cancelText="Нет"><Button danger icon={<DeleteOutlined />} aria-label="Удалить" /></Popconfirm></Space> },
          ]} />
      </Card>
      <QuestionFormModal open={!!editing} initial={editing === "new" ? null : editing} onSave={save} onCancel={() => setEditing(null)} />
    </div>
  );
}
