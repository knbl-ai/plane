# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Contract tests for the read-only pages endpoints.

GET /api/v1/workspaces/<slug>/projects/<project_id>/pages/
GET /api/v1/workspaces/<slug>/projects/<project_id>/pages/<page_id>/
"""

import pytest
from rest_framework import status

from plane.db.models import Page, Project, ProjectMember, ProjectPage, User


def _list_url(slug, project_id):
    return f"/api/v1/workspaces/{slug}/projects/{project_id}/pages/"


def _detail_url(slug, project_id, page_id):
    return f"{_list_url(slug, project_id)}{page_id}/"


@pytest.fixture
def project(db, workspace, create_user):
    project = Project.objects.create(
        name="Pages Project", identifier="PGS", workspace=workspace, created_by=create_user
    )
    ProjectMember.objects.create(workspace=workspace, project=project, member=create_user, role=20, is_active=True)
    return project


def _page(workspace, project, owner, name, html, access=0, archived=False):
    page = Page.objects.create(workspace=workspace, name=name, description_html=html, owned_by=owner, access=access)
    if archived:
        from django.utils import timezone

        page.archived_at = timezone.now().date()
        page.save()
    ProjectPage.objects.create(workspace=workspace, project=project, page=page)
    return page


@pytest.fixture
def pages(db, workspace, project, create_user):
    other = User.objects.create(email="other@plane.so", username="pages_other_user")
    return {
        "public": _page(workspace, project, create_user, "Hebrew words", "<p>שלום - hello</p>"),
        "mine_private": _page(workspace, project, create_user, "My private", "<p>x</p>", access=1),
        "other_private": _page(workspace, project, other, "Other private", "<p>y</p>", access=1),
        "archived": _page(workspace, project, create_user, "Old", "<p>z</p>", archived=True),
    }


@pytest.mark.contract
class TestPagesRead:
    @pytest.mark.django_db
    def test_list_hides_other_users_private_and_archived(self, api_key_client, workspace, project, pages):
        response = api_key_client.get(_list_url(workspace.slug, project.id))
        assert response.status_code == status.HTTP_200_OK
        names = {p["name"] for p in response.data["results"]}
        assert names == {"Hebrew words", "My private"}
        assert "description_html" not in response.data["results"][0]

    @pytest.mark.django_db
    def test_detail_returns_content(self, api_key_client, workspace, project, pages):
        response = api_key_client.get(_detail_url(workspace.slug, project.id, pages["public"].id))
        assert response.status_code == status.HTTP_200_OK
        assert "שלום" in response.data["description_html"]
        assert "שלום" in response.data["description_stripped"]

    @pytest.mark.django_db
    def test_detail_denies_other_users_private_page(self, api_key_client, workspace, project, pages):
        response = api_key_client.get(_detail_url(workspace.slug, project.id, pages["other_private"].id))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.django_db
    def test_write_methods_not_allowed(self, api_key_client, workspace, project, pages):
        response = api_key_client.post(_list_url(workspace.slug, project.id), {"name": "x"}, format="json")
        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    @pytest.mark.django_db
    def test_guest_sees_only_own_pages_unless_project_allows(
        self, api_key_client, workspace, project, pages, create_user
    ):
        ProjectMember.objects.filter(project=project, member=create_user).update(role=5)
        response = api_key_client.get(_list_url(workspace.slug, project.id))
        assert response.status_code == status.HTTP_200_OK
        assert {p["name"] for p in response.data["results"]} == {"Hebrew words", "My private"}

        other_public = _page(workspace, project, User.objects.get(email="other@plane.so"), "Other public", "<p>o</p>")
        response = api_key_client.get(_detail_url(workspace.slug, project.id, other_public.id))
        assert response.status_code == status.HTTP_404_NOT_FOUND

        Project.objects.filter(pk=project.id).update(guest_view_all_features=True)
        response = api_key_client.get(_detail_url(workspace.slug, project.id, other_public.id))
        assert response.status_code == status.HTTP_200_OK
