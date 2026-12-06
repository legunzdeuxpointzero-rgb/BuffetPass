from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "BuffetPass – Administration"
admin.site.site_title = "BuffetPass"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("core.urls")),
]
