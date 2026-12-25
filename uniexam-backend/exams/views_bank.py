"""База вопросов преподавателя и сборка экзамена из базы."""
import random

from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from users.models import Role
from users.permissions import IsTeacherOrAdmin

from . import variants as V
from .lint import lint_options
from .models import BankQuestion, Question, QuestionBank, log
from .serializers import QuestionSerializer
from .views import check_editable, exams_for
from .views_flow import paginate
from .views_variants import MAX_FILE, MAX_ROWS, _convert, _read_rows

MAX_BANK_QUESTIONS = 20000
LEVEL_RU = {"easy": "лёгкий", "medium": "средний", "hard": "сложный"}


class BankQuestionSerializer(QuestionSerializer):
    class Meta(QuestionSerializer.Meta):
        model = BankQuestion
        fields = ["id", "text", "question_type", "options", "correct_answers", "points", "difficulty", "warnings"]


def banks_for(user):
    qs = QuestionBank.objects.all()
    return qs if user.role == Role.ADMIN else qs.filter(teacher=user)


def _bank_row(b):
    c = {r["difficulty"]: r["n"] for r in b.questions.values("difficulty").annotate(n=Count("id"))}
    return {"id": b.id, "title": b.title, "subject": b.subject, "created_at": b.created_at,
            "counts": {lv: c.get(lv, 0) for lv in V.LEVELS}, "total": sum(c.values())}


def _text(d, key, maxlen, required=True):
    v = d.get(key, "")
    if not isinstance(v, str) or (required and not v.strip()) or len(v.strip()) > maxlen:
        raise ValueError(key)
    return v.strip()


class Banks(APIView):
    permission_classes = [IsTeacherOrAdmin]

    def get(self, request):
        return Response([_bank_row(b) for b in banks_for(request.user)])

    def post(self, request):
        d = request.data if isinstance(request.data, dict) else {}
        try:
            title, subject = _text(d, "title", 150), _text(d, "subject", 150, required=False)
        except ValueError:
            return Response({"detail": "Укажите название базы (до 150 символов) и предмет"}, status=400)
        b = QuestionBank.objects.create(teacher=request.user, title=title, subject=subject)
        return Response(_bank_row(b), status=201)


class BankDetail(APIView):
    permission_classes = [IsTeacherOrAdmin]

    def get(self, request, pk):
        return Response(_bank_row(get_object_or_404(banks_for(request.user), pk=pk)))

    def patch(self, request, pk):
        b = get_object_or_404(banks_for(request.user), pk=pk)
        d = request.data if isinstance(request.data, dict) else {}
        try:
            if "title" in d:
                b.title = _text(d, "title", 150)
            if "subject" in d:
                b.subject = _text(d, "subject", 150, required=False)
        except ValueError:
            return Response({"detail": "Название — до 150 символов, не пустое"}, status=400)
        b.save()
        return Response(_bank_row(b))

    def delete(self, request, pk):
        b = get_object_or_404(banks_for(request.user), pk=pk)
        b.delete()  # экзамены, собранные из базы, не затрагиваются: вопросы в них скопированы
        log(request, "bank_deleted", f"bank:{pk}", old=b.title)
        return Response(status=204)


class BankQuestions(APIView):
    permission_classes = [IsTeacherOrAdmin]

    def get(self, request, pk):
        b = get_object_or_404(banks_for(request.user), pk=pk)
        qs = b.questions.all()
        p = request.query_params
        if p.get("difficulty") in V.LEVELS:
            qs = qs.filter(difficulty=p["difficulty"])
        if p.get("type") in ("single", "multiple", "written"):
            qs = qs.filter(question_type=p["type"])
        if p.get("search"):
            qs = qs.filter(Q(text__icontains=p["search"][:100]))
        total, page = paginate(request, qs.order_by("-id"), default=20, maximum=100)
        return Response({"count": total, "results": BankQuestionSerializer(page, many=True).data})

    def post(self, request, pk):
        b = get_object_or_404(banks_for(request.user), pk=pk)
        if b.questions.count() >= MAX_BANK_QUESTIONS:
            return Response({"detail": f"В базе не может быть больше {MAX_BANK_QUESTIONS} вопросов"}, status=400)
        ser = BankQuestionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        q = ser.save(bank=b)
        return Response(BankQuestionSerializer(q).data, status=201)


class BankQuestionDetail(APIView):
    permission_classes = [IsTeacherOrAdmin]

    def _q(self, request, pk, qid):
        return get_object_or_404(BankQuestion, pk=qid, bank=get_object_or_404(banks_for(request.user), pk=pk))

    def patch(self, request, pk, qid):
        q = self._q(request, pk, qid)
        ser = BankQuestionSerializer(q, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        return Response(BankQuestionSerializer(ser.save()).data)

    def delete(self, request, pk, qid):
        self._q(request, pk, qid).delete()
        return Response(status=204)


class BankImport(APIView):
    """Excel/JSON в базу. Всё или ничего. Формат файла тот же, что и раньше (шаблон: /banks/template/)."""
    permission_classes = [IsTeacherOrAdmin]
    parser_classes = [MultiPartParser]

    @transaction.atomic
    def post(self, request, pk):
        b = get_object_or_404(banks_for(request.user), pk=pk)
        f = request.FILES.get("file")
        if not f:
            return Response({"detail": "Прикрепите файл"}, status=400)
        if f.size > MAX_FILE:
            return Response({"detail": "Файл больше 2 МБ"}, status=400)
        try:
            rows = _read_rows(f)
        except ValueError as e:
            return Response({"detail": str(e)}, status=400)
        if not rows:
            return Response({"detail": "В файле нет вопросов"}, status=400)
        if len(rows) > MAX_ROWS:
            return Response({"detail": f"Не более {MAX_ROWS} вопросов за раз"}, status=400)
        if b.questions.count() + len(rows) > MAX_BANK_QUESTIONS:
            return Response({"detail": f"В базе не может быть больше {MAX_BANK_QUESTIONS} вопросов"}, status=400)
        ready, problems, warnings = [], [], []
        for n, row in enumerate(rows, start=2 if f.name.lower().endswith(".xlsx") else 1):
            try:
                data = _convert(row, None)
                ser = BankQuestionSerializer(data=data)
                if not ser.is_valid():
                    raise ValueError("; ".join(f"{k}: {' '.join(map(str, v))}" for k, v in ser.errors.items()))
                ready.append(ser.validated_data)
                warnings += [f"Строка {n}: {w}" for w in lint_options(data["question_type"], data["options"], data["correct_answers"])]
            except ValueError as e:
                problems.append(f"Строка {n}: {e}")
        if problems:
            return Response({"detail": "Файл не загружен: исправьте ошибки", "problems": problems[:50]}, status=400)
        BankQuestion.objects.bulk_create([BankQuestion(bank=b, **d) for d in ready])
        log(request, "bank_imported", f"bank:{b.id}", new=len(ready))
        return Response({"imported": len(ready), "warnings": warnings[:100], "warnings_total": len(warnings)}, status=201)


class BankFromExam(APIView):
    """Сохранить вопросы экзамена в базу (чтобы не вводить заново)."""
    permission_classes = [IsTeacherOrAdmin]

    def post(self, request, pk, exam_pk):
        b = get_object_or_404(banks_for(request.user), pk=pk)
        e = get_object_or_404(exams_for(request.user), pk=exam_pk)
        qs = list(e.questions.all())
        BankQuestion.objects.bulk_create([BankQuestion(bank=b, text=q.text, question_type=q.question_type, options=q.options,
                                                       correct_answers=q.correct_answers, points=q.points,
                                                       difficulty=q.difficulty) for q in qs])
        return Response({"copied": len(qs)}, status=201)


# ───────── Сборка экзамена из базы ─────────
def _plan(request, e):
    """Разбор и проверка параметров. Возвращает (bank, N, cfg, points, unique)."""
    d = request.data if isinstance(request.data, dict) else {}
    bank = get_object_or_404(banks_for(request.user), pk=d.get("bank"))
    n = d.get("variants", 0)
    if type(n) is not int or not 0 <= n <= 50:
        raise V.VariantError("Число вариантов — целое от 0 (у каждого студента свой) до 50")
    cfg = V.parse_config(d.get("counts"))
    pts = d.get("points")
    if not isinstance(pts, dict):
        raise V.VariantError("Укажите баллы за вопрос каждой сложности")
    points = {}
    for lv in V.LEVELS:
        if cfg[lv]:
            p = pts.get(lv)
            if type(p) is not int or not 1 <= p <= 1000:
                raise V.VariantError(f"Баллы за вопрос уровня «{LEVEL_RU[lv]}» — целое число от 1")
            points[lv] = p
    unique = d.get("unique", True)
    if not isinstance(unique, bool):
        raise V.VariantError("unique должен быть true/false")
    total = sum(cfg[lv] * points[lv] for lv in points)
    if total != e.max_score:
        raise V.VariantError(f"Сумма баллов варианта ({total}) должна равняться максимальному баллу экзамена ({e.max_score}). "
                             "Измените число вопросов или баллы")
    for lv in V.LEVELS:
        have = bank.questions.filter(difficulty=lv).count()
        if cfg[lv] > have:
            raise V.VariantError(f"Нужно {cfg[lv]} {V.LEVEL_NAMES[lv]} вопросов, а в базе только {have}")
    written = bank.questions.filter(question_type="written").exists()
    return bank, n, cfg, points, unique, written


def _sample_payload(qs):
    return [{"n": i + 1, "text": q.text, "question_type": q.question_type, "options": q.options,
             "correct_answers": q.correct_answers, "points": q.points, "difficulty": q.difficulty}
            for i, q in enumerate(qs)]


class ExamFromBank(APIView):
    """POST /exams/<id>/from-bank/ {bank, variants, counts:{easy,medium,hard}, points:{...}, unique, dry_run}
    dry_run — только проверить и показать пример варианта, ничего не меняя."""
    permission_classes = [IsTeacherOrAdmin]

    def post(self, request, pk):
        e = get_object_or_404(exams_for(request.user), pk=pk)
        try:
            bank, n, cfg, points, unique, _ = _plan(request, e)
        except V.VariantError as ex:
            return Response({"detail": str(ex)}, status=400)
        dry = request.data.get("dry_run") is True
        if not dry:
            check_editable(e)
        n_students = len(V.students_of(e))
        rng = random.Random()
        chosen = []
        for lv in V.LEVELS:
            if not cfg[lv]:
                continue
            pool = list(bank.questions.filter(difficulty=lv))
            want = cfg[lv] * (n if n else max(n_students, 1))  # хватит на попарно разные варианты, если база позволяет
            chosen += rng.sample(pool, min(len(pool), max(want, cfg[lv])))
        # для письменного экзамена и теста типы разные: смешивать нельзя
        kinds = {q.question_type == "written" for q in chosen}
        if len(kinds) > 1:
            return Response({"detail": "В выбранных вопросах смешаны письменные и тестовые. Разделите их по разным базам"}, status=400)
        if kinds and (True in kinds) != (e.exam_type == "written"):
            return Response({"detail": "Тип вопросов в базе не подходит к типу экзамена (тест / письменный)"}, status=400)
        summary = {"pool": {lv: sum(1 for q in chosen if q.difficulty == lv) for lv in V.LEVELS},
                   "variant_size": sum(cfg.values()), "max_score": e.max_score, "students": n_students}
        if dry:  # пример: по одному случайному набору на уровень, как в настоящем варианте
            sample = []
            for lv in V.LEVELS:
                sample += rng.sample([q for q in chosen if q.difficulty == lv], cfg[lv]) if cfg[lv] else []
            sample = [type("S", (), {"text": q.text, "question_type": q.question_type, "options": q.options,
                                     "correct_answers": q.correct_answers, "points": points[q.difficulty],
                                     "difficulty": q.difficulty})() for q in sample]
            return Response({**summary, "sample": _sample_payload(sample), "dry_run": True})
        with transaction.atomic():
            e.variants.all().delete()
            e.questions.all().delete()
            Question.objects.bulk_create([Question(exam=e, order=i + 1, text=q.text, question_type=q.question_type,
                                                   options=q.options, correct_answers=q.correct_answers,
                                                   points=points[q.difficulty], difficulty=q.difficulty)
                                          for i, q in enumerate(chosen)])
            e.use_variants, e.variant_config, e.variant_count, e.variants_unique = True, cfg, n, unique
            e.save(update_fields=["use_variants", "variant_config", "variant_count", "variants_unique"])
            try:
                st = V.generate(e, cfg, unique)
            except V.VariantError:
                st = None  # студентов в группах ещё нет: варианты выдадутся при входе
        log(request, "exam_built_from_bank", f"exam:{e.id}", new=f"база {bank.id}, вариантов {n}, {cfg}")
        sample = V.sample_variant(e, cfg)
        return Response({**summary, "stats": st, "sample": _sample_payload(sample), "dry_run": False}, status=201)


class ExamSample(APIView):
    """Пример одного варианта экзамена: как будут выводиться вопросы."""
    permission_classes = [IsTeacherOrAdmin]

    def get(self, request, pk):
        e = get_object_or_404(exams_for(request.user), pk=pk)
        if e.use_variants:
            try:
                qs = V.sample_variant(e)
            except V.VariantError as ex:
                return Response({"detail": str(ex)}, status=400)
        else:
            qs = list(e.questions.all())
        return Response({"use_variants": e.use_variants, "variant_count": e.variant_count,
                         "total_points": sum(q.points for q in qs), "max_score": e.max_score, "sample": _sample_payload(qs)})
