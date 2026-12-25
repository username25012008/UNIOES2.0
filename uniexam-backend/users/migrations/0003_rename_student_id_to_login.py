import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("users", "0002_user_role")]

    operations = [
        migrations.RenameField(model_name="user", old_name="student_id", new_name="login"),
        migrations.AlterField(
            model_name="user", name="login",
            field=models.CharField(max_length=12, unique=True, validators=[
                django.core.validators.RegexValidator("^\\d{12}$", "Логин должен состоять из 12 цифр")]),
        ),
    ]
