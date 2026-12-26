import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router";
import {
  App, Alert, Button, Card, Col, DatePicker, Form, Input, InputNumber,
  Radio, Row, Select, Skeleton, Switch,
} from "antd";
import dayjs from "dayjs";

import { api } from "../../../api/client.js";

const { RangePicker } = DatePicker;

export default function ExamForm() {
  const { id } = useParams();
  const isEdit = Boolean(id);
  const navigate = useNavigate();
  const { message } = App.useApp();
  const [form] = Form.useForm();

  const [teaching, setTeaching] = useState([]); // [{subject, groups:[{id,name}]}] — назначает админ
  const subject = Form.useWatch("subject", form);
  const snapshotsOn = Form.useWatch(["proctoring", "snapshots"], form);
  const faceMode = Form.useWatch(["proctoring", "face_verify"], form);
  const groups = teaching.find((t) => t.subject === subject)?.groups || [];
  const [exam, setExam] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    (async () => {
      try {
        setTeaching(await api("/teacher/teaching/"));
        if (isEdit) {
          const e = await api(`/exams/${id}/`);
          setExam(e);
          form.setFieldsValue({ ...e, range: [dayjs(e.start_at), dayjs(e.end_at)] });
        }
      } catch (e) {
        setError(e.message);
      } finally {
        setLoading(false);
      }
    })();
  }, [id, isEdit, form]);

  const onFinish = async ({ range, ...values }) => {
    setSaving(true);
    try {
      const body = {
        ...values,
        start_at: range[0].toISOString(),
        end_at: range[1].toISOString(),
      };
      const saved = await api(isEdit ? `/exams/${id}/` : "/exams/", {
        method: isEdit ? "PATCH" : "POST",
        body,
      });
      message.success(isEdit ? "Изменения сохранены" : "Экзамен создан. Теперь добавьте вопросы");
      navigate(`/teacher/exams/${saved.id}/questions`);
    } catch (e) {
      message.error(e.message);
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <Skeleton active paragraph={{ rows: 8 }} />;
  if (error) return <Alert type="error" showIcon title={error} />;

  const hasQuestions = (exam?.questions_count || 0) > 0;

  return (
    <div className="space-y-4 max-w-4xl">
      <h1 className="text-2xl font-bold text-slate-900 m-0">
        {isEdit ? "Редактирование экзамена" : "Создание экзамена"}
      </h1>

      <Form
        form={form}
        layout="vertical"
        onFinish={onFinish}
        requiredMark="optional"
        initialValues={{
          exam_type: "test",
          duration_minutes: 60,
          max_score: 100,
          passing_score: 55,
          randomize_questions: false,
          allow_multiple_attempts: false,
          allow_appeals: true,
          show_results_immediately: true,
          proctoring: {
            log_ip: true, fullscreen: true, tab_switch: true, block_copy: true, face_verify: "off", face_strictness: "normal",
            snapshots: false, snapshot_interval: 60, detect_faces: false, strict: false, max_violations: null,
            entry_code: false, roll_call: false,
          },
        }}
      >
        <Card variant="borderless" title="Основная информация" className="mb-4">
          <Form.Item label="Название" name="title" rules={[{ required: true, message: "Введите название" }]}>
            <Input placeholder="Например: Алгоритмы и структуры данных — итоговый" />
          </Form.Item>
          <Row gutter={16}>
            <Col xs={24} md={12}>
              <Form.Item label="Предмет" name="subject" rules={[{ required: true, message: "Выберите предмет" }]}
                extra={!teaching.length ? "Вам пока не назначены предметы. Обратитесь к администратору" : undefined}>
                <Select placeholder="Выберите предмет" options={teaching.map((t) => ({ value: t.subject, label: t.subject }))}
                  onChange={() => form.setFieldValue("groups", [])} />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item
                label="Тип экзамена"
                name="exam_type"
                extra={hasQuestions ? "Тип нельзя менять, пока в экзамене есть вопросы" : undefined}
              >
                <Radio.Group disabled={hasQuestions} optionType="button" buttonStyle="solid">
                  <Radio.Button value="test">Тест</Radio.Button>
                  <Radio.Button value="written">Письменный</Radio.Button>
                </Radio.Group>
              </Form.Item>
            </Col>
          </Row>
          <Form.Item label="Аудитория" name="room" extra="Экзамены одного предмета в одной аудитории и в одно время получают общих наблюдателей">
            <Input maxLength={50} placeholder="Например: A-101" />
          </Form.Item>
          <Form.Item label="Описание" name="description">
            <Input.TextArea rows={3} />
          </Form.Item>
          <Form.Item
            label="Группы"
            name="groups"
            rules={[{ required: true, type: "array", min: 1, message: "Выберите хотя бы одну группу" }]}
          >
            <Select
              mode="multiple"
              placeholder={subject ? "Выберите одну или несколько групп" : "Сначала выберите предмет"} disabled={!subject}
              options={groups.map((g) => ({ value: g.id, label: g.name }))}
            />
          </Form.Item>
        </Card>

        <Card variant="borderless" title="Настройки экзамена" className="mb-4">
          <Row gutter={16}>
            <Col xs={24} md={12}>
              <Form.Item label="Период проведения" name="range" rules={[{ required: true, message: "Укажите период" }]}>
                <RangePicker showTime={{ format: "HH:mm" }} format="DD.MM.YYYY HH:mm" style={{ width: "100%" }} />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item label="Длительность (мин)" name="duration_minutes" rules={[{ required: true }]}>
                <InputNumber min={1} max={600} style={{ width: "100%" }} />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item label="Максимальный балл" name="max_score" rules={[{ required: true }]}>
                <InputNumber min={1} style={{ width: "100%" }} />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item
                label="Проходной балл"
                name="passing_score"
                dependencies={["max_score"]}
                rules={[
                  { required: true },
                  ({ getFieldValue }) => ({
                    validator: (_, v) =>
                      v == null || v <= getFieldValue("max_score")
                        ? Promise.resolve()
                        : Promise.reject(new Error("Не больше максимального балла")),
                  }),
                ]}
              >
                <InputNumber min={0} style={{ width: "100%" }} />
              </Form.Item>
            </Col>
          </Row>

          <div className="grid gap-3 sm:grid-cols-2">
            {[
              ["randomize_questions", "Перемешивать вопросы"],
              ["allow_multiple_attempts", "Разрешить несколько попыток"],
              ["allow_appeals", "Разрешить апелляции по вопросам"],
              ["show_results_immediately", "Показывать результат сразу"],
            ].map(([name, label]) => (
              <div key={name} className="flex items-center justify-between rounded-lg bg-slate-50 px-4 py-3">
                <span>{label}</span>
                <Form.Item name={name} valuePropName="checked" noStyle>
                  <Switch />
                </Form.Item>
              </div>
            ))}
          </div>
        </Card>

        <Card variant="borderless" title="Прокторинг" className="mb-4">
          <Alert type="info" showIcon className="mb-4"
            title="Что это даёт"
            description="Включённые функции сдерживают списывание и оставляют проверяющему доказательства: снимки, IP, события. Но браузер контролирует сам студент, поэтому гарантии «обойти нельзя» никакая веб-система дать не может. Решения о нарушениях принимает наблюдатель, а не автоматика. Снимки и IP видят только наблюдатель и администратор." />
          {exam?.has_results && <Alert type="warning" showIcon className="mb-4" title="По экзамену уже есть попытки: настройки прокторинга изменить нельзя" />}
          <fieldset disabled={!!exam?.has_results} className="border-0 p-0 m-0">
            <div className="grid gap-3 sm:grid-cols-2">
              {[
                [["proctoring", "log_ip"], "Записывать IP-адрес и устройство"],
                [["proctoring", "fullscreen"], "Полноэкранный режим (выход = нарушение)"],
                [["proctoring", "tab_switch"], "Следить за уходом со вкладки/окна"],
                [["proctoring", "block_copy"], "Запретить копирование, вставку и печать"],
                [["proctoring", "snapshots"], "Снимки с камеры во время экзамена"],
                [["proctoring", "entry_code"], "Вход по коду (свой у каждой группы, код получает наблюдатель)"],
                [["proctoring", "roll_call"], "Допуск только после переклички («присутствует»)"],
              ].map(([name, label]) => (
                <div key={name.join(".")} className="flex items-center justify-between rounded-lg bg-slate-50 px-4 py-3">
                  <span>{label}</span>
                  <Form.Item name={name} valuePropName="checked" noStyle><Switch /></Form.Item>
                </div>
              ))}
              <div className="flex items-center justify-between rounded-lg bg-slate-50 px-4 py-3">
                <span>Искать «нет лица» / «несколько лиц»</span>
                <Form.Item name={["proctoring", "detect_faces"]} valuePropName="checked" noStyle><Switch disabled={!snapshotsOn} /></Form.Item>
              </div>
              <div className="flex items-center justify-between rounded-lg bg-slate-50 px-4 py-3">
                <span>Строгий режим: без камеры ответы не сохраняются</span>
                <Form.Item name={["proctoring", "strict"]} valuePropName="checked" noStyle><Switch disabled={!snapshotsOn} /></Form.Item>
              </div>
            </div>
            <Row gutter={16} className="mt-4">
              <Col xs={24} md={12}>
                <Form.Item label="Проверка лица по фото из профиля" name={["proctoring", "face_verify"]}
                  extra="Фото берётся из профиля студента. «Не пускать» требует камеру и блокирует старт при несовпадении.">
                  <Select options={[{ value: "off", label: "Выключена" }, { value: "flag", label: "Пускать, но отметить для проверки" }, { value: "block", label: "Не пускать при несовпадении" }]} />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item label="Строгость сравнения лица" name={["proctoring", "face_strictness"]}
                  extra="Строже = меньше ложных допусков, но больше ложных отказов (очки, свет).">
                  <Select disabled={faceMode === "off" && !snapshotsOn} options={[{ value: "normal", label: "Обычная" }, { value: "strict", label: "Строгая" }]} />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item label="Интервал между снимками, сек" name={["proctoring", "snapshot_interval"]}>
                  <InputNumber min={20} max={300} style={{ width: "100%" }} disabled={!snapshotsOn} />
                </Form.Item>
              </Col>
              <Col xs={24} md={12}>
                <Form.Item label="Лимит нарушений до автозавершения" name={["proctoring", "max_violations"]} extra="Пусто — общий лимит системы">
                  <InputNumber min={1} max={20} style={{ width: "100%" }} />
                </Form.Item>
              </Col>
            </Row>
          </fieldset>
        </Card>

        <div className="flex gap-3">
          <Button type="primary" htmlType="submit" loading={saving} size="large">
            {isEdit ? "Сохранить" : "Создать и добавить вопросы"}
          </Button>
          <Button size="large" onClick={() => navigate("/teacher/exams")}>
            Отмена
          </Button>
        </div>
      </Form>
    </div>
  );
}
    