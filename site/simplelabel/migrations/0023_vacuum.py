from django.db import migrations


def vacuum(apps, schema_editor):
    """
    SQLite keeps deleted data in the file until it is overwritten, here the API keys
    """
    if schema_editor.connection.vendor == "sqlite":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute("VACUUM")


class Migration(migrations.Migration):
    atomic = False      # VACUUM is not possible inside of a transaction

    dependencies = [("simplelabel", "0022_security")]

    operations = [migrations.RunPython(vacuum, migrations.RunPython.noop)]
