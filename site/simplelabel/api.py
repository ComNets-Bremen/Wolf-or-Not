"""
API for programs, see README.md. The key decides on the access, a login is ignored. The
key is always checked before the body of a request is read.
"""
import hashlib
import logging
import uuid as uuid_module
from functools import wraps

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import Count
from django.http import FileResponse, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from .export import EXPORT_PREFETCH, export_image, export_labels
from .imagecheck import check_image
from .models import ApiKey, Dataset, Image

logger = logging.getLogger(__name__)

PAGE_SIZE = 100
MAX_PAGE_SIZE = 500


class ApiError(Exception):
    def __init__(self, status, message, **headers):
        self.status, self.message, self.headers = status, message, headers


def api_view(method):
    def decorator(view):
        @csrf_exempt        # There are no cookies involved
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            try:
                header = request.META.get("HTTP_AUTHORIZATION", "").split()
                key = ApiKey.find(header[1]) if len(header) == 2 and header[0] == "Token" else None
                if key is None:
                    raise ApiError(401, "Invalid or missing API key", **{"WWW-Authenticate": "Token"})
                if key.api_key_legacy:
                    raise ApiError(403, "This key is from an older version. Please create a new one")
                if request.method != method:
                    raise ApiError(405, f"Use {method}", Allow=method)
                return view(request, key, *args, **kwargs)
            except ApiError as e:
                return JsonResponse({"error": e.message}, status=e.status, headers=e.headers)
        return wrapper
    return decorator


def require(key, dataset, right):
    """
    Datasets which the key cannot read look like missing ones
    """
    rights = key.rights(dataset) if dataset else set()
    if right not in rights:
        if "read" in rights:
            raise ApiError(403, f"The key has no {right} access to this dataset")
        raise ApiError(404, "Not found")


def get_image(key, uuid, right):
    image = Image.objects.select_related("image_dataset").filter(pk=uuid).first()
    require(key, image and image.image_dataset, right)
    return image


def number(request, name, default, low, high):
    try:
        value = int(request.GET.get(name, default))
    except ValueError:
        value = None
    if value is None or not low <= value <= high:
        raise ApiError(400, f"{name} has to be a number from {low} to {high}")
    return value


@api_view("GET")
def datasets(request, key):
    result = []
    for dataset in Dataset.objects.order_by("pk"):
        rights = key.rights(dataset)
        if rights:
            result.append({
                "id": dataset.pk,
                "name": dataset.dataset_name,
                "active": dataset.dataset_active,
                "max_polls": dataset.dataset_max_polls,
                "images": dataset.get_number_images(),
                "rights": sorted(rights),
            })
    return JsonResponse({"datasets": result})


@api_view("GET")
def images(request, key):
    found = Image.objects.filter(image_dataset__in=key.readable_datasets())
    if "dataset" in request.GET:
        dataset = Dataset.objects.filter(pk=number(request, "dataset", 0, 0, 2**31)).first()
        require(key, dataset, "read")
        found = found.filter(image_dataset=dataset)
    min_polls = number(request, "min_polls", 0, 0, 2**15)
    if min_polls:
        found = found.annotate(num_polls=Count("poll")).filter(num_polls__gte=min_polls)
    if request.GET.get("cursor"):
        try:
            found = found.filter(pk__gt=uuid_module.UUID(request.GET["cursor"]))
        except ValueError:
            raise ApiError(400, "Invalid cursor")
    limit = number(request, "limit", PAGE_SIZE, 1, MAX_PAGE_SIZE)

    found = found.order_by("pk").select_related("image_dataset").prefetch_related(*EXPORT_PREFETCH)
    page = list(found[:limit + 1])
    server = request.get_host()
    return JsonResponse({
        **export_labels(),
        "images": [export_image(image, server) for image in page[:limit]],
        "next_cursor": page[limit - 1].pk if len(page) > limit else None,
    })


@api_view("POST")
def upload(request, key, dataset_id):
    dataset = Dataset.objects.filter(pk=dataset_id).first()
    require(key, dataset, "write")
    if request.content_type != "multipart/form-data":
        raise ApiError(415, "Use multipart/form-data")
    # Some space for the other fields
    if int(request.META.get("CONTENT_LENGTH") or 0) > settings.MAX_IMAGE_BYTES + 2**16:
        raise ApiError(413, "The image is too large")

    external_id = request.POST.get("external_id", "")
    if not 0 < len(external_id) <= 100 or not external_id.isprintable():
        raise ApiError(400, "external_id is required, with up to 100 printable characters")
    files = request.FILES.getlist("image")
    if len(files) != 1:
        raise ApiError(400, "Exactly one image is required")
    file = files[0]
    if len(file.name) > 100:
        raise ApiError(400, "The file name is too long")
    try:
        file.checked_extension = check_image(file)
    except ValidationError as e:
        raise ApiError(400, e.messages[0])
    checksum = hashlib.file_digest(file, "sha256").hexdigest()
    file.seek(0)

    known = Image.objects.filter(image_dataset=dataset, image_external_id=external_id)
    image, created = known.first(), False
    if image is None:
        try:
            image = Image.store(file, dataset, image_external_id=external_id, image_sha256=checksum)
            created = True
        except IntegrityError:
            # The same image was uploaded at the same time
            image = known.first()
            if image is None:
                raise
    if image.image_sha256 != checksum:
        raise ApiError(409, "There is another image with this external_id")
    return JsonResponse({"image_uuid": image.pk, "external_id": external_id},
                        status=201 if created else 200)


@api_view("DELETE")
def delete(request, key, uuid):
    image = get_image(key, uuid, "delete")
    logger.warning("API key %s deletes image %s (%s)", key, uuid, image)
    image.delete()
    return HttpResponse(status=204)


@api_view("GET")
def original(request, key, uuid):
    """
    The unchanged file, the web page converts it to JPEG
    """
    image = get_image(key, uuid, "read")
    try:
        file = image.image.open("rb")
    except FileNotFoundError:
        raise ApiError(404, "The file is missing")
    return FileResponse(file, as_attachment=True, filename=image.get_filename())
