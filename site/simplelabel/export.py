"""
Results as dictionaries, used by the download page and by the API
"""
from .models import Class, Property

# For select_related("image_dataset").prefetch_related(*EXPORT_PREFETCH)
EXPORT_PREFETCH = ("poll_set__poll_class", "poll_set__poll_property")


def export_labels():
    return {
        "classes": list(Class.objects.values("class_name", "class_id")),
        "properties": list(Property.objects.values_list("property_name", flat=True)),
    }


def export_image(image, server):
    polls = []
    for poll in image.poll_set.all():
        classes = poll.poll_class.all()
        if not classes:
            # The class of this vote was deleted
            continue
        polls.append({
            "class": classes[0].class_name,
            "class_id": classes[0].class_id,
            "properties": [p.property_name for p in poll.poll_property.all()],
        })
    ids = [p["class_id"] for p in polls]
    return {
        "image_name": image.get_filename(),
        "image_uuid": image.image_uuid,
        "image_url": server + image.get_image_url(),
        "image_dataset": image.image_dataset.dataset_name,
        "image_original_name": image.image_original_name,
        "image_external_id": image.image_external_id,
        "polls": polls,
        "relative_class_voting": {i: ids.count(i) / len(ids) for i in ids},
    }
