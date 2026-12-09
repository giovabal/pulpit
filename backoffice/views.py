from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect
from django.views.generic import TemplateView


def _web_access_is_all():
    return getattr(settings, "WEB_ACCESS", "ALL").upper() == "ALL"


class StaffRequiredMixin(LoginRequiredMixin):
    def dispatch(self, request, *args, **kwargs):
        if _web_access_is_all():
            return super(LoginRequiredMixin, self).dispatch(request, *args, **kwargs)
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not request.user.is_staff:
            return redirect(settings.LOGIN_URL)
        return super(LoginRequiredMixin, self).dispatch(request, *args, **kwargs)


class ChannelsView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/channels.html"


class ChannelUpdateView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/channel_update.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["channel_pk"] = self.kwargs["pk"]
        return ctx


class LabelsView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/labels.html"

    def get_context_data(self, **kwargs):
        from webapp.utils import colors as color_utils

        ctx = super().get_context_data(**kwargs)
        try:
            ctx["palette_names"] = color_utils.colorcet_palette_names()
        except Exception:
            # colorcet is an optional dependency — degrade to no suggestions
            # rather than breaking the whole Labels page if it is missing.
            ctx["palette_names"] = {"continuous": [], "categorical": []}
        return ctx


class MessageTagsView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/tags.html"


class SearchTermsView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/search_terms.html"


class EventsView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/events.html"


class UsersView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/users.html"


class EmojiPacksManageView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/emoji_packs.html"


class DomainsManageView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/domains.html"


class CommentersManageView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/commenters.html"

    def get_context_data(self, **kwargs):
        from webapp.commenters import BULK_THREAD_COMMENTS

        ctx = super().get_context_data(**kwargs)
        ctx["bulk_thread_comments"] = BULK_THREAD_COMMENTS
        return ctx


class VacanciesManageView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/vacancies.html"


class ProjectView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/project.html"


class CalibrationView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/calibration.html"


class MaintenanceView(StaffRequiredMixin, TemplateView):
    template_name = "backoffice/maintenance.html"
