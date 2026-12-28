from django.contrib import admin, messages
from django.shortcuts import render

from .models import Class, Property, Dataset, Image, Poll, ApiKey, ApiKeyAccess
from .sources import parse_ip, source_hash

@admin.register(Class)
class ClassAdmin(admin.ModelAdmin):
    readonly_fields = ("get_class_font_color",)
    pass

@admin.register(Image)
class ImageAdmin(admin.ModelAdmin):
    readonly_fields = ("image", "image_height", "image_width", "image_uuid", "get_image_url", "get_number_polls", "image_original_name", "image_preview")
    list_filter = ("image_dataset",)
    list_display = ("__str__", "get_number_polls",)

@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    pass


@admin.register(Dataset)
class DatasetAdmin(admin.ModelAdmin):
    list_display = ('dataset_name', 'dataset_active', 'get_number_images', 'dataset_max_polls', 'get_number_polls', 'get_percentage_done')
    readonly_fields = ('get_number_images', 'get_number_polls', 'get_percentage_done')


@admin.register(Poll)
class PollAdmin(admin.ModelAdmin):
    readonly_fields = ("poll_date", "poll_source", "poll_session")
    list_filter = ('poll_image__image_dataset', 'poll_date')
    list_display = ("__str__", "poll_date", "poll_ip", "short_source", "short_session")
    list_select_related = ("poll_image__image_dataset",)
    search_fields = ("poll_source", "poll_session")
    search_help_text = "IP address, source or session"
    actions = ("delete_same_source", "delete_same_session")

    @admin.display(description="Source", ordering="poll_source")
    def short_source(self, poll):
        return poll.poll_source[:8]

    @admin.display(description="Session", ordering="poll_session")
    def short_session(self, poll):
        return (poll.poll_session or "")[:8]

    def get_search_results(self, request, queryset, search_term):
        # Also finds votes whose address was already removed
        if parse_ip(search_term):
            return queryset.filter(poll_source=source_hash(search_term.strip())), False
        return super().get_search_results(request, queryset, search_term)

    def _delete_related(self, request, queryset, field, action):
        """
        Delete all votes which share the value of a field with the selected ones
        """
        values = set(queryset.order_by().values_list(field, flat=True)) - {None, ""}
        polls = Poll.objects.filter(**{f"{field}__in": values})
        if not values:
            self.message_user(request, "This information is not available for the selected votes",
                              messages.WARNING)
            return None
        if "confirm" in request.POST:
            count = polls.count()
            # The history has one entry per group, not one per vote
            for value in values:
                first = polls.filter(**{field: value}).first()
                if first:
                    self.log_deletions(request, Poll.objects.filter(pk=first.pk))
            polls.delete()
            self.message_user(request, f"{count} votes were deleted", messages.SUCCESS)
            return None
        return render(request, "admin/simplelabel/poll/delete_related.html", {
            **self.admin_site.each_context(request),
            "title": "Delete votes",
            "opts": self.model._meta,
            "count": polls.count(),
            "images": polls.values("poll_image").distinct().count(),
            "groups": len(values),
            "kind": "sources" if field == "poll_source" else "sessions",
            "selected": queryset.values_list("pk", flat=True),
            "action": action,
        })

    @admin.action(description="Delete ALL votes of the same source (IP address)", permissions=["delete"])
    def delete_same_source(self, request, queryset):
        return self._delete_related(request, queryset, "poll_source", "delete_same_source")

    @admin.action(description="Delete ALL votes of the same browser session", permissions=["delete"])
    def delete_same_session(self, request, queryset):
        return self._delete_related(request, queryset, "poll_session", "delete_same_session")


class ApiKeyAccessInline(admin.TabularInline):
    model = ApiKeyAccess
    extra = 1


@admin.register(ApiKey)
class ApiKeyAdmin(admin.ModelAdmin):
    list_display = ("api_key_name", "api_key_hint", "api_key_active", "api_key_read_all", "api_key_legacy",
                    "api_key_expires", "api_key_last_used")
    inlines = (ApiKeyAccessInline,)
    readonly_fields = ("api_key_hint", "api_key_legacy", "api_key_created", "api_key_last_used")

    def save_model(self, request, obj, form, change):
        key = None if change else obj.set_new_key()
        super().save_model(request, obj, form, change)
        if key:
            self.message_user(request, f"The key is {key} - copy it now, it is not shown again",
                              messages.WARNING)
