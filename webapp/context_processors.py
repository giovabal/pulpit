from django.conf import settings
from django.middleware.csrf import get_token
from django.utils.functional import SimpleLazyObject

from webapp.models import Project
from webapp.models.tag_models import TagTree
from webapp.utils.access import can_edit_message_tags, can_view_message_tags


def web_access(request):
    can_edit_tags = can_edit_message_tags(request.user)
    if can_edit_tags:
        # Whoever may write through the staff API (/manage/api/) needs the CSRF cookie its scripts send
        # back as X-CSRFToken (crud.js, post_tags.js). Under WEB_ACCESS=ALL no page renders a
        # {% csrf_token %} (the logout form is absent), so ask for the cookie here, on every page.
        get_token(request)
    return {
        "WEB_ACCESS": getattr(settings, "WEB_ACCESS", "ALL"),
        "APP_VERSION": getattr(settings, "APP_VERSION", ""),
        "REPOSITORY_URL": getattr(settings, "REPOSITORY_URL", ""),
        # Whether a running task's processor and memory are read (runner/resources.py): the pages with a
        # task log carry the graphs' container and script only then.
        "RESOURCE_MONITOR": getattr(settings, "RESOURCE_MONITOR", True),
        # Project title (Manage › Project singleton) — shown in the page <title> and
        # the About modal, mirroring the title baked into HTML/XLSX exports.
        "PROJECT_TITLE": Project.load().title,
        # Message tags are working notes: hidden from anonymous visitors of an OPEN
        # deployment, editable by whoever may use the backoffice (webapp.utils.access).
        "CAN_VIEW_TAGS": can_view_message_tags(request.user),
        "CAN_EDIT_TAGS": can_edit_tags,
        # The tag hierarchy for chips' "Parent › " prefixes (templatetags/post_tags.py),
        # loaded on first use.
        "TAG_TREE": SimpleLazyObject(TagTree.load),
    }
