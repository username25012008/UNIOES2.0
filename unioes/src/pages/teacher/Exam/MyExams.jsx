import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { App, Button, Card, Dropdown, Empty, Input, Pagination, Popconfirm, Segmented, Select, Space, Switch, Table, Tag } from "antd";
import {
  PlusOutlined,
  MoreOutlined,
  EditOutlined,
  QuestionCircleOutlined,
  CopyOutlined,
  InboxOutlined,
  DeleteOutlined,
} from "@ant-design/icons";

import { api } from "../../../api/client.js";
import { EXAM_TYPE, STATUS, fmtDate } from "../../../components/common/constants.js";
import Grouped from "../../../components/common/Grouped.jsx";

const STATUS_FILTER = [
  { label: "Все", value: "" },
  { label: "Черновики", value: "draft" },
  { label: "Опубликованные", value: "published" },
  { label: "Скрытые", value: "hidden" },
  { label: "Архив", value: "archived" },
];

export default function MyExams() {
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const [rows, setRows] = useState([]);
  const [page, setPage] = useState({ current: 1, size: 50, total: 0 });
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState("");
  const [examType, setExamType] = useState("");
  const [search, setSearch] = useState("");
  const filter = (set) => (v) => { setPage((p) => ({ ...p, current: 1 })); set(v); }; // новый фильтр — с первой страницы

  const { current: pageNo, size: pageSize } = page;
  const load = useCallback(async () => {
    setLoading(true);
    try {
      const d = await api("/exams/", { params: { status, exam_type: examType, search, page: pageNo, page_size: pageSize } });
      setRows(d.results);
      setPage((p) => (p.total === d.count ? p : { ...p, total: d.count }));
    } catch (e) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  }, [status, examType, search, pageNo, pageSize, message]);

  useEffect(() => {
    load();
  }, [load]);

  // Общий обработчик действий над экзаменом
  const act = async (id, action, okText) => {
    try {
      await api(`/exams/${id}/${action}/`, { method: "POST" });
      message.success(okText);
      load();
    } catch (e) {
      // Если публикация не прошла — показываем все причины списком
      if (e.data?.problems) {
        modal.warning({
          title: "Экзамен нельзя опубликовать",
          content: (
            <ul className="pl-4 m-0">
              {e.data.problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          ),
        });
      } else {
        message.error(e.message);
      }
    }
  };

  const remove = async (id) => {
    try {
      const res = await api(`/exams/${id}/`, { method: "DELETE" });
      if (res?.requested) message.info(res.detail, 6);
      else message.success("Экзамен удалён");
      load();
    } catch (e) {
      message.error(e.message);
    }
  };

  const columns = [
    {
      title: "Экзамен",
      dataIndex: "title",
      render: (t, r) => (
        <div>
          <div className="font-semibold text-slate-900">{t}</div>
          {r.pending_deletion && <Tag color="red">Запрос на удаление отправлен админу</Tag>}
          {r.room && <div className="text-slate-500 text-sm">Аудитория {r.room}</div>}
        </div>
      ),
    },
    {
      title: "Тип",
      dataIndex: "exam_type",
      responsive: ["md"],
      render: (v) => <Tag color={EXAM_TYPE[v].color}>{EXAM_TYPE[v].label}</Tag>,
    },
    {
      title: "Группы",
      dataIndex: "group_names",
      responsive: ["lg"],
      render: (g) => (g.length ? g.map((n) => <Tag key={n}>{n}</Tag>) : <span className="text-slate-400">—</span>),
    },
    { title: "Начало", dataIndex: "start_at", responsive: ["lg"], render: fmtDate },
    { title: "Вопросов", dataIndex: "questions_count", responsive: ["md"], align: "center" },
    {
      title: "Статус",
      dataIndex: "status",
      render: (v) => <Tag color={STATUS[v].color}>{STATUS[v].label}</Tag>,
    },
    {
      title: "Виден студентам",
      key: "visible",
      align: "center",
      render: (_, r) => (
        <Popconfirm
          title={r.status === "published" ? "Скрыть экзамен от студентов?" : "Опубликовать экзамен?"}
          okText="Да"
          cancelText="Отмена"
          disabled={r.status === "archived"}
          onConfirm={() =>
            r.status === "published"
              ? act(r.id, "hide", "Экзамен скрыт")
              : act(r.id, "publish", "Экзамен опубликован")
          }
        >
          <Switch checked={r.status === "published"} disabled={r.status === "archived"} />
        </Popconfirm>
      ),
    },
    {
      title: "",
      key: "actions",
      width: 60,
      render: (_, r) => (
        <Dropdown
          trigger={["click"]}
          menu={{
            items: [
              { key: "edit", icon: <EditOutlined />, label: "Редактировать", disabled: r.status === "archived" },
              { key: "questions", icon: <QuestionCircleOutlined />, label: "Вопросы" },
              { key: "duplicate", icon: <CopyOutlined />, label: "Дублировать" },
              { key: "archive", icon: <InboxOutlined />, label: "В архив", disabled: r.status === "archived" },
              { type: "divider" },
              { key: "delete", icon: <DeleteOutlined />, label: "Удалить", danger: true },
            ],
            onClick: ({ key }) => {
              if (key === "edit") navigate(`/teacher/exams/${r.id}/edit`);
              if (key === "questions") navigate(`/teacher/exams/${r.id}/questions`);
              if (key === "duplicate") act(r.id, "duplicate", "Копия создана как черновик");
              if (key === "archive")
                modal.confirm({
                  title: "Отправить экзамен в архив?",
                  content: "Архивный экзамен нельзя редактировать и публиковать.",
                  okText: "В архив",
                  cancelText: "Отмена",
                  onOk: () => act(r.id, "archive", "Экзамен в архиве"),
                });
              if (key === "delete")
                modal.confirm({
                  title: `Удалить «${r.title}»?`,
                  content: r.has_results
                    ? "У экзамена есть результаты студентов. Будет отправлен запрос администратору: удалить экзамен сможет только он."
                    : "Экзамен и все его вопросы будут удалены без возможности восстановления.",
                  okText: r.has_results ? "Отправить запрос" : "Удалить",
                  okButtonProps: { danger: true },
                  cancelText: "Отмена",
                  onOk: () => remove(r.id),
                });
            },
          }}
        >
          <Button type="text" icon={<MoreOutlined />} aria-label="Действия" />
        </Dropdown>
      ),
    },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-slate-900 m-0">Мои экзамены</h1>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => navigate("/teacher/exams/new")}>
          Создать экзамен
        </Button>
      </div>

      <Card variant="borderless">
        <Space wrap className="mb-4">
          <Segmented options={STATUS_FILTER} value={status} onChange={filter(setStatus)} />
          <Select
            value={examType}
            onChange={filter(setExamType)}
            style={{ width: 160 }}
            options={[
              { value: "", label: "Все типы" },
              { value: "test", label: "Тест" },
              { value: "written", label: "Письменный" },
            ]}
          />
          <Input.Search
            allowClear
            placeholder="Поиск по названию или предмету"
            onSearch={filter(setSearch)}
            style={{ width: 280 }}
          />
        </Space>

        <Grouped rows={rows} by={(r) => r.subject || "Без предмета"} openAll
          empty={<Empty description={loading ? "Загрузка…" : "Экзаменов пока нет. Нажмите «Создать экзамен»."} />}>
          {(data) => <Table rowKey="id" size="small" loading={loading} columns={columns} dataSource={data} pagination={false} scroll={{ x: true }} />}
        </Grouped>
        {page.total > page.size && (
          <div className="mt-3 flex justify-end"><Pagination current={page.current} pageSize={page.size} total={page.total} showSizeChanger={false}
            onChange={(current) => setPage((p) => ({ ...p, current }))} /></div>
        )}
      </Card>
    </div>
  );
}
