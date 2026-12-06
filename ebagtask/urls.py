from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView
from rest_framework.authtoken.views import obtain_auth_token

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/token/", obtain_auth_token, name="api-token"),
    path("api/", include("catalog.urls")),
    # Login and logout views for the browsable API.
    path("api-auth/", include("rest_framework.urls")),
    # Demo page: a form that calls the search API and shows its JSON.
    path("search/", TemplateView.as_view(template_name="search.html"), name="search-page"),
]

# static() returns an empty list unless DEBUG is on.
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
