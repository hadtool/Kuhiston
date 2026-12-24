from django.db import migrations


def copy_roles(apps, schema_editor):
    users = apps.get_model("users", "User").objects
    users.filter(role="volunteer").update(volunteer=True)
    users.filter(role="place_owner").update(business=True)


class Migration(migrations.Migration):
    dependencies = [("users", "0004_rights")]
    operations = [migrations.RunPython(copy_roles, migrations.RunPython.noop)]
