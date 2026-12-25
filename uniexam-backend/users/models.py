from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin, BaseUserManager
from django.core.validators import RegexValidator
from django.db import models


class UserManager(BaseUserManager):
    def create_user(self, login, password=None, **extra):
        if not login:
            raise ValueError("Логин обязателен")
        user = self.model(login=login, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, login, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("role", Role.ADMIN)
        return self.create_user(login, password, **extra)

class Role(models.TextChoices):
    STUDENT = "student", "Студент"
    TEACHER = "teacher", "Учитель"
    OBSERVER = "observer", "Наблюдатель"
    ADMIN = "admin", "Админ"

class User(AbstractBaseUser, PermissionsMixin):
    # Единый логин для всех 4 ролей: 12 цифр (у студентов — их ID, у сотрудников — выданный номер)
    login = models.CharField(
        max_length=12, unique=True,
        validators=[RegexValidator(r"^\d{12}$", "Логин должен состоять из 12 цифр")],
    )
    full_name = models.CharField(max_length=150, blank=True)
    short_name = models.CharField(max_length=60, blank=True)
    email = models.EmailField(null=True, blank=True)
    phone_number = models.CharField(max_length=20, null=True, blank=True)
    image = models.URLField(null=True, blank=True)

    edu_faculty = models.CharField(max_length=100, blank=True)
    edu_group = models.CharField(max_length=50, blank=True)
    edu_level = models.CharField(max_length=30, blank=True)
    edu_semester_id = models.IntegerField(null=True, blank=True)
    edu_speciality = models.CharField(max_length=150, blank=True)

    person_id = models.IntegerField(null=True, blank=True)
    organization_id = models.IntegerField(default=1)
    language_id = models.IntegerField(default=3)
    notification_count = models.IntegerField(default=0)
    identity_verified = models.BooleanField(default=False)

    # Привязка Telegram (бот присылает код восстановления пароля). Привязывается только по совпадению номера телефона
    telegram_chat_id = models.BigIntegerField(null=True, blank=True, unique=True)
    telegram_linked_at = models.DateTimeField(null=True, blank=True)

    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    USERNAME_FIELD = "login"
    objects = UserManager()

    def __str__(self):
        return self.login
    
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.STUDENT)

    @property
    def is_student(self):
        return self.role == Role.STUDENT

class LoginLog(models.Model):
    """Журнал входов: когда, откуда (IP, город при наличии GeoIP) и с какого браузера."""
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="login_logs")
    login = models.CharField(max_length=12, blank=True)  # что ввели (для неудачных попыток)
    ok = models.BooleanField(default=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    geo = models.CharField(max_length=80, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"]), models.Index(fields=["ip"])]


class PasswordResetCode(models.Model):
    """Одноразовый код восстановления пароля. Хранится только отпечаток (HMAC), сам код есть лишь у студента в Telegram."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reset_codes")
    code_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["user", "-created_at"])]
