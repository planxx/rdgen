"""Isolated staff-only URLs. Do not mount the legacy generator or upload callbacks here."""

from django.conf import settings
from django.contrib.admin import AdminSite
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods

from rdgenerator.models import GithubRun

from . import github
from .client import OPTIONS
from .forms import IntelForm

JOB_TYPE = "intel-sealed-v1"
LABELS = {
    "queued": "等待运行",
    "in_progress": "正在构建",
    "pending": "等待运行",
    "requested": "已提交",
    "waiting": "等待审批",
    "success": "构建成功",
    "failure": "构建失败",
    "cancelled": "已取消",
    "timed_out": "构建超时",
    "skipped": "已跳过",
    "action_required": "需要审批",
}
GROUPS = [
    ("客户端与服务器", ["app_name", "direction", "id_server", "relay_server", "api_server", "public_key"]),
    ("界面与显示", ["language", "theme", "image_quality", "view_style"]),
    ("被控端默认权限", ["lan_discovery", "idle_minutes", "keyboard", "clipboard", "file_transfer", "audio"]),
    ("高级设置", ["default_settings", "override_settings"]),
]


class IntelSite(AdminSite):
    site_title = "RDGen"
    site_header = "RDGen"
    site_url = None
    enable_nav_sidebar = False
    final_catch_all_view = False

    def has_permission(self, request):
        return super().has_permission(request) and request.user.is_superuser

    def get_urls(self):
        return [
            path("jobs/<int:run_id>/", self.admin_view(self.job), name="intel_job"),
            path("jobs/<int:run_id>/download/", self.admin_view(self.download), name="intel_download"),
            *super().get_urls(),
        ]

    @method_decorator(sensitive_post_parameters())
    @method_decorator(require_http_methods(["GET", "POST"]))
    def index(self, request, extra_context=None):
        form = IntelForm(request.POST if request.method == "POST" else None)
        if request.method == "POST" and form.is_valid():
            try:
                salt, run_id = github.dispatch(form.cleaned_data)
            except (github.BuildError, ValueError) as error:
                form.add_error(None, str(error))
            else:
                # Only a random salt, a fixed kind and the precise GitHub run ID are persisted.
                GithubRun.objects.create(uuid=salt, status=JOB_TYPE, github_run_id=run_id)
                return redirect("admin:intel_job", run_id=run_id)
        return TemplateResponse(
            request,
            "intel_form.html",
            {
                **self.each_context(request),
                "title": "构建 Intel Mac 客户端",
                "form": form,
                "groups": [(name, [form[key] for key in fields]) for name, fields in GROUPS],
                "options": sorted((key, " / ".join(values)) for key, (_, _, values) in OPTIONS.items()),
                "jobs": GithubRun.objects.filter(status=JOB_TYPE).order_by("-id")[:10],
            },
        )

    @method_decorator(require_GET)
    def job(self, request, run_id):
        self._lookup(run_id)
        try:
            state, error = github.status(run_id), ""
        except github.BuildError as exc:
            state, error = "unknown", str(exc)
        return self._detail(request, run_id, state, error)

    @method_decorator(require_GET)
    def download(self, request, run_id):
        job = self._lookup(run_id)
        try:
            image = github.download(job)
        except github.BuildError as exc:
            return self._detail(request, run_id, "unknown", str(exc), code=502)
        response = FileResponse(
            image,
            as_attachment=True,
            filename=f"Intel-Mac-{run_id}.dmg",
            content_type="application/x-apple-diskimage",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Accel-Buffering"] = "no"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    @staticmethod
    def _lookup(run_id):
        if not 0 < run_id < 2**63:
            raise Http404
        return get_object_or_404(GithubRun, github_run_id=run_id, status=JOB_TYPE)

    def _detail(self, request, run_id, state, error, code=200):
        return TemplateResponse(
            request,
            "intel_job.html",
            {
                **self.each_context(request),
                "title": f"Intel Mac 构建 #{run_id}",
                "label": LABELS.get(state, "待确认"),
                "run_id": run_id,
                "error": error,
                "active": state in ("queued", "in_progress", "requested", "pending", "waiting"),
                "ready": state == "success",
                "log_url": f"https://github.com/{settings.RDGEN_REPO}/actions/runs/{run_id}",
            },
            status=code,
        )


site = IntelSite()
urlpatterns = [path("", site.urls)]
