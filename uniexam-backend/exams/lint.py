"""Подсказки по качеству вопросов (не блокируют сохранение)."""
import re

TAGS = re.compile(r"</?code[^>]*>", re.I)
RATIO, MIN_DIFF = 1.15, 8  # «заметно длиннее»: на 15% и минимум на 8 символов


def _len(s):
    return len(TAGS.sub("", str(s)).strip())


def lint_options(question_type, options, correct):
    """Предупреждения: правильный ответ длиннее остальных — студент угадает по длине."""
    if question_type == "written" or len(options) < 3 or not correct:
        return []
    wrong = [_len(o) for i, o in enumerate(options) if i not in correct]
    if not wrong:
        return []
    longest = max(wrong)
    out = []
    for i in correct:
        if 0 <= i < len(options) and _len(options[i]) > longest and \
                _len(options[i]) >= longest * RATIO and _len(options[i]) - longest >= MIN_DIFF:
            out.append(f"Правильный ответ (вариант {i + 1}) длиннее остальных вариантов — его легко угадать по длине. "
                       "Сократите его или удлините неверные варианты.")
    return out
