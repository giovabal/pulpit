from django.urls import include, path
from django.views.generic import RedirectView

from .views import (
    CalibrationView,
    ChannelsView,
    ChannelUpdateView,
    CommentersManageView,
    DomainsManageView,
    EmojiPacksManageView,
    EventsView,
    LabelsView,
    MaintenanceView,
    MessageTagsView,
    ProjectView,
    SearchTermsView,
    UsersView,
    VacanciesManageView,
)

app_name = "backoffice"

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="backoffice:channels", permanent=False)),
    path("channels/", ChannelsView.as_view(), name="channels"),
    path("channels/<int:pk>/", ChannelUpdateView.as_view(), name="channel-update"),
    path("labels/", LabelsView.as_view(), name="labels"),
    path("tags/", MessageTagsView.as_view(), name="tags"),
    path("emoji-packs/", EmojiPacksManageView.as_view(), name="custom-emoji-packs"),
    path("domains/", DomainsManageView.as_view(), name="domains"),
    path("commenters/", CommentersManageView.as_view(), name="commenters"),
    path("search-terms/", SearchTermsView.as_view(), name="search-terms"),
    path("events/", EventsView.as_view(), name="events"),
    path("users/", UsersView.as_view(), name="users"),
    path("vacancies/", VacanciesManageView.as_view(), name="vacancies"),
    path("project/", ProjectView.as_view(), name="project"),
    path("calibration/", CalibrationView.as_view(), name="calibration"),
    path("maintenance/", MaintenanceView.as_view(), name="maintenance"),
    path("api/", include("backoffice.api.urls")),
]
