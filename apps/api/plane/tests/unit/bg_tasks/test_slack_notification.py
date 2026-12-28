# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from unittest import mock
from uuid import uuid4

import pytest

from plane.bgtasks.email_notification_task import stack_email_notification
from plane.bgtasks.slack_notification_task import send_slack_issue_alert
from plane.db.models import EmailNotificationLog, Issue, Project, User


@pytest.fixture
def slack_env(monkeypatch, create_user, settings):
    settings.WEB_URL = "https://plane.example.com"
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test")
    monkeypatch.setenv("SLACK_ALERTS_CHANNEL", "C123")
    monkeypatch.setenv("SLACK_USER_IDS", f"{create_user.email}:U111")


@pytest.fixture
def issue(workspace, create_user):
    project = Project.objects.create(name="Residence", identifier="RESID", workspace=workspace)
    return Issue.objects.create(name="Apt <H>", project=project, workspace=workspace)


def log(issue_id, receiver, actor, activity):
    return EmailNotificationLog.objects.create(
        receiver=receiver,
        triggered_by=actor,
        entity_identifier=issue_id,
        entity_name="issue",
        entity="issue",
        data={"issue_activity": activity},
    )


@pytest.mark.unit
@pytest.mark.django_db
def test_one_message_per_issue_tags_every_receiver(slack_env, issue, create_user):
    other = User.objects.create(email="other@example.com", username="other", first_name="Other")
    actor = User.objects.create(email="actor@example.com", username="actor", first_name="Sandra")
    activity = {"id": str(uuid4()), "field": "state", "old_value": "Todo", "new_value": "Done"}
    for receiver in (create_user, other):
        log(issue.id, receiver, actor, activity)

    with (
        mock.patch("plane.bgtasks.email_notification_task.send_email_notification.delay") as email,
        mock.patch("plane.bgtasks.email_notification_task.send_slack_issue_alert.delay") as slack,
    ):
        stack_email_notification()

    assert email.call_count == 2
    slack.assert_called_once()

    with mock.patch("plane.bgtasks.slack_notification_task.requests.post") as post:
        post.return_value = mock.Mock(status_code=200, ok=True, json=lambda: {"ok": True})
        send_slack_issue_alert(**slack.call_args.kwargs)

    text = post.call_args.kwargs["json"]["text"]
    url = f"https://plane.example.com/{issue.workspace.slug}/projects/{issue.project_id}/issues/{issue.id}"
    assert f"<{url}|RESID-{issue.sequence_id} Apt &lt;H&gt;>" in text
    assert "<@U111>" in text and "Other" in text
    assert text.count("Sandra changed state: Todo → Done") == 1


@pytest.mark.unit
@pytest.mark.django_db
def test_no_slack_without_configuration(monkeypatch, issue, create_user):
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
    log(issue.id, create_user, create_user, {"id": str(uuid4()), "field": "comment", "new_value": "hi"})

    with (
        mock.patch("plane.bgtasks.email_notification_task.send_email_notification.delay"),
        mock.patch("plane.bgtasks.email_notification_task.send_slack_issue_alert.delay") as slack,
    ):
        stack_email_notification()

    slack.assert_not_called()
