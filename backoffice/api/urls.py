from django.urls import path

from .calibration import (
    calibration_abort,
    calibration_detail,
    calibration_info,
    calibration_run,
    calibration_saved,
    calibration_status,
    calibrations,
)
from .maintenance import (
    check_updates,
    maintenance_info,
    maintenance_optimize,
    orphan_media_preview,
    orphan_media_run,
    purge_preview,
    purge_run,
    tmp_clear,
    tmp_info,
)
from .palettes import palette_colors
from .views import (
    ChannelLabelViewSet,
    ChannelVacancyViewSet,
    ChannelViewSet,
    CommenterViewSet,
    CustomEmojiPackViewSet,
    DomainCategoryViewSet,
    DomainViewSet,
    EventTypeViewSet,
    EventViewSet,
    LabelGroupViewSet,
    LabelParentViewSet,
    LabelViewSet,
    MessageTaggingViewSet,
    MessageTagViewSet,
    ProjectView,
    SearchTermViewSet,
    UserViewSet,
)

from rest_framework.routers import DefaultRouter

router = DefaultRouter(trailing_slash=True)
router.register("channels", ChannelViewSet, basename="api-channels")
router.register("channel-labels", ChannelLabelViewSet, basename="api-channel-labels")
router.register("label-groups", LabelGroupViewSet, basename="api-label-groups")
router.register("labels", LabelViewSet, basename="api-labels")
router.register("label-parents", LabelParentViewSet, basename="api-label-parents")
router.register("search-terms", SearchTermViewSet, basename="api-search-terms")
router.register("event-types", EventTypeViewSet, basename="api-event-types")
router.register("events", EventViewSet, basename="api-events")
router.register("users", UserViewSet, basename="api-users")
router.register("vacancies", ChannelVacancyViewSet, basename="api-vacancies")
router.register("message-tags", MessageTagViewSet, basename="api-message-tags")
router.register("message-taggings", MessageTaggingViewSet, basename="api-message-taggings")
router.register("emoji-packs", CustomEmojiPackViewSet, basename="api-emoji-packs")
router.register("commenters", CommenterViewSet, basename="api-commenters")
router.register("domain-categories", DomainCategoryViewSet, basename="api-domain-categories")
router.register("domains", DomainViewSet, basename="api-domains")

urlpatterns = [
    *router.urls,
    path("project/", ProjectView.as_view(), name="api-project"),
    path("palettes/<str:name>/colors/", palette_colors, name="api-palette-colors"),
    path("calibration/", calibration_info, name="api-calibration-info"),
    path("calibration/run/", calibration_run, name="api-calibration-run"),
    path("calibration/abort/", calibration_abort, name="api-calibration-abort"),
    path("calibration/status/", calibration_status, name="api-calibration-status"),
    path("calibration/runs/<int:pk>/", calibration_detail, name="api-calibration-detail"),
    path("calibration/saved/", calibrations, name="api-calibrations"),
    path("calibration/saved/<int:pk>/", calibration_saved, name="api-calibration-saved"),
    path("maintenance/", maintenance_info, name="api-maintenance-info"),
    path("maintenance/check-updates/", check_updates, name="api-maintenance-check-updates"),
    path("maintenance/optimize/", maintenance_optimize, name="api-maintenance-optimize"),
    path("maintenance/purge-preview/", purge_preview, name="api-maintenance-purge-preview"),
    path("maintenance/purge/", purge_run, name="api-maintenance-purge"),
    path("maintenance/tmp/", tmp_info, name="api-maintenance-tmp"),
    path("maintenance/tmp/clear/", tmp_clear, name="api-maintenance-tmp-clear"),
    path(
        "maintenance/orphan-media-preview/",
        orphan_media_preview,
        name="api-maintenance-orphan-media-preview",
    ),
    path(
        "maintenance/orphan-media/",
        orphan_media_run,
        name="api-maintenance-orphan-media",
    ),
]
