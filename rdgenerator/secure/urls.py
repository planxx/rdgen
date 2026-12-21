"""Isolated staff-only URLs. Do not mount the legacy generator or upload callbacks here."""

import re

from django.conf import settings
from django.contrib.admin import AdminSite
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods

from rdgenerator.models import GithubRun

from . import art, github
from .client import CHOICES, TARGETS
from .forms import IntelForm, ui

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
PREFIX = "sealed-v2:"
JOBS = Q(status=JOB_TYPE) | Q(status__startswith=PREFIX)


def info(job):
    if job.status == JOB_TYPE:
        return ("macos", "1.5.5", "Intel-Mac")
    parts = job.status.split(":")
    if len(parts) != 4 or parts[1] not in TARGETS or not re.fullmatch(r"[A-Za-z0-9_-]{1,48}", parts[3]):
        raise Http404
    return parts[1:]


def details(job, variant=None):
    target, version, name = info(job)
    dual = target == "macos" and job.status != JOB_TYPE
    if variant is not None:
        if not dual or variant not in ("macos", "macos-arm64"):
            raise Http404
        target = variant
    title, ext = CHOICES[target] if dual and not variant else TARGETS[target]
    suffix = ("-intel" if target == "macos" else "-arm64") if dual else ""
    if dual and not variant:
        title = "macOS · Intel 和 Apple 芯片"
    return {
        "dual": dual,
        "platform": target,
        "target": title,
        "version": version,
        "title": name,
        "kind": ext.upper(),
        "run_id": job.github_run_id,
        "name": f"{name}{suffix}-{job.github_run_id}.{ext}",
    }


class IntelSite(AdminSite):
    login_template = "studio_login.html"
    password_change_template = "studio_password.html"
    password_change_done_template = "studio_password_done.html"
    logout_template = "studio_logout.html"

    def each_context(self, request):
        from pathlib import Path

        brand = Path(settings.STATIC_ROOT) / "studio"
        return {
            **super().each_context(request),
            "branded": all((brand / i).is_file() for i in ("mark.webp", "wordmark.webp")),
        }

    site_title = "RDGen"
    site_header = "RDGen · 客户端构建"
    site_url = None
    enable_nav_sidebar = False
    final_catch_all_view = False

    def has_permission(self, request):
        return super().has_permission(request) and request.user.is_superuser

    def get_urls(self):
        return [
            path("jobs/<int:run_id>/", self.admin_view(self.job), name="intel_job"),
            path("jobs/<int:run_id>/download/", self.admin_view(self.download), name="intel_download"),
            path(
                "jobs/<int:run_id>/download/<slug:variant>/",
                self.admin_view(self.download),
                name="mac_download",
            ),
            *super().get_urls(),
        ]

    @method_decorator(sensitive_post_parameters())
    @method_decorator(require_http_methods(["GET", "POST"]))
    def index(self, request, extra_context=None):
        if request.method == "GET":
            art.clean()
        form = IntelForm(request.POST if request.method == "POST" else None)
        if request.method == "POST" and form.is_valid():
            try:
                data = form.cleaned_data
                assets = art.prepare(request.FILES, data["platform"])
                salt, run_id = github.dispatch(data, assets)

            except (github.BuildError, ValueError) as error:
                form.add_error(None, str(error))
            else:
                # Keep the filename stem, target and version locally. Never store server details or settings.
                name = data["config_name"] or data["app_name"]
                kind = PREFIX + data["platform"] + ":" + data["version"] + ":" + name
                GithubRun.objects.create(uuid=salt, status=kind, github_run_id=run_id)
                return redirect("admin:intel_job", run_id=run_id)
        return TemplateResponse(
            request,
            "intel_form.html",
            {
                **self.each_context(request),
                "title": "客户端构建",
                "form": form,
                **ui(form),
                "jobs": [details(j) for j in GithubRun.objects.filter(JOBS).order_by("-id")[:12]],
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
    def download(self, request, run_id, variant=None):
        job = self._lookup(run_id)
        meta = details(job, variant)
        try:
            image = github.download(job, variant)
        except github.BuildError as exc:
            return self._detail(request, run_id, "unknown", str(exc), code=502)
        response = FileResponse(
            image,
            as_attachment=True,
            filename=meta["name"],
            content_type="application/octet-stream",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Accel-Buffering"] = "no"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    @staticmethod
    def _lookup(run_id):
        if not 0 < run_id < 2**63:
            raise Http404
        return get_object_or_404(GithubRun.objects.filter(JOBS), github_run_id=run_id)

    def _detail(self, request, run_id, state, error, code=200):
        job = details(self._lookup(run_id))
        packages = []
        if job["dual"] and state not in ("queued", "pending", "requested", "waiting", "unknown"):
            try:
                names = github.available(run_id)
                for platform, label in [("macos", "Intel · x86_64"), ("macos-arm64", "Apple 芯片 · ARM64")]:
                    packages.append((platform, label, "client-sealed-" + platform in names))
            except github.BuildError as err:
                error = str(err)
        label = LABELS.get(state, "待确认")
        if state in ("failure", "cancelled", "timed_out") and any(p[2] for p in packages):
            label = "部分完成"
        return TemplateResponse(
            request,
            "intel_job.html",
            {
                **self.each_context(request),
                "title": f"构建任务 #{run_id}",
                "job": job,
                "packages": packages,
                "label": label,
                "run_id": run_id,
                "error": error,
                "active": state in ("queued", "in_progress", "requested", "pending", "waiting"),
                "ready": state == "success",
                "log_url": f"https://github.com/{settings.RDGEN_REPO}/actions/runs/{run_id}",
            },
            status=code,
        )


site = IntelSite()
urlpatterns = [path("build-assets/", art.ciphertext), path("", site.urls)]
