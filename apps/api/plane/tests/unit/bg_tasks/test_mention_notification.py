import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from plane.bgtasks.notification_task import create_mention_notification


@pytest.mark.unit
def test_create_mention_notification_uses_actor_id():
    """Regression: a NameError (triggered_by_id) here aborted the whole notification task."""
    actor_id = str(uuid.uuid4())
    issue = SimpleNamespace(
        name="Issue",
        sequence_id=1,
        project=SimpleNamespace(identifier="PRJ"),
        state=SimpleNamespace(name="Todo", group="unstarted"),
    )
    project = MagicMock()
    with patch("plane.bgtasks.notification_task.Notification") as notification_cls:
        create_mention_notification(
            project=project,
            notification_comment="mentioned you",
            issue=issue,
            actor_id=actor_id,
            mention_id=str(uuid.uuid4()),
            issue_id=str(uuid.uuid4()),
            activity={"id": "1", "verb": "created", "field": "comment"},
        )
    data = notification_cls.call_args.kwargs["data"]
    assert data["issue_activity"]["actor"] == actor_id
