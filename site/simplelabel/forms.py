from django import forms
from django.templatetags.static import static
from django.db.models import Count, Max


from .imagecheck import check_image
from .models import Image, Property, Dataset

class MultipleImageInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.FileField):
    """
    Django checks only the last file of a field, so check every single one here
    """
    widget = MultipleImageInput(attrs={"accept": "image/jpeg,image/png"})

    def clean(self, data, initial=None):
        files = data if isinstance(data, (list, tuple)) else [data]
        result = [super(MultipleImageField, self).clean(f, initial) for f in files or [None]]
        for file in result:
            file.checked_extension = check_image(file)
        return result


class FileFieldForm(forms.Form):
    image_dataset = forms.ModelChoiceField(queryset=Dataset.objects.all())
    image = MultipleImageField(max_length=100)

    class Media:
        js = (static('js/upload_form.js'),)

class PollForm(forms.Form):
    def __init__(self, *args, **kwargs):
        super(PollForm, self).__init__(*args, **kwargs)
        props = Property.objects.all().values_list("id", "property_name")

        self.fields["properties"] = forms.MultipleChoiceField(
            required=False,
            widget=forms.CheckboxSelectMultiple,
            choices=props,
            )

class DownloadForm(forms.Form):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        dataset_ids = Image.objects.all().values("image_dataset").distinct()
        choices = Dataset.objects.filter(id__in=dataset_ids).values_list("id", "dataset_name")

        max_polls = Image.objects.annotate(num_polls=Count("poll", distinct=True)).aggregate(Max("num_polls"))["num_polls__max"] or 0
        num_polls = [(i, "At least "+str(i) + " polls") for i in range(max_polls+1)]


        self.fields["datasets"] = forms.MultipleChoiceField(
                label="Use these datasets",
                required=True,
                widget=forms.CheckboxSelectMultiple,
                choices=choices,
                )

        self.fields["num_polls"] = forms.IntegerField(
                min_value=0,
                label="Min number of polls",
                required = True,
                widget=forms.Select(choices=num_polls),
                )
