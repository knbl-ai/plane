# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Post work item alerts to one Slack channel, tagging the people Plane emails.

Off unless SLACK_BOT_TOKEN and SLACK_ALERTS_CHANNEL are set. SLACK_USER_IDS maps
Plane accounts to Slack members: ``email:U0123,email:U0456``.
"""

import logging
import os

import requests
from bs4 import BeautifulSoup
from celery import shared_task
from django.conf import settings

from plane.db.models import Issue, User
from plane.utils.exception_logger import log_exception

SLACK_POST_URL = "https://slack.com/api/chat.postMessage"
MAX_TEXT = 300
MAX_LINES = 15


def slack_alerts_enabled():
    return bool(os.environ.get("SLACK_BOT_TOKEN") and os.environ.get("SLACK_ALERTS_CHANNEL"))


def slack_user_ids():
    pairs = (item.rsplit(":", 1) for item in os.environ.get("SLACK_USER_IDS", "").split(",") if ":" in item)
    return {email.strip().lower(): slack_id.strip() for email, slack_id in pairs}


def escape(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def full_name(user):
    return f"{user.first_name} {user.last_name}".strip() or user.display_name


def clean(value):
    """Turn a stored activity value (plain text or comment HTML) into short escaped text."""
    if value in (None, "", "None"):
        return ""
    soup = BeautifulSoup(str(value), "html.parser")
    for mention in soup.find_all("mention-component"):
        user = User.objects.filter(pk=mention.get("entity_identifier")).first()
        mention.replace_with(f"@{user.display_name}" if user else "")
    text = " ".join(soup.get_text(" ").split())
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT].rstrip() + "…"
    return escape(text)


def describe(activity):
    field = activity.get("field")
    old, new = clean(activity.get("old_value")), clean(activity.get("new_value"))
    if field == "comment":
        return f"commented: {new}" if new else "deleted a comment"
    if field == "mention":
        return "mentioned a teammate"
    label = str(field).replace("_", " ")
    if old and new:
        return f"changed {label}: {old} → {new}"
    if new:
        return f"set {label}: {new}"
    if old:
        return f"removed {label}: {old}"
    return f"updated {label}"


def change_lines(notifications):
    """One line per activity; every receiver has their own log of the same activity."""
    activities = {}
    for notification in notifications:
        activity = (notification.get("data") or {}).get("issue_activity")
        if not activity:
            continue
        key = activity.get("id")
        # A mention log and a comment log can describe one activity; keep the comment
        if key not in activities or activity.get("field") == "comment":
            activities[key] = (str(notification.get("triggered_by_id")), activity)

    ordered = sorted(activities.values(), key=lambda item: str(item[1].get("activity_time", "")))
    actors = {str(user.id): user for user in User.objects.filter(pk__in=[actor for actor, _ in ordered])}
    lines = [
        f"• {escape(full_name(actors[actor]) if actor in actors else 'Someone')} {describe(activity)}"
        for actor, activity in ordered
    ]
    if len(lines) > MAX_LINES:
        lines = lines[:MAX_LINES] + [f"• …and {len(lines) - MAX_LINES} more"]
    return lines


def build_message(issue, notifications):
    receiver_ids = {str(notification.get("receiver_id")) for notification in notifications}
    ids = slack_user_ids()
    tags = [
        f"<@{ids[user.email.lower()]}>" if user.email and user.email.lower() in ids else escape(full_name(user))
        for user in User.objects.filter(pk__in=receiver_ids).order_by("email")
    ]

    base_url = (settings.WEB_URL or settings.APP_BASE_URL or "").rstrip("/")
    url = f"{base_url}/{issue.project.workspace.slug}/projects/{issue.project_id}/issues/{issue.id}"
    title = escape(f"{issue.project.identifier}-{issue.sequence_id} {' '.join(issue.name.split())}")
    heading = f"*<{url}|{title}>*" if base_url else f"*{title}*"

    return "\n".join([heading, " ".join(tags), *change_lines(notifications)])


@shared_task(bind=True, max_retries=5)
def send_slack_issue_alert(self, issue_id, notifications):
    try:
        issue = Issue.objects.select_related("project__workspace").filter(pk=issue_id).first()
        if issue is None or not slack_alerts_enabled():
            return
        response = requests.post(
            SLACK_POST_URL,
            headers={"Authorization": f"Bearer {os.environ['SLACK_BOT_TOKEN']}"},
            json={
                "channel": os.environ["SLACK_ALERTS_CHANNEL"],
                "text": build_message(issue, notifications),
                "unfurl_links": False,
            },
            timeout=10,
        )
    except Exception as e:
        log_exception(e)
        return

    # Several work items can change in one run and Slack limits posts per channel
    if response.status_code == 429:
        raise self.retry(countdown=int(response.headers.get("Retry-After", 5)))

    result = response.json() if response.ok else {}
    if not result.get("ok"):
        logging.getLogger("plane.worker").error(
            f"Slack alert for issue {issue_id} failed: {result.get('error', response.status_code)}"
        )
