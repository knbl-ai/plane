# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Read-only public API for project pages (API-key authenticated).

GET /api/v1/workspaces/<slug>/projects/<project_id>/pages/
GET /api/v1/workspaces/<slug>/projects/<project_id>/pages/<page_id>/

Visibility mirrors the app: the caller must be an active project member (ProjectEntityPermission),
the page must be linked to the project in the URL by an active ProjectPage row, and private
pages (access=1) are visible only to their owner. Guests see only their own pages unless the
project enables ``guest_view_all_features``. Archived pages are hidden unless
``?archived=true``. No write methods are exposed.
"""

from django.db.models import Q
from rest_framework import status
from rest_framework.response import Response

from plane.app.permissions import ProjectEntityPermission
from plane.db.models import Page, Project, ProjectMember

from .base import BaseAPIView

LIST_FIELDS = (
    "id",
    "name",
    "access",
    "owned_by_id",
    "parent_id",
    "is_locked",
    "archived_at",
    "created_at",
    "updated_at",
)


GUEST_ROLE = 5


def _visible_pages(request, slug, project_id):
    """Pages linked to the project that the requesting user may see."""
    pages = Page.objects.filter(
        workspace__slug=slug,
        project_pages__project_id=project_id,
        project_pages__deleted_at__isnull=True,
    ).filter(Q(owned_by=request.user) | Q(access=Page.PUBLIC_ACCESS))
    is_guest = ProjectMember.objects.filter(
        workspace__slug=slug, project_id=project_id, member=request.user, role=GUEST_ROLE, is_active=True
    ).exists()
    if is_guest and not Project.objects.filter(pk=project_id, guest_view_all_features=True).exists():
        pages = pages.filter(owned_by=request.user)
    return pages


def _serialize(page, with_content=False):
    data = {field: getattr(page, field) for field in LIST_FIELDS}
    for key in ("id", "owned_by_id", "parent_id"):
        data[key] = str(data[key]) if data[key] else None
    if with_content:
        data["description_html"] = page.description_html
        data["description_stripped"] = page.description_stripped
    return data


class PageListAPIEndpoint(BaseAPIView):
    """List the pages of a project (metadata only; use the detail endpoint for content)."""

    permission_classes = [ProjectEntityPermission]
    use_read_replica = True

    def get(self, request, slug, project_id):
        pages = _visible_pages(request, slug, project_id).distinct()
        if request.query_params.get("archived", "").lower() == "true":
            pages = pages.filter(archived_at__isnull=False)
        else:
            pages = pages.filter(archived_at__isnull=True)
        query = request.query_params.get("query")
        if query:
            pages = pages.filter(Q(name__icontains=query) | Q(description_stripped__icontains=query))
        pages = pages.defer("description_json", "description_binary", "description_html", "view_props").order_by(
            "-updated_at", "id"
        )
        return self.paginate(
            request=request,
            queryset=pages,
            on_results=lambda results: [_serialize(p) for p in results],
            default_per_page=20,
        )


class PageDetailAPIEndpoint(BaseAPIView):
    """Retrieve one page, including its HTML and plain-text content."""

    permission_classes = [ProjectEntityPermission]
    use_read_replica = True

    def get(self, request, slug, project_id, page_id):
        page = _visible_pages(request, slug, project_id).filter(pk=page_id).distinct().first()
        if page is None:
            return Response({"error": "Page not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(_serialize(page, with_content=True), status=status.HTTP_200_OK)
