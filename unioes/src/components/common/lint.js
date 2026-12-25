// Подсказка для учителя: правильный ответ заметно длиннее остальных — его легко угадать по длине.
// Те же пороги, что на сервере (exams/lint.py).
const TAGS = /<\/?code[^>]*>/gi;
const len = (s) => String(s ?? "").replace(TAGS, "").trim().length;

export function lintOptions(type, options = [], correct = []) {
  const idx = Array.isArray(correct) ? correct : correct == null ? [] : [correct];
  if (type === "written" || options.length < 3 || !idx.length) return [];
  const wrong = options.filter((_, i) => !idx.includes(i)).map(len);
  if (!wrong.length) return [];
  const longest = Math.max(...wrong);
  return idx
    .filter((i) => i >= 0 && i < options.length && len(options[i]) > longest && len(options[i]) >= longest * 1.15 && len(options[i]) - longest >= 8)
    .map((i) => `Правильный ответ (вариант ${i + 1}) длиннее остальных — его легко угадать по длине. Сократите его или удлините неверные варианты.`);
}
