from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views_flow as f
from . import views_admin as ad
from . import views_appeals as ap
from . import views_variants as vv
from . import views_proctor as pv
from . import views_roll as rv
from . import views_bank as bk
from . import views_observers as vo
from .views import TeachingInfoView, ExamViewSet, GroupListView, QuestionViewSet, TeacherStatsView

router = DefaultRouter()
router.register("exams", ExamViewSet, basename="exam")

question_list = QuestionViewSet.as_view({"get": "list", "post": "create"})
question_detail = QuestionViewSet.as_view(
    {"get": "retrieve", "put": "update", "patch": "partial_update", "delete": "destroy"}
)

urlpatterns = [
    path("exams/questions/template/", vv.QuestionTemplate.as_view()),
    path("exams/<int:exam_pk>/questions/import/", vv.QuestionImport.as_view()),
    path("exams/<int:pk>/variants/", vv.VariantsView.as_view()),
    path("exams/<int:exam_pk>/questions/", question_list),
    path("exams/<int:exam_pk>/questions/<int:pk>/", question_detail),
    path("teacher/teaching/", TeachingInfoView.as_view()),
    path("admin/users/", ad.Users.as_view()),
    path("admin/students/import/", ad.StudentsImport.as_view()),
    path("admin/users/<int:pk>/", ad.UserDetail.as_view()),
    path("admin/users/<int:pk>/reset-password/", ad.ResetPassword.as_view()),
    path("admin/subjects/", ad.Subjects.as_view()),
    path("admin/subjects/<int:pk>/", ad.Subjects.as_view()),
    path("admin/groups/", ad.Groups.as_view()),
    path("admin/assignments/", ad.Assignments.as_view()),
    path("admin/assignments/<int:pk>/", ad.Assignments.as_view()),
    path("admin/deletion-requests/", ad.DeletionRequests.as_view()),
    path("admin/observer-plan/", vo.ObserverPlan.as_view()),
    path("admin/observer-plan/auto/", vo.ObserverAuto.as_view()),
    path("admin/observer-plan/flows/<str:fid>/", vo.ObserverFlow.as_view()),
    path("observer/my-flows/", vo.MyFlows.as_view()),
    path("groups/", GroupListView.as_view()),
    path("teacher/stats/", TeacherStatsView.as_view()),
    path("student/exams/", f.StudentExams.as_view()),
    path("student/exams/<int:pk>/start/", f.StartExam.as_view()),
    path("student/attempts/<int:pk>/", f.AttemptView.as_view()),
    path("student/attempts/<int:pk>/answer/", f.SaveAnswer.as_view()),
    path("student/attempts/<int:pk>/event/", f.AttemptEventView.as_view()),
    path("student/attempts/<int:pk>/submit/", f.SubmitAttempt.as_view()),
    path("student/attempts/<int:pk>/snapshot/", pv.SnapshotView.as_view()),
    path("student/reference-photo/", pv.ReferencePhoto.as_view()),
    path("proctor/attempts/", pv.ProctorAttempts.as_view()),
    path("proctor/attempts/<int:pk>/", pv.ProctorAttemptDetail.as_view()),
    path("proctor/attempts/<int:pk>/review/", pv.ProctorReview.as_view()),
    path("proctor/snapshots/<int:pk>/image/", pv.ProctorSnapshotImage.as_view()),
    path("proctor/logins/", pv.LoginLogView.as_view()),
    path("proctor/live-exams/", pv.ProctorLiveExams.as_view()),
    path("proctor/attempts/<int:pk>/extend/", pv.ProctorExtendAttempt.as_view()),
    path("proctor/exams/<int:pk>/extend/", pv.ProctorExtendExam.as_view()),
    path("banks/", bk.Banks.as_view()),
    path("banks/template/", vv.QuestionTemplate.as_view()),
    path("banks/<int:pk>/", bk.BankDetail.as_view()),
    path("banks/<int:pk>/questions/", bk.BankQuestions.as_view()),
    path("banks/<int:pk>/questions/<int:qid>/", bk.BankQuestionDetail.as_view()),
    path("banks/<int:pk>/import/", bk.BankImport.as_view()),
    path("banks/<int:pk>/from-exam/<int:exam_pk>/", bk.BankFromExam.as_view()),
    path("exams/<int:pk>/from-bank/", bk.ExamFromBank.as_view()),
    path("exams/<int:pk>/sample-variant/", bk.ExamSample.as_view()),
    path("roll/exams/", rv.RollExams.as_view()),
    path("roll/exams/<int:pk>/", rv.RollSheet.as_view()),
    path("roll/exams/<int:pk>/codes/<int:group_id>/regenerate/", rv.RollRegenerateCode.as_view()),
    path("student/results/", f.StudentResults.as_view()),
    path("student/results/<int:pk>/", f.StudentResults.as_view()),
    path("student/appeals/", ap.StudentAppeals.as_view()),
    path("admin/appeals/", ap.AdminAppeals.as_view()),
    path("teacher/appeals/", ap.TeacherAppeals.as_view()),
    path("teacher/grading/groups/", f.GradingGroups.as_view()),
    path("teacher/grading/", f.WrittenGrading.as_view()),
    path("teacher/results/", f.TeacherResults.as_view()),
    path("admin/audit/", f.AuditLogView.as_view()),
    path("observer/overview/", f.ObserverOverview.as_view()),
    path("", include(router.urls)),
]
