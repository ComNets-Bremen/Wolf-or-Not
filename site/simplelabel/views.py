from django.shortcuts import render, get_object_or_404, get_list_or_404
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse, FileResponse, Http404
from django.urls import reverse

from django.views.generic.edit import FormView
from django.views.generic import DetailView
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.core import signing

from django.db import IntegrityError, transaction
from django.db.models import Count, F
from django.utils import timezone

from django.conf import settings

from collections import Counter

import logging
import random
import re
import secrets

from PIL import Image as PI
from PIL import ImageOps as PIO

from io import BytesIO

from .forms import FileFieldForm, PollForm, DownloadForm

from .cleanup import cleanup_if_due
from .imagecheck import ImageTooLarge, open_image
from .models import Image, Dataset, Class, Property, Poll, ApiKey
from .sources import client_ip, source_hash

import numpy as np

import datetime

logger = logging.getLogger(__name__)

MAX_STANDARD_IMG_SIZE = 400

def expand2square(pil_img, background_color):
    width, height = pil_img.size
    if width == height:
        return pil_img
    elif width > height:
        result = PI.new(pil_img.mode, (width, width), background_color)
        result.paste(pil_img, (0, (width - height) // 2))
        return result
    else:
        result = PI.new(pil_img.mode, (height, height), background_color)
        result.paste(pil_img, ((height - width) // 2, 0))
        return result


def index(request):
    return render(request, 'simplelabel/index.html')

## Redirect app from / to here
def redirect_to_here(request):
    return HttpResponseRedirect(reverse("index"))


"""
Show some simple statistics of the data currently being labeled
"""
def get_statistics(request):
    p = Image.objects.filter(image_dataset__dataset_active=True).annotate(num_polls=Count("poll", distinct=True)).order_by("-num_polls").values_list("num_polls", "image_uuid")

    values = [i[0] for i in p]

    frequencies = Counter(values).most_common()
    frequencies.sort(key = lambda x : x[1], reverse=False)
    freq_list_dict = []

    sufficient_polls_2 = 0
    sufficient_polls_3 = 0

    for f in frequencies:
        # count number of images with at least 3 polls
        if f[0] >= 3:
            sufficient_polls_3 += f[1]
        if f[0] >= 2:
            sufficient_polls_2 += f[1]
        freq_list_dict.append({
                "number_polls" : f[0],
                "number_images" : f[1],
                "percentage_images" : round(f[1] / len(p) * 100.0, 2),
                })

    freq_list_dict = sorted(freq_list_dict, key=lambda d: d["number_polls"])

    data = {
            "image_count" : Image.objects.filter(image_dataset__dataset_active=True).count(),
            "datasets"    : Dataset.objects.filter(dataset_active=True),
            "poll_count" : Poll.objects.filter(poll_image__image_dataset__dataset_active=True).count(),
            "mean_count_image" : round(np.mean(values),2) if len(values) else 0,
            "max_count_image" : np.max(values) if len(values) else 0,
            "min_count_image" : np.min(values) if len(values) else 0,
            "median_count_image" : np.median(values) if len(values) else 0,
            "frequencies" : frequencies,
            "freq_list_dict" : freq_list_dict,
            "percent_done_3" : round(sufficient_polls_3/len(p)*100, 1) if len(p) else 0,
            "percent_done_2" : round(sufficient_polls_2/len(p)*100, 1) if len(p) else 0,
            }


    return render(request, 'simplelabel/statistics.html', data)


"""
Show the requested image and make sure it is something which can be shown in the Webbrowser
"""
def get_image(request, uuid, max_size=MAX_STANDARD_IMG_SIZE, only_downscale=False, force_squared=True):
    entry = get_object_or_404(Image.objects.select_related("image_dataset"), image_uuid=uuid)

    authenticated = request.user.is_authenticated

    if not authenticated and "HTTP_AUTHORIZATION" in request.META:
        auth_header = request.META["HTTP_AUTHORIZATION"].split()
        if len(auth_header) != 2 or auth_header[0] != "Token" or not ApiKey.find(auth_header[1]):
            return HttpResponse("Invalid token", status=401, headers={"WWW-Authenticate": "Token"})
        authenticated = True

    # Deactivating a dataset also hides its images
    if not authenticated and not entry.image_dataset.dataset_active:
        raise Http404()

    if not authenticated and (max_size is None or max_size > MAX_STANDARD_IMG_SIZE):
        max_size=MAX_STANDARD_IMG_SIZE

    try:
        with open_image(entry.image) as im:
            si = im.convert("RGB")
    except (ImageTooLarge, PI.DecompressionBombError, OSError, SyntaxError, ValueError) as e:
        # Files from before the check during the upload
        logger.warning("Cannot show image %s: %r", uuid, e)
        raise Http404()

    if max_size:
        if only_downscale:
            si.thumbnail((max_size, max_size))
        else:
            si = PIO.contain(si, (max_size, max_size))

    if force_squared:
        si = expand2square(si, (211, 211, 211))

    out = BytesIO()
    si.save(out, format="JPEG")
    out.seek(0)

    return FileResponse(out, content_type="image/jpeg")

"""
Simple detail view class for administrative reasons
"""
class ImageDetailView(LoginRequiredMixin, DetailView):
    model = Image
    slug_field = 'image_uuid'
    slug_url_kwarg = 'uuid'


"""
View to upload additional images
"""
class UploadImagesView(LoginRequiredMixin, PermissionRequiredMixin, FormView):
    form_class = FileFieldForm
    template_name = "simplelabel/upload.html"
    permission_required = "simplelabel.upload_images"
    extra_context = {
        "max_image_mb": settings.MAX_IMAGE_BYTES / 2**20,
        "max_image_megapixels": settings.MAX_IMAGE_PIXELS / 10**6,
    }

    def get_success_url(self):
        return reverse('upload_images')

    def form_valid(self, form):
        for file in form.cleaned_data["image"]:
            Image.store(file, form.cleaned_data["image_dataset"])
        return super().form_valid(form)


"""
The poll view: Get a random image, show it and store the poll results to the
database.

Each shown image comes with a signed ticket, which belongs to the browser session. A vote
is only accepted together with it, and only once.
"""
class PollImageView(FormView):
    form_class = PollForm
    ticket_signer = signing.TimestampSigner(salt="simplelabel.poll")

    def get_session_id(self):
        if "poll_session" not in self.request.session:
            self.request.session["poll_session"] = secrets.token_hex(16)
        return self.request.session["poll_session"]

    def get_template_names(self):
        if self.have_images:
            return ["simplelabel/poll.html"]
        return["simplelabel/no_images.html"]

    def get_random_image(self):
        images = Image.objects.filter(image_dataset__dataset_active=True)
        images = images.exclude(pk__in=Poll.objects.filter(
            poll_session=self.get_session_id()).values("poll_image"))
        images = images.annotate(num_polls=Count("poll"))
        images = images.filter(num_polls__lt=F("image_dataset__dataset_max_polls"))
        pks = images.order_by("num_polls").values_list("pk", flat=True)
        if len(pks) == 0:
            return None
        if settings.POLL_USE_BETAVARIATE:
            pk = pks[round(random.betavariate(settings.BETAVARIATE_ALPHA, settings.BETAVARIATE_BETA) * (len(pks)-1))]
        else:
            pk = random.choice(pks)
        return Image.objects.get(pk=pk)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        random_img = self.get_random_image()
        self.have_images = random_img is not None
        if random_img:
            context["ticket"] = self.ticket_signer.sign_object(
                [str(random_img.pk), self.get_session_id()])

        context["classes"] = Class.objects.filter(class_is_visible=True)
        context["image"] = random_img
        context["percent_done"] = Dataset.get_average_percentage_done()
        return context

    def get_success_url(self):
        return reverse('poll')

    def form_valid(self, form):
        button = [c for c in self.request.POST if c.startswith("submit_")]
        if len(button) != 1 or not re.fullmatch(r"submit_[0-9]{1,5}", button[0]):
            return HttpResponse("Invalid Button", status=400)
        cls = Class.objects.filter(class_id=int(button[0].split("_")[1]), class_is_visible=True).first()
        if cls is None:
            return HttpResponse("Invalid class", status=400)

        try:
            image_uuid, session_id = self.ticket_signer.unsign_object(
                self.request.POST.get("ticket", ""), max_age=settings.POLL_TICKET_SECONDS)
        except signing.BadSignature:
            image_uuid = session_id = None
        image = Image.objects.filter(pk=image_uuid, image_dataset__dataset_active=True).first() \
            if session_id and session_id == self.request.session.get("poll_session") else None
        if image is None:
            form.add_error(None, "Your vote was not counted, as the page was too old. "
                                 "Please continue with this image.")
            return self.form_invalid(form)

        if image.get_number_polls() >= image.image_dataset.dataset_max_polls:
            # Others were faster
            return super().form_valid(form)

        ip = client_ip(self.request)
        source = source_hash(ip)
        since = timezone.now() - datetime.timedelta(seconds=settings.POLL_LIMIT_SECONDS)
        if Poll.objects.filter(poll_source=source, poll_date__gt=since).count() >= settings.POLL_LIMIT_COUNT:
            return HttpResponse("Too many votes from your network. Please try again in a few minutes.",
                                status=429, headers={"Retry-After": str(settings.POLL_LIMIT_SECONDS)})

        try:
            with transaction.atomic():
                p = Poll.objects.create(poll_ip=ip, poll_source=source, poll_session=session_id,
                                        poll_image=image)
                p.poll_class.set((cls,))
                p.poll_property.set(form.cleaned_data["properties"])
        except IntegrityError:
            # This session has already voted for this image, for example by using the back
            # button. The first vote counts.
            pass
        cleanup_if_due()
        return super().form_valid(form)

"""
Download the wolf images

TODO: A lot of optimization...
"""
class DownloadView(LoginRequiredMixin, PermissionRequiredMixin, FormView):
    permission_required = "simplelabel.export_results"
    form_class = DownloadForm
    template_name = "simplelabel/download.html"

    def get_success_url(self):
        return reverse('download_results')

    def form_valid(self, form):
        datasets = get_list_or_404(Dataset, id__in=form.cleaned_data["datasets"])
        min_num_polls = form.cleaned_data["num_polls"]

        related_images = Image.objects.all().annotate(num_polls=Count("poll", distinct=True)).filter(num_polls__gte=min_num_polls, image_dataset__in=datasets)

        classes = { cls[0]: (cls[1], cls[2]) for cls in Class.objects.all().values_list('id', 'class_name', 'class_id')}
        properties = { prop[0]: prop[1] for prop in Property.objects.all().values_list('id', 'property_name')}

        server = self.request.get_host()

        ret = {}
        ret["export_datetime"] = datetime.datetime.now()
        ret["export_server"] = server
        ret["images"] = []
        ret["classes"] = [{"class_name" : cls[0], "class_id" : cls[1]} for cls in Class.objects.all().values_list('class_name', 'class_id')]
        ret["properties"] = [p[0] for p in Property.objects.all().values_list('property_name')]

        for image in related_images:
            img = {}
            img["image_name"]    = image.get_filename()
            img["image_uuid"]    = image.image_uuid
            img["image_url"]     = server + image.get_image_url()
            img["image_dataset"] = image.image_dataset.dataset_name
            img["image_original_name"] = image.image_original_name
            img["polls"] = []
            num_class_ids = []
            for poll in Poll.objects.filter(poll_image=image).prefetch_related('poll_class', 'poll_property'):
                d = {}
                cls = poll.poll_class.first()
                if cls is None:
                    # The class of this vote was deleted
                    continue
                d["class"] = cls.class_name
                d["class_id"] = cls.class_id
                num_class_ids.append(cls.class_id)
                d["properties"] = [p.property_name for p in poll.poll_property.all()]
                img["polls"].append(d)

            class_id_counts = {ids:num_class_ids.count(ids)/len(num_class_ids) for ids in num_class_ids}
            img["relative_class_voting"] = class_id_counts

            ret["images"].append(img)

        response = JsonResponse(ret)
        response['Content-Disposition'] = 'attachment; filename=export.json'
        return response

