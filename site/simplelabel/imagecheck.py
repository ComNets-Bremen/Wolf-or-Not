"""
Checks for uploaded images. Everything which is stored passes check_image().
"""
import os
import warnings

from django.conf import settings
from django.core.exceptions import ValidationError

from PIL import Image as PI

# Pillow format -> extension of the stored file. Several cameras write MPO, which
# is a JPEG with additional previews.
FORMATS = {"JPEG": ".jpg", "MPO": ".jpg", "PNG": ".png"}

# Images which were uploaded before version 0.2.0 can have other formats
DISPLAY_FORMATS = ("JPEG", "PNG", "GIF", "BMP", "WEBP", "TIFF")


class ImageTooLarge(Exception):
    pass


def open_image(file, formats=DISPLAY_FORMATS):
    """
    Open an image and check the number of pixels before anything is decoded
    """
    with warnings.catch_warnings():
        # The limit below replaces the one of Pillow
        warnings.simplefilter("ignore", PI.DecompressionBombWarning)
        image = PI.open(file, formats=formats)
    if image.width * image.height > settings.MAX_IMAGE_PIXELS:
        image.close()
        raise ImageTooLarge()
    return image


def check_image(file):
    """
    Decode the complete image. Raises a ValidationError if it cannot be used,
    otherwise returns the extension which fits to the content.
    """
    name = os.path.basename(file.name)
    if file.size > settings.MAX_IMAGE_BYTES:
        raise ValidationError(
            f"{name}: The file is larger than {settings.MAX_IMAGE_BYTES / 2**20:g} MB")
    try:
        file.seek(0)
        with open_image(file, formats=("JPEG", "PNG")) as image:
            image.load()
            extension = FORMATS[image.format]
    except (ImageTooLarge, PI.DecompressionBombError):
        raise ValidationError(
            f"{name}: The image has more than {settings.MAX_IMAGE_PIXELS / 1e6:g} megapixels")
    except Exception:
        # Pillow raises many different exceptions for broken files
        raise ValidationError(f"{name}: This is not a valid JPEG or PNG image")
    file.seek(0)
    return extension
