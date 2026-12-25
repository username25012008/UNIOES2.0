import { useEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, InputNumber, Modal, Select } from "antd";
import { CodeOutlined, MinusCircleOutlined, PlusOutlined } from "@ant-design/icons";
import RichText from "../common/RichText.jsx";
import { CODE_TEMPLATE } from "../common/richtext.js";
import MathToolbar from "../common/MathToolbar.jsx";
import { lintOptions } from "../common/lint.js";
import { DIFFICULTY, QUESTION_TYPE } from "../common/constants.js";

const DIFF_OPTIONS = Object.entries(DIFFICULTY).map(([value, d]) => ({ value, label: d.label }));
const LANGS = ["python", "javascript", "java", "cpp", "c", "csharp", "sql", "php", "html", "css", "bash"];

// Форма вопроса для базы: те же поля и проверки, что у вопроса экзамена, но без лимита баллов
export default function QuestionFormModal({ open, initial, onSave, onCancel }) {
  const [form] = Form.useForm();
  const [saving, setSaving] = useState(false);
  const [lang, setLang] = useState("python");
  const textRef = useRef(null);

  useEffect(() => {
    if (!open) return;
    form.resetFields();
    form.setFieldsValue(initial
      ? { ...initial, correct_answers: initial.question_type === "single" ? initial.correct_answers[0] : initial.correct_answers }
      : { question_type: "single", options: ["", ""], correct_answers: undefined, points: 1, difficulty: "medium" });
  }, [open, initial, form]);

  const qtype = Form.useWatch("question_type", form);
  const qtext = Form.useWatch("text", form) || "";
  const options = Form.useWatch("options", form) || [];
  const correctSel = Form.useWatch("correct_answers", form);
  const warn = lintOptions(qtype, options, correctSel);

  const insertText = (snippet) => {
    const el = textRef.current?.resizableTextArea?.textArea;
    const cur = form.getFieldValue("text") || "";
    const a = el ? el.selectionStart : cur.length;
    const b = el ? el.selectionEnd : cur.length;
    form.setFieldValue("text", cur.slice(0, a) + snippet + cur.slice(b));
    setTimeout(() => { el?.focus(); el?.setSelectionRange(a + snippet.length, a + snippet.length); }, 0);
  };

  const finish = async (v) => {
    setSaving(true);
    try {
      const correct = Array.isArray(v.correct_answers) ? v.correct_answers : v.correct_answers == null ? [] : [v.correct_answers];
      await onSave({ ...v, correct_answers: correct });
    } finally { setSaving(false); }
  };

  return (
    <Modal open={open} title={initial ? "Редактирование вопроса" : "Новый вопрос в базу"} onCancel={onCancel} onOk={() => form.submit()}
      okText="Сохранить" cancelText="Отмена" confirmLoading={saving} width={640} destroyOnHidden forceRender>
      <Form form={form} layout="vertical" onFinish={finish}>
        <Form.Item label="Текст вопроса" name="text" rules={[{ required: true, message: "Введите текст вопроса" }]}
          extra="Код: <code lang=python> … </code>. Формулы LaTeX: $x^2$ в строке, $$\frac{a}{b}$$ отдельной строкой; знак доллара — \$">
          <Input.TextArea ref={textRef} rows={5} className="font-mono" />
        </Form.Item>
        <div className="-mt-2 mb-3 flex flex-wrap items-center gap-2">
          <Select size="small" value={lang} onChange={setLang} style={{ width: 120 }} options={LANGS.map((v) => ({ value: v, label: v }))} />
          <Button size="small" icon={<CodeOutlined />} onClick={() => insertText(CODE_TEMPLATE(lang))}>Вставить блок кода</Button>
        </div>
        <MathToolbar onInsert={insertText} />
        {/<code|\$/i.test(qtext) && (
          <div className="mb-3 rounded-lg border border-slate-200 p-3"><div className="mb-1 text-xs text-slate-500">Предпросмотр</div><RichText text={qtext} /></div>
        )}
        <div className="grid gap-4 sm:grid-cols-3">
          <Form.Item label="Тип" name="question_type">
            <Select options={Object.entries(QUESTION_TYPE).map(([value, label]) => ({ value, label }))}
              onChange={() => form.setFieldValue("correct_answers", undefined)} />
          </Form.Item>
          <Form.Item label="Сложность" name="difficulty"><Select options={DIFF_OPTIONS} /></Form.Item>
          <Form.Item label="Баллы" name="points" extra="При сборке экзамена баллы задаются заново" rules={[{ required: true }]}><InputNumber min={1} style={{ width: "100%" }} /></Form.Item>
        </div>
        {qtype !== "written" && (
          <>
            <Form.List name="options">
              {(fields, { add, remove }) => (
                <>
                  <div className="mb-2">Варианты ответа</div>
                  {fields.map((f, idx) => (
                    <div key={f.key} className="flex items-start gap-2">
                      <Form.Item name={f.name} className="flex-1" rules={[{ required: true, whitespace: true, message: "Введите вариант" }]}>
                        <Input placeholder={`Вариант ${idx + 1}`} />
                      </Form.Item>
                      {fields.length > 2 && <Button type="text" danger icon={<MinusCircleOutlined />} aria-label="Убрать вариант"
                        onClick={() => { remove(f.name); form.setFieldValue("correct_answers", undefined); }} />}
                    </div>
                  ))}
                  {fields.length < 8 && <Button type="dashed" icon={<PlusOutlined />} onClick={() => add("")} className="mb-4">Добавить вариант</Button>}
                </>
              )}
            </Form.List>
            <Form.Item label={qtype === "multiple" ? "Правильные ответы" : "Правильный ответ"} name="correct_answers" rules={[{ required: true, message: "Укажите правильный ответ" }]}>
              <Select mode={qtype === "multiple" ? "multiple" : undefined} placeholder="Выберите из вариантов выше"
                options={options.map((o, i) => ({ value: i, label: o || `Вариант ${i + 1}` }))} />
            </Form.Item>
            {warn.map((w) => <Alert key={w} type="warning" showIcon className="mb-2" title={w} />)}
          </>
        )}
      </Form>
    </Modal>
  );
}
