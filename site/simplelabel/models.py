from django.db import IntegrityError, models, transaction
from django.utils import timezone
from django.utils.text import slugify
from django.dispatch import receiver
from django.urls import reverse
from django.db.models import Subquery

from django.utils.html import mark_safe

import hashlib
import os
import secrets
import uuid
from datetime import timedelta

class Class(models.Model):
    class_name          = models.CharField(max_length=100)
    class_id            = models.PositiveSmallIntegerField(unique=True)
    class_description   = models.TextField(blank=True)
    class_color         = models.CharField(max_length=12, default="00FF00")
    class_is_visible    = models.BooleanField(default=True)

    # Tries to automatically find the best color for the font
    def get_class_font_color(self):
        hex_color = self.class_color[1:]
        r, g, b =  tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4))
        if round(((r*299)+(g*587)+(b*114))/1000) > 125:
            # black
            return "#000000"
        else:
            # white
            return "#FFFFFF"

    def get_class_background_color(self):
        if self.class_color.startswith("#"):
            return self.class_color
        else:
            return f"#{self.class_color}"

    class Meta:
        ordering = ("class_id",)

    def __str__(self):
        return str(self.class_id) + ": " + self.class_name + (" 👁" if self.class_is_visible else "")

class Property(models.Model):
    property_name       = models.CharField(max_length=100)
    property_description= models.TextField(blank=True)

    def __str__(self):
        return self.property_name

class Dataset(models.Model):
    dataset_name        = models.CharField(max_length=100, unique=True)
    dataset_active      = models.BooleanField(default=True)
    dataset_max_polls   = models.PositiveSmallIntegerField(default=100)

    class Meta:
        permissions = (
            ("upload_images", "Can upload images on the website"),
            ("export_results", "Can download the results on the website"),
        )

    def get_number_images(self):
        return Image.objects.filter(image_dataset=self).count()
    get_number_images.short_description = "Number of images"

    def get_number_polls(self):
        return Poll.objects.filter(poll_image__image_dataset=self).count()
    get_number_polls.short_description = "Number of polls"

    def get_percentage_done(self):
        if self.dataset_max_polls > 0 and self.get_number_images() > 0:
            return (self.get_number_polls() / (self.dataset_max_polls * self.get_number_images()))*100.0
        return 0.0
    get_percentage_done.short_description = "Percentage done"

    def __str__(self):
        return self.dataset_name + " " + (u"✓" if self.dataset_active else u"✗")

    @staticmethod
    def get_average_percentage_done():
        ds = Dataset.objects.filter(dataset_active=True).all()
        s = 0.0
        for d in ds:
            s += d.get_percentage_done()
        if len(ds):
            return s / len(ds)
        return 0

class Image(models.Model):
    image           = models.ImageField(
            upload_to="images/%Y/%m/%d/",
            height_field="image_height",
            width_field="image_width")
    image_original_name = models.CharField(max_length=100, default="")
    image_uuid      = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    image_width     = models.PositiveIntegerField(blank=True)
    image_height    = models.PositiveIntegerField(blank=True)
    image_dataset   = models.ForeignKey("Dataset", on_delete=models.CASCADE)
    # Only for images uploaded via the API: Repeating an upload does not create a copy
    image_external_id = models.CharField(max_length=100, null=True, editable=False)
    image_sha256    = models.CharField(max_length=64, blank=True, default="", editable=False)

    def __str__(self):
        if len(self.image_original_name):
            return str(self.image_dataset) + ": " + self.image_original_name
        else:
            return str(self.image_dataset) + ": " + self.image.name

    def get_image_url(self):
        return reverse("get_image", kwargs={"uuid" : self.image_uuid})

    def get_original_image_url(self):
        return reverse("get_original_image", kwargs={"uuid" : self.image_uuid})

    def get_image_detail_url(self):
        return reverse("get_image_details", kwargs={"uuid" : self.image_uuid})

    def get_filename(self):
        return os.path.basename(self.image.name)

    def get_number_polls(self):
        return Poll.objects.filter(poll_image=self).count()

    def image_preview(self):
        return mark_safe('<img src = "{url}" width = "300"/>'.format(
             url = self.get_image_url()
         ))

    @classmethod
    def store(cls, file, dataset, **fields):
        """
        Store a file which was checked by check_image. Its extension fits to the
        content, as the one of the original name can be anything.
        """
        name = os.path.basename(file.name)
        file.name = os.path.splitext(name)[0] + file.checked_extension
        image = cls(image=file, image_original_name=name, image_dataset=dataset, **fields)
        try:
            with transaction.atomic():
                image.save(force_insert=True)
        except IntegrityError:
            # The file is written before the database
            image.image.delete(save=False)
            raise
        return image

    class Meta:
        ordering = ("image",)
        constraints = (
            models.UniqueConstraint(fields=("image_dataset", "image_external_id"),
                                    name="unique_external_id_per_dataset"),
        )

class Poll(models.Model):
    poll_date = models.DateTimeField(auto_now_add=True, blank=True)
    poll_ip   = models.GenericIPAddressField(blank=True, null=True)
    poll_image= models.ForeignKey("Image", on_delete=models.CASCADE)
    poll_class= models.ManyToManyField("Class", blank=True)
    poll_property=models.ManyToManyField("Property", blank=True)
    # Keyed hash of the address, remains when poll_ip is removed
    poll_source = models.CharField(max_length=32, blank=True, default="", editable=False)
    # Random id of the browser session, empty for votes from before version 0.2.0
    poll_session= models.CharField(max_length=32, null=True, editable=False)

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=("poll_image", "poll_session"),
                                    name="one_poll_per_image_and_session"),
        )
        indexes = (
            models.Index(fields=("poll_source", "poll_date"), name="poll_source_date"),
            models.Index(fields=("poll_session",), name="poll_session"),
        )

    def __str__(self):
        return f"Poll on image {self.poll_image} -> {self.poll_class.first()}"

# API Keys for direct data access

class ApiKey(models.Model):
    """
    Only the hash is stored. The keys are random and long, so there is no need for a
    slow password hash.
    """
    PREFIX = "won_"

    api_key_name        = models.CharField(max_length=100, unique=True)
    api_key_hash        = models.CharField(max_length=64, unique=True, editable=False)
    api_key_hint        = models.CharField(max_length=12, editable=False)
    api_key_active      = models.BooleanField(default=True)
    api_key_expires     = models.DateTimeField(null=True, blank=True)
    api_key_created     = models.DateTimeField(auto_now_add=True)
    api_key_last_used   = models.DateTimeField(null=True, editable=False)
    api_key_read_all    = models.BooleanField(
            "Read all datasets", default=False,
            help_text="Images and votes of all datasets, including inactive and future ones")
    # Keys from before version 0.3.0: Original images of all datasets, but no API
    api_key_legacy      = models.BooleanField("Only original images", default=False, editable=False)

    def readable_datasets(self):
        if self.api_key_read_all:
            return Dataset.objects.all()
        return Dataset.objects.filter(apikeyaccess__api_key=self, apikeyaccess__can_read=True)

    def rights(self, dataset):
        """
        Subset of read, write and delete
        """
        access = self.apikeyaccess_set.filter(dataset=dataset).first()
        rights = {r for r in ("read", "write", "delete") if access and getattr(access, f"can_{r}")}
        return rights | {"read"} if self.api_key_read_all else rights

    @staticmethod
    def hash_key(key):
        try:
            # Keys from before version 0.2.0
            key = str(uuid.UUID(key))
        except ValueError:
            pass
        return hashlib.sha256(key.encode()).hexdigest()

    def set_new_key(self):
        """
        Returns the key, which cannot be read later
        """
        key = self.PREFIX + secrets.token_urlsafe(32)
        self.api_key_hash = self.hash_key(key)
        self.api_key_hint = key[:8]
        return key

    @classmethod
    def find(cls, key):
        """
        Returns the ApiKey object for a valid key or None
        """
        now = timezone.now()
        found = cls.objects.filter(api_key_hash=cls.hash_key(key), api_key_active=True).first()
        if found is None or found.api_key_expires and found.api_key_expires <= now:
            return None
        # Do not write to the database for every single image
        if found.api_key_last_used is None or now - found.api_key_last_used > timedelta(minutes=5):
            cls.objects.filter(pk=found.pk).update(api_key_last_used=now)
        return found

    def __str__(self):
        return str(self.api_key_name)


class ApiKeyAccess(models.Model):
    api_key     = models.ForeignKey("ApiKey", on_delete=models.CASCADE)
    dataset     = models.ForeignKey("Dataset", on_delete=models.CASCADE)
    can_read    = models.BooleanField("Read images and votes", default=False)
    can_write   = models.BooleanField("Upload images", default=False)
    can_delete  = models.BooleanField("Delete images and their votes", default=False)

    class Meta:
        verbose_name = "access to a dataset"
        verbose_name_plural = "access to datasets"
        constraints = (
            models.UniqueConstraint(fields=("api_key", "dataset"), name="one_access_per_key_and_dataset"),
        )

    def __str__(self):
        return f"{self.api_key} -> {self.dataset}"


class FailedLogin(models.Model):
    source  = models.CharField(max_length=32)
    date    = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = (models.Index(fields=("source", "date"), name="failed_login_source_date"),)


# Receiver functions

@receiver(models.signals.post_delete, sender=Image)
def auto_delete_file_on_delete(sender, instance, **kwargs):
    """
    Deletes file from filesystem
    when corresponding `Image` object is deleted.
    """
    if instance.image:
        if os.path.isfile(instance.image.path):
            os.remove(instance.image.path)

@receiver(models.signals.pre_save, sender=Image)
def auto_delete_file_on_change(sender, instance, **kwargs):
    """
    Deletes old file from filesystem
    when corresponding `Image` object is updated
    with new file.
    """
    if len(instance.image_original_name) == 0:
        instance.image_original_name = instance.image.name


    if not instance.pk:
        return False

    try:
        old_file = Image.objects.get(pk=instance.pk).image
    except Image.DoesNotExist:
        return False

    new_file = instance.image
    if not old_file == new_file:
        if os.path.isfile(old_file.path):
            os.remove(old_file.path)
