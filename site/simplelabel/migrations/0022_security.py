import hashlib
import uuid

from django.conf import settings
from django.db import migrations, models


def copy_keys(apps, schema_editor):
    """
    Keep the hashes of the keys only. The key was the primary key, so it is also part of
    the history in the admin interface.
    """
    OldKey = apps.get_model("simplelabel", "ApiKey")
    NewKey = apps.get_model("simplelabel", "NewApiKey")
    LogEntry = apps.get_model("admin", "LogEntry")
    entries = LogEntry.objects.filter(content_type__app_label="simplelabel",
                                      content_type__model="apikey")
    for old in OldKey.objects.all():
        key = str(old.api_key)
        new = NewKey.objects.create(api_key_name=old.api_key_name,
                                    api_key_hash=hashlib.sha256(key.encode()).hexdigest(),
                                    api_key_hint=key[:8])
        entries.filter(object_id__in=(key, old.api_key.hex)).update(object_id=str(new.pk))
    # Keys which were already deleted
    for entry in entries:
        try:
            uuid.UUID(entry.object_id or "")
        except ValueError:
            continue
        entries.filter(pk=entry.pk).update(object_id=None)


def hash_sources(apps, schema_editor):
    from simplelabel.sources import source_hash
    Poll = apps.get_model("simplelabel", "Poll")
    known = Poll.objects.filter(poll_ip__isnull=False)
    for ip in list(known.order_by().values_list("poll_ip", flat=True).distinct()):
        known.filter(poll_ip=ip).update(poll_source=source_hash(ip))


def keep_permissions(apps, schema_editor):
    """
    Every user was able to upload and download, so nothing changes for the existing ones.
    Django creates new permissions after all migrations, which is too late here.
    """
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    User = apps.get_model(settings.AUTH_USER_MODEL)
    content_type, _ = ContentType.objects.get_or_create(app_label="simplelabel", model="dataset")
    permissions = [
        Permission.objects.get_or_create(content_type=content_type, codename=codename,
                                         defaults={"name": name})[0]
        for codename, name in (
            ("upload_images", "Can upload images on the website"),
            ("export_results", "Can download the results on the website"))]
    for user in User.objects.filter(is_active=True, is_superuser=False):
        user.user_permissions.add(*permissions)


class Migration(migrations.Migration):

    dependencies = [
        ("simplelabel", "0021_alter_dataset_dataset_max_polls"),
        ("admin", "0003_logentry_add_action_flag_choices"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="NewApiKey",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("api_key_name", models.CharField(max_length=100, unique=True)),
                ("api_key_hash", models.CharField(editable=False, max_length=64, unique=True)),
                ("api_key_hint", models.CharField(editable=False, max_length=12)),
                ("api_key_active", models.BooleanField(default=True)),
                ("api_key_expires", models.DateTimeField(blank=True, null=True)),
                ("api_key_created", models.DateTimeField(auto_now_add=True)),
                ("api_key_last_used", models.DateTimeField(editable=False, null=True)),
            ],
        ),
        # The keys cannot be restored, so there is no way back
        migrations.RunPython(copy_keys),
        migrations.DeleteModel(name="ApiKey"),
        migrations.RenameModel(old_name="NewApiKey", new_name="ApiKey"),
        migrations.CreateModel(
            name="FailedLogin",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("source", models.CharField(max_length=32)),
                ("date", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "indexes": [models.Index(fields=["source", "date"], name="failed_login_source_date")],
            },
        ),
        migrations.AddField(
            model_name="poll",
            name="poll_source",
            field=models.CharField(blank=True, default="", editable=False, max_length=32),
        ),
        migrations.AddField(
            model_name="poll",
            name="poll_session",
            field=models.CharField(editable=False, max_length=32, null=True),
        ),
        migrations.RunPython(hash_sources),
        migrations.AddIndex(
            model_name="poll",
            index=models.Index(fields=["poll_source", "poll_date"], name="poll_source_date"),
        ),
        migrations.AddIndex(
            model_name="poll",
            index=models.Index(fields=["poll_session"], name="poll_session"),
        ),
        migrations.AddConstraint(
            model_name="poll",
            constraint=models.UniqueConstraint(fields=("poll_image", "poll_session"), name="one_poll_per_image_and_session"),
        ),
        migrations.AlterModelOptions(
            name="dataset",
            options={"permissions": (
                ("upload_images", "Can upload images on the website"),
                ("export_results", "Can download the results on the website"),
            )},
        ),
        migrations.RunPython(keep_permissions),
    ]
