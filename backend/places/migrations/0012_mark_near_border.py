from django.db import migrations

# Меньше 20 км до Афганистана, как в seed_tajikistan. Без этого места, созданные раньше,
# остались бы без предупреждения о минах.
NAMES = [
    "Крепость Каахка", "Тахти-Сангин (Храм Окса)", "Буддийский комплекс Вранг", "Крепость Ямчун", "Источник Биби-Фатима",
    "Источник Гарм-Чашма", "Памирский ботанический сад", "Заповедник «Тигровая балка»", "Соляная гора Ходжа-Мумин",
]


def mark(apps, schema_editor):
    apps.get_model("places", "Place").objects.filter(name_ru__in=NAMES).update(near_border=True)


class Migration(migrations.Migration):
    dependencies = [("places", "0011_near_border")]
    operations = [migrations.RunPython(mark, migrations.RunPython.noop)]
