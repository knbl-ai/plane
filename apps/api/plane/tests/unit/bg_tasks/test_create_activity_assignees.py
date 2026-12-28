# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Assignees set while creating a work item must be subscribed, or they get no notifications."""

import json

import pytest

from plane.bgtasks.issue_activities_task import create_issue_activity
from plane.db.models import Issue, IssueSubscriber, Project, ProjectMember


@pytest.mark.unit
@pytest.mark.django_db
@pytest.mark.parametrize("key", ["assignee_ids", "assignees"])
def test_assignee_is_subscribed_on_create(key, workspace, create_user):
    project = Project.objects.create(name="Residence", identifier="RESID", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, role=20)
    issue = Issue.objects.create(name="Task", project=project, workspace=workspace)
    activities = []

    create_issue_activity(
        requested_data=json.dumps({key: [str(create_user.id)]}),
        current_instance=None,
        issue_id=issue.id,
        project_id=project.id,
        workspace_id=workspace.id,
        actor_id=create_user.id,
        issue_activities=activities,
        epoch=0,
    )

    assert IssueSubscriber.objects.filter(issue=issue, subscriber=create_user).exists()
    assert [activity.field for activity in activities] == ["assignees"]
