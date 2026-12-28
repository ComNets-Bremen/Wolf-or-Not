from django.urls import path

from . import api

urlpatterns = [
    path('datasets', api.datasets, name='api_datasets'),
    path('datasets/<int:dataset_id>/images', api.upload, name='api_upload'),
    path('images', api.images, name='api_images'),
    path('images/<uuid:uuid>', api.delete, name='api_delete'),
    path('images/<uuid:uuid>/original', api.original, name='api_original'),
]
