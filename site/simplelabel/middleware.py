from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden


class UploadGuardMiddleware:
    """
    Reject uploads before the body is read. Otherwise, the CSRF check would write the
    files of anonymous users to the disk. Has to be listed before CsrfViewMiddleware
    and needs the user, which is available as process_view is called after all
    middlewares have seen the request.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        # The API does its own checks before it reads the body
        if request.content_type != "multipart/form-data" or getattr(view_func, "csrf_exempt", False):
            return None
        if not request.user.is_authenticated:
            return HttpResponseForbidden("Please login first")
        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length > settings.MAX_REQUEST_BYTES:
            return HttpResponse("The upload is too large", status=413)
        return None
