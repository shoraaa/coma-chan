from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from pathlib import Path

from companion.config import Settings
from companion.memory.repository import Database
from companion.services.outreach_service import OutreachService


def _settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "db_url": f"sqlite+aiosqlite:///{tmp_path / 'app.db'}",
        "allowed_roots": [str(tmp_path)],
        "shell_allowed_workdirs": [str(tmp_path)],
        "lm_studio_chat_model": "chat-model",
        "lm_studio_embed_model": "embed-model",
        "quiet_hours_start": "23:00",
        "quiet_hours_end": "08:00",
        "min_seconds_between_proactive_messages": 900,
        "max_proactive_messages_per_day": 2,
    }
    values.update(overrides)
    return Settings(**values)


def test_outreach_service_sends_when_policy_allows(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    service = OutreachService(settings=settings, database=database)

    decision = asyncio.run(
        service.maybe_send_message(
            content="I found something relevant.",
            trigger_type="discovery",
            reason="Relevant to the active project.",
            cooldown_bucket="project:alpha",
            now=datetime(2026, 4, 4, 12, 0),
        )
    )
    assert decision.delivered is True
    assert decision.outbound_id is not None
    assert len(asyncio.run(database.list_inbox())) == 1

    asyncio.run(database.close())


def test_outreach_service_respects_cooldown_and_mute(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    database = Database(settings)
    asyncio.run(database.init_models())
    service = OutreachService(settings=settings, database=database)

    first_time = datetime(2026, 4, 4, 12, 0)
    first = asyncio.run(
        service.maybe_send_message(
            content="First message.",
            trigger_type="summary",
            reason="Task finished.",
            cooldown_bucket="task:1",
            now=first_time,
        )
    )
    assert first.delivered is True

    second = asyncio.run(
        service.maybe_send_message(
            content="Second message.",
            trigger_type="summary",
            reason="Task finished again.",
            cooldown_bucket="task:1",
            now=first_time + timedelta(minutes=5),
        )
    )
    assert second.delivered is False
    assert second.reason in {"global_cooldown", "bucket_cooldown"}

    asyncio.run(database.set_proactive_muted(True))
    muted = asyncio.run(
        service.maybe_send_message(
            content="Muted message.",
            trigger_type="warning",
            reason="Should not send.",
            now=first_time + timedelta(hours=1),
        )
    )
    assert muted.delivered is False
    assert muted.reason == "proactive_chat_muted"

    asyncio.run(database.close())
