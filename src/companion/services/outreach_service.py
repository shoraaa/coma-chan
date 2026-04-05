from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from companion.config import Settings
from companion.memory.repository import Database


@dataclass(slots=True)
class OutreachDecision:
    delivered: bool
    reason: str
    outbound_id: int | None = None


class OutreachService:
    def __init__(self, *, settings: Settings, database: Database) -> None:
        self.settings = settings
        self.database = database

    async def maybe_send_message(
        self,
        *,
        content: str,
        trigger_type: str,
        reason: str,
        priority: int = 0,
        cooldown_bucket: str | None = None,
        now: datetime | None = None,
        metadata_json: dict | None = None,
    ) -> OutreachDecision:
        decision = await self.evaluate_policy(cooldown_bucket=cooldown_bucket, now=now)
        if not decision.delivered:
            return decision

        outbound_id = await self.database.create_outbound_message(
            content=content,
            trigger_type=trigger_type,
            priority=priority,
            reason=reason,
            cooldown_bucket=cooldown_bucket,
            metadata_json=metadata_json,
            delivered_at=now,
        )
        return OutreachDecision(delivered=True, reason="delivered", outbound_id=outbound_id)

    async def evaluate_policy(
        self,
        *,
        cooldown_bucket: str | None = None,
        now: datetime | None = None,
    ) -> OutreachDecision:
        current = now or datetime.now().astimezone()
        if not self.settings.proactive_chat_enabled:
            return OutreachDecision(delivered=False, reason="proactive_chat_disabled")
        if await self.database.is_proactive_muted():
            return OutreachDecision(delivered=False, reason="proactive_chat_muted")
        if self._is_quiet_hours(current):
            return OutreachDecision(delivered=False, reason="quiet_hours")

        last_delivery = await self.database.get_last_outbound_delivery_time()
        if last_delivery is not None:
            seconds_since_last = (current - self._coerce_to_local(last_delivery, current)).total_seconds()
            if seconds_since_last < self.settings.min_seconds_between_proactive_messages:
                return OutreachDecision(delivered=False, reason="global_cooldown")

        delivered_today = await self.database.count_outbound_since(current - timedelta(days=1))
        if delivered_today >= self.settings.max_proactive_messages_per_day:
            return OutreachDecision(delivered=False, reason="daily_budget_exhausted")

        if cooldown_bucket:
            bucket_last = await self.database.get_last_outbound_delivery_time_for_bucket(cooldown_bucket)
            if bucket_last is not None:
                seconds_since_bucket = (
                    current - self._coerce_to_local(bucket_last, current)
                ).total_seconds()
                if seconds_since_bucket < self.settings.min_seconds_between_proactive_messages:
                    return OutreachDecision(delivered=False, reason="bucket_cooldown")

        return OutreachDecision(delivered=True, reason="allowed")

    def _is_quiet_hours(self, current: datetime) -> bool:
        start = self._parse_hhmm(self.settings.quiet_hours_start)
        end = self._parse_hhmm(self.settings.quiet_hours_end)
        current_time = current.timetz().replace(tzinfo=None)
        if start == end:
            return False
        if start < end:
            return start <= current_time < end
        return current_time >= start or current_time < end

    @staticmethod
    def _parse_hhmm(value: str) -> time:
        hour, minute = value.split(":", maxsplit=1)
        return time(hour=int(hour), minute=int(minute))

    @staticmethod
    def _coerce_to_local(value: datetime, reference: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=reference.tzinfo)
        return value.astimezone(reference.tzinfo)
