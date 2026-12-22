"""Isolated staff-only URLs. Do not mount the legacy generator or upload callbacks here."""

from datetime import datetime, timezone

from django.conf import settings
from django.contrib.admin import AdminSite
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from rdgenerator.models import GithubRun

from . import archive, art, github
from .client import TARGETS
from .forms import IntelForm, ui
from .packages import ORIGINAL, PREFIX, PREVIOUS, SUMMARY, artifact, caption, describe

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
JOBS = Q(status=ORIGINAL) | Q(status__startswith=PREVIOUS) | Q(status__startswith=PREFIX)
ACTIVE = ("queued", "in_progress", "requested", "pending", "waiting")


def details(job, variant=None):
    try:
        target, version, name, outputs = describe(job.status)
    except ValueError:
        raise Http404 from None
    if variant is not None and (variant not in outputs or job.status == ORIGINAL):
        raise Http404
    if len(outputs) > 1:
        title, kind = SUMMARY[target]
    else:
        title, ext = TARGETS[target]
        kind = ext.upper()
    return {
        "platform": target,
        "target": title,
        "version": version,
        "title": name,
        "kind": kind,
        "run_id": job.github_run_id,
        "name": name + outputs[variant or target],
        "outputs": outputs,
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
            "archive_enabled": archive.enabled(),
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
            path("archive/", self.admin_view(self.history), name="archive"),
            path("archive/retention/", self.admin_view(self.policy), name="archive_policy"),
            path("archive/<int:run_id>/<slug:variant>/remove/", self.admin_view(self.remove),
                 name="archive_remove"),
            path("jobs/<int:run_id>/", self.admin_view(self.job), name="intel_job"),
            path(
                "jobs/<int:run_id>/download/",
                self.admin_view(self.download),
                name="intel_download",
            ),
            path(
                "jobs/<int:run_id>/download/<slug:variant>/",
                self.admin_view(self.download),
                name="package_download",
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

    @staticmethod
    def _local(job, config=None):
        try:
            entries = archive.inventory(job, config)
        except (archive.ArchiveError, OSError, ValueError, TypeError, KeyError):
            return {}, archive.FAILED
        return entries, archive.FAILED if any(x.get("damaged") for x in entries.values()) else ""

    @method_decorator(require_GET)
    def history(self, request):
        if not archive.enabled():
            raise Http404
        try:
            config = archive.catalog()
            days = archive.retention()
            stamp = archive.root() / "last.json"
            last = archive.read_json(stamp) if stamp.exists() else {}
            checked = datetime.fromtimestamp(last["time"], timezone.utc) if last else None
        except (archive.ArchiveError, OSError, ValueError, TypeError, KeyError):
            return self._problem(request, "归档设置不可读，请检查目录与权限。")
        query = request.GET.get("q", "").strip()[:64]
        records = GithubRun.objects.filter(JOBS, github_run_id__gt=0).order_by("-id")
        if query:
            condition = Q(status__icontains=query)
            if query.isascii() and query.isdecimal() and len(query) <= 18:
                condition |= Q(github_run_id=int(query))
            records = records.filter(condition)
        page = Paginator(records, 12).get_page(request.GET.get("page"))
        jobs = []
        stored = size = 0
        for job in page.object_list:
            try:
                meta = details(job)
            except Http404:
                continue
            local, warning = self._local(job, config)
            files = []
            for variant, suffix in meta["outputs"].items():
                item = local.get(variant)
                if item and not item.get("damaged"):
                    files.append({**item, "name": meta["title"] + suffix, "caption": caption(variant, suffix),
                                  "date": datetime.fromtimestamp(item["saved"], timezone.utc)})
                    stored += 1
                    size += item["size"]
            jobs.append({**meta, "files": files, "warning": warning})
        status = {"removed": "已移除本地副本，GitHub 产物和任务记录保持不变。",
                  "saved": "保留设置已保存。"}.get(request.GET.get("notice"))
        return TemplateResponse(request, "archive.html", {
            **self.each_context(request), "title": "安装包归档", "jobs": jobs,
            "query": query, "page": page, "count": stored, "bytes": size, "notice": status,
            "days": days, "choices": archive.DAYS, "checked": checked, "failures": last.get("errors"),
        })

    def _problem(self, request, text):
        return TemplateResponse(request, "archive.html", {
            **self.each_context(request), "title": "安装包归档", "problem": text,
        }, status=400)

    @method_decorator(require_POST)
    def policy(self, request):
        if not archive.enabled():
            raise Http404
        choice = request.POST.get("days")
        if choice not in {str(day) for day in archive.DAYS} or (
            choice != "0" and request.POST.get("confirm") != "yes"
        ):
            return self._problem(request, "开启自动清理前，请先确认清理范围。未修改设置。")
        try:
            archive.set_retention(int(choice))
        except (archive.ArchiveError, OSError, ValueError, TypeError, KeyError):
            return self._problem(request, "无法保存设置，请检查归档目录。")
        return redirect("/archive/?notice=saved")

    @method_decorator(require_POST)
    def remove(self, request, run_id, variant):
        if not archive.enabled():
            raise Http404
        job = self._lookup(run_id)
        details(job, variant)
        if request.POST.get("confirm") != str(run_id):
            return self._problem(request, "任务编号不匹配，未删除。")
        try:
            archive.remove(job, variant, request.POST.get("sha256"))
        except (archive.ArchiveError, OSError, ValueError, TypeError, KeyError):
            return self._problem(request, "移除操作未能完成，请刷新并检查副本状态。")
        return redirect("/archive/?notice=removed")

    @method_decorator(require_GET)
    def job(self, request, run_id):
        job = self._lookup(run_id)
        local, warning = self._local(job)
        if len(local) == len(details(job)["outputs"]):
            return self._detail(request, run_id, "success", warning)
        try:
            state, error = github.status(run_id), warning
        except github.BuildError as exc:
            state, error = "unknown", str(exc)
        return self._detail(request, run_id, state, error)

    @method_decorator(require_GET)
    def download(self, request, run_id, variant=None):
        job = self._lookup(run_id)
        meta = details(job, variant)
        try:
            image = archive.download(job, variant or meta["platform"])
            if image is None:
                image = github.download(job, variant)
        except (archive.ArchiveError, github.BuildError) as exc:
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
        record = self._lookup(run_id)
        job = details(record)
        packages = []
        label = LABELS.get(state, "待确认")
        local, warning = self._local(record)
        error = error or warning
        names = set()
        complete = len(local) == len(job["outputs"])
        if not complete and (state == "success" or (
            len(job["outputs"]) > 1 and state in ("in_progress", "failure", "cancelled", "timed_out")
        )):
            try:
                names = github.available(run_id)
            except github.BuildError as err:
                error = str(err)
        if local or names or state == "success":
            for variant, suffix in job["outputs"].items():
                entry = local.get(variant)
                packages.append({
                    "variant": variant,
                    "caption": caption(variant, suffix),
                    "done": not entry.get("damaged") if entry else artifact(record.status, variant) in names,
                    "local": entry,
                    "filename": job["title"] + suffix,
                })
            count = sum(p["done"] for p in packages)
            if complete and count == len(packages):
                label = "已归档"
            elif state not in ACTIVE:
                if 0 < count < len(packages):
                    label = "部分可下载" if local else "部分完成"
                elif not count:
                    label = "归档需要检查" if local else "安装包已过期或不可用"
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
                "active": state in ACTIVE,
                "ready": sum(p["done"] for p in packages),
                "log_url": f"https://github.com/{settings.RDGEN_REPO}/actions/runs/{run_id}",
            },
            status=code,
        )


site = IntelSite()
urlpatterns = [path("build-assets/", art.ciphertext), path("", site.urls)]
