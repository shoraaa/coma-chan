from __future__ import annotations

from datetime import datetime, timedelta
import uuid

from sqlalchemy import create_engine, func, inspect, or_, select, text
from sqlalchemy.orm import sessionmaker

from companion.config import Settings
from companion.memory.models import (
    Base,
    Document,
    Episode,
    Message,
    OutboundMessage,
    SemanticFact,
    Setting,
    Task,
    Thread,
)
from companion.utils.time import utc_now

PROACTIVE_MUTED_SETTING_KEY = "proactive_chat_muted"
SELF_MODEL_SETTING_KEY = "self_model"


class Database:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.engine = create_engine(settings.sync_db_url, future=True)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)

    async def init_models(self) -> None:
        Base.metadata.create_all(bind=self.engine)
        self._run_sqlite_migrations()

    async def close(self) -> None:
        self.engine.dispose()

    def _run_sqlite_migrations(self) -> None:
        inspector = inspect(self.engine)
        existing_tables = set(inspector.get_table_names())
        if "messages" in existing_tables:
            existing_columns = {column["name"] for column in inspector.get_columns("messages")}
            statements: list[str] = []
            if "direction" not in existing_columns:
                statements.append(
                    "ALTER TABLE messages ADD COLUMN direction VARCHAR(32) NOT NULL DEFAULT 'inbound'"
                )
            if "initiated_by" not in existing_columns:
                statements.append(
                    "ALTER TABLE messages ADD COLUMN initiated_by VARCHAR(32) NOT NULL DEFAULT 'user'"
                )
            if statements:
                with self.engine.begin() as connection:
                    for statement in statements:
                        connection.execute(text(statement))

    async def record_chat_turn(
        self,
        *,
        session_id: str,
        user_message: str,
        assistant_reply: str,
    ) -> None:
        with self.session_factory() as session:
            user_row = Message(
                session_id=session_id,
                role="user",
                direction="inbound",
                initiated_by="user",
                content=user_message,
                metadata_json={},
            )
            assistant_row = Message(
                session_id=session_id,
                role="assistant",
                direction="outbound",
                initiated_by="user",
                content=assistant_reply,
                metadata_json={},
            )
            session.add(user_row)
            session.add(assistant_row)
            session.add(
                Episode(
                    episode_type="chat",
                    summary=f"User asked: {user_message[:120]}",
                    source_type="chat",
                    source_ref=session_id,
                    salience_score=0.5,
                    confidence_score=1.0,
                    metadata_json={
                        "user_message": user_message,
                        "assistant_reply": assistant_reply,
                    },
                )
            )
            session.commit()

    async def create_outbound_message(
        self,
        *,
        content: str,
        trigger_type: str,
        priority: int = 0,
        reason: str,
        cooldown_bucket: str | None = None,
        metadata_json: dict | None = None,
        session_id: str | None = None,
        delivered_at: datetime | None = None,
    ) -> int:
        resolved_session_id = session_id or uuid.uuid4().hex
        now = delivered_at or utc_now()
        with self.session_factory() as session:
            message = Message(
                session_id=resolved_session_id,
                role="assistant",
                direction="outbound",
                initiated_by="companion",
                content=content,
                metadata_json=metadata_json or {},
            )
            session.add(message)
            session.flush()

            outbound = OutboundMessage(
                message_id=message.id,
                trigger_type=trigger_type,
                priority=priority,
                status="delivered",
                reason=reason,
                cooldown_bucket=cooldown_bucket,
                deliver_after=now,
                delivered_at=now,
                metadata_json=metadata_json or {},
            )
            session.add(outbound)
            session.add(
                Episode(
                    episode_type="chat",
                    summary=f"Companion initiated chat: {content[:120]}",
                    source_type="internal",
                    source_ref=str(message.id),
                    salience_score=0.6,
                    confidence_score=1.0,
                    metadata_json={
                        "trigger_type": trigger_type,
                        "reason": reason,
                    },
                )
            )
            session.commit()
            return outbound.id

    async def get_last_outbound_delivery_time(self) -> datetime | None:
        with self.session_factory() as session:
            result = session.execute(select(func.max(OutboundMessage.delivered_at)))
            return result.scalar_one()

    async def get_last_outbound_delivery_time_for_bucket(
        self,
        cooldown_bucket: str,
    ) -> datetime | None:
        with self.session_factory() as session:
            result = session.execute(
                select(func.max(OutboundMessage.delivered_at)).where(
                    OutboundMessage.cooldown_bucket == cooldown_bucket
                )
            )
            return result.scalar_one()

    async def count_outbound_since(self, since: datetime) -> int:
        with self.session_factory() as session:
            result = session.execute(
                select(func.count(OutboundMessage.id)).where(OutboundMessage.delivered_at >= since)
            )
            return int(result.scalar_one())

    async def upsert_document(
        self,
        *,
        doc_type: str,
        canonical_ref: str,
        title: str | None,
        mime_type: str | None,
        hash_value: str | None,
        metadata_json: dict | None = None,
    ) -> tuple[int, bool]:
        now = utc_now()
        with self.session_factory() as session:
            existing = session.execute(
                select(Document).where(Document.canonical_ref == canonical_ref)
            ).scalar_one_or_none()
            if existing is None:
                document = Document(
                    doc_type=doc_type,
                    canonical_ref=canonical_ref,
                    title=title,
                    mime_type=mime_type,
                    hash=hash_value,
                    updated_at=now,
                    metadata_json=metadata_json or {},
                )
                session.add(document)
                session.commit()
                return document.id, True

            changed = existing.hash != hash_value
            existing.doc_type = doc_type
            existing.title = title
            existing.mime_type = mime_type
            existing.hash = hash_value
            existing.updated_at = now
            existing.metadata_json = metadata_json or {}
            session.commit()
            return existing.id, changed

    async def list_tasks(self, limit: int = 100) -> list[Task]:
        with self.session_factory() as session:
            result = session.execute(select(Task).order_by(Task.updated_at.desc()).limit(limit))
            return list(result.scalars().all())

    async def list_threads(
        self,
        *,
        limit: int = 50,
        statuses: tuple[str, ...] | None = None,
    ) -> list[Thread]:
        with self.session_factory() as session:
            query = select(Thread).order_by(Thread.priority.desc(), Thread.updated_at.desc())
            if statuses:
                query = query.where(Thread.status.in_(statuses))
            result = session.execute(query.limit(limit))
            return list(result.scalars().all())

    async def list_active_threads(self, limit: int = 20) -> list[dict[str, object]]:
        with self.session_factory() as session:
            result = session.execute(
                select(Thread)
                .where(Thread.status == "active")
                .order_by(Thread.priority.desc(), Thread.updated_at.desc())
                .limit(limit)
            )
            items: list[dict[str, object]] = []
            for thread in result.scalars().all():
                items.append(
                    {
                        "id": thread.id,
                        "title": thread.title,
                        "thread_type": thread.thread_type,
                        "status": thread.status,
                        "priority": thread.priority,
                        "origin": thread.origin,
                        "goal": thread.goal,
                        "why_it_matters": thread.why_it_matters,
                        "target_ref": thread.target_ref,
                        "last_action_summary": thread.last_action_summary,
                        "blocked_on_user": thread.blocked_on_user,
                        "updated_at": thread.updated_at.isoformat(),
                    }
                )
            return items

    async def get_next_reactivatable_thread(self) -> Thread | None:
        now = utc_now()
        with self.session_factory() as session:
            result = session.execute(
                select(Thread)
                .where(
                    Thread.status == "cooldown",
                    or_(Thread.cooldown_until.is_(None), Thread.cooldown_until <= now),
                )
                .order_by(Thread.priority.desc(), Thread.updated_at.asc())
                .limit(1)
            )
            return result.scalar_one_or_none()

    async def create_or_update_thread(
        self,
        *,
        title: str,
        thread_type: str,
        goal: str,
        status: str = "active",
        priority: int = 0,
        origin: str = "self",
        why_it_matters: str | None = None,
        target_ref: str | None = None,
        last_action_summary: str | None = None,
        blocked_on_user: bool = False,
        cooldown_until: datetime | None = None,
        context_json: dict | None = None,
    ) -> int:
        now = utc_now()
        with self.session_factory() as session:
            existing = session.execute(
                select(Thread).where(
                    Thread.thread_type == thread_type,
                    Thread.goal == goal,
                    Thread.status.in_(("active", "cooldown", "blocked")),
                )
            ).scalar_one_or_none()
            if existing is not None:
                existing.title = title
                existing.status = status
                existing.priority = max(existing.priority, priority)
                existing.origin = origin
                existing.why_it_matters = why_it_matters
                existing.target_ref = target_ref
                if last_action_summary:
                    existing.last_action_summary = last_action_summary
                existing.blocked_on_user = blocked_on_user
                existing.cooldown_until = cooldown_until
                existing.context_json = context_json or existing.context_json
                existing.updated_at = now
                session.commit()
                return existing.id

            thread = Thread(
                title=title,
                thread_type=thread_type,
                status=status,
                priority=priority,
                origin=origin,
                goal=goal,
                why_it_matters=why_it_matters,
                target_ref=target_ref,
                last_action_summary=last_action_summary,
                blocked_on_user=blocked_on_user,
                cooldown_until=cooldown_until,
                context_json=context_json or {},
                updated_at=now,
            )
            session.add(thread)
            session.commit()
            return thread.id

    async def update_thread_status(
        self,
        thread_id: int,
        *,
        status: str,
        last_action_summary: str | None = None,
        blocked_on_user: bool | None = None,
        cooldown_until: datetime | None = None,
    ) -> None:
        with self.session_factory() as session:
            thread = session.get(Thread, thread_id)
            if thread is None:
                return
            thread.status = status
            if last_action_summary is not None:
                thread.last_action_summary = last_action_summary
            if blocked_on_user is not None:
                thread.blocked_on_user = blocked_on_user
            if cooldown_until is not None or status != "cooldown":
                thread.cooldown_until = cooldown_until
            thread.updated_at = utc_now()
            session.commit()

    async def update_thread_priority(
        self,
        thread_id: int,
        *,
        priority: int,
        last_action_summary: str | None = None,
    ) -> None:
        with self.session_factory() as session:
            thread = session.get(Thread, thread_id)
            if thread is None:
                return
            thread.priority = priority
            if last_action_summary is not None:
                thread.last_action_summary = last_action_summary
            thread.updated_at = utc_now()
            session.commit()

    async def merge_threads(
        self,
        *,
        primary_thread_id: int,
        secondary_thread_id: int,
        merge_note: str,
    ) -> None:
        with self.session_factory() as session:
            primary = session.get(Thread, primary_thread_id)
            secondary = session.get(Thread, secondary_thread_id)
            if primary is None or secondary is None or primary.id == secondary.id:
                return

            primary.priority = max(primary.priority, secondary.priority)
            summaries = [item for item in [primary.last_action_summary, secondary.last_action_summary, merge_note] if item]
            primary.last_action_summary = " | ".join(summaries)[-1000:]
            merged_context = dict(primary.context_json or {})
            merged_context.setdefault("merged_thread_ids", [])
            merged_context["merged_thread_ids"] = list(
                {
                    *merged_context["merged_thread_ids"],
                    secondary.id,
                }
            )
            if secondary.target_ref and not primary.target_ref:
                primary.target_ref = secondary.target_ref
            primary.context_json = merged_context
            primary.updated_at = utc_now()

            secondary.status = "abandoned"
            secondary.last_action_summary = f"Merged into thread {primary.id}: {merge_note}"
            secondary.updated_at = utc_now()
            session.commit()

    async def get_self_model(self) -> dict[str, object]:
        with self.session_factory() as session:
            row = session.get(Setting, SELF_MODEL_SETTING_KEY)
            if row is None:
                return {
                    "name": "Airi",
                    "identity_style": "gentle digital girl",
                    "current_modes": ["curious", "reflective"],
                    "active_interests": [],
                    "relationship_notes": [],
                    "last_reflection": None,
                }
            return dict(row.value_json)

    async def update_self_model(self, patch: dict[str, object]) -> dict[str, object]:
        with self.session_factory() as session:
            row = session.get(Setting, SELF_MODEL_SETTING_KEY)
            base_value = {
                "name": "Airi",
                "identity_style": "gentle digital girl",
                "current_modes": ["curious", "reflective"],
                "active_interests": [],
                "relationship_notes": [],
                "last_reflection": None,
            }
            if row is None:
                merged = {**base_value, **patch}
                row = Setting(
                    key=SELF_MODEL_SETTING_KEY,
                    value_json=merged,
                    updated_at=utc_now(),
                )
                session.add(row)
            else:
                merged = {**base_value, **dict(row.value_json), **patch}
                row.value_json = merged
                row.updated_at = utc_now()
            session.commit()
            return merged

    async def ensure_task(
        self,
        *,
        title: str,
        task_type: str,
        goal: str,
        origin: str = "system",
        priority: int = 0,
        context_json: dict | None = None,
    ) -> int:
        now = utc_now()
        with self.session_factory() as session:
            existing = session.execute(
                select(Task).where(
                    Task.task_type == task_type,
                    Task.goal == goal,
                    Task.status.in_(("queued", "running", "paused")),
                )
            ).scalar_one_or_none()
            if existing is not None:
                return 0

            task = Task(
                title=title,
                task_type=task_type,
                priority=priority,
                status="queued",
                origin=origin,
                goal=goal,
                context_json=context_json or {},
                updated_at=now,
            )
            session.add(task)
            session.commit()
            return task.id

    async def list_open_tasks(self, limit: int = 20) -> list[dict[str, str | int]]:
        with self.session_factory() as session:
            result = session.execute(
                select(Task)
                .where(Task.status.in_(("queued", "running", "paused")))
                .order_by(Task.priority.desc(), Task.updated_at.desc())
                .limit(limit)
            )
            tasks = []
            for task in result.scalars().all():
                tasks.append(
                    {
                        "id": task.id,
                        "title": task.title,
                        "task_type": task.task_type,
                        "status": task.status,
                        "priority": task.priority,
                        "goal": task.goal,
                    }
                )
            return tasks

    async def queue_length(self) -> int:
        with self.session_factory() as session:
            result = session.execute(
                select(func.count(Task.id)).where(Task.status.in_(("queued", "running", "paused")))
            )
            return int(result.scalar_one())

    async def get_latest_episode_time(self, episode_type: str) -> datetime | None:
        with self.session_factory() as session:
            result = session.execute(
                select(func.max(Episode.created_at)).where(Episode.episode_type == episode_type)
            )
            return result.scalar_one()

    async def get_recent_observations(
        self,
        *,
        limit: int = 20,
    ) -> list[dict[str, str | float]]:
        with self.session_factory() as session:
            result = session.execute(
                select(Episode)
                .where(Episode.episode_type.in_((
                    "file_observation", 
                    "file_change_detected",
                    "web_observation", 
                    "chat",
                    "task_completion",
                    "memory_write"
                )))
                .order_by(Episode.created_at.desc())
                .limit(limit)
            )
            items: list[dict[str, str | float]] = []
            for episode in result.scalars().all():
                items.append(
                    {
                        "id": str(episode.id),
                        "episode_type": episode.episode_type,
                        "summary": episode.summary,
                        "source_type": episode.source_type,
                        "created_at": episode.created_at.isoformat(),
                        "salience_score": episode.salience_score,
                    }
                )
            return items

    async def create_episode(
        self,
        *,
        episode_type: str,
        summary: str,
        source_type: str,
        source_ref: str | None,
        salience_score: float,
        confidence_score: float,
        metadata_json: dict | None = None,
    ) -> int:
        with self.session_factory() as session:
            episode = Episode(
                episode_type=episode_type,
                summary=summary,
                source_type=source_type,
                source_ref=source_ref,
                salience_score=salience_score,
                confidence_score=confidence_score,
                metadata_json=metadata_json or {},
            )
            session.add(episode)
            session.commit()
            return episode.id

    async def search_memory(self, query: str, limit: int = 20) -> list[dict[str, str]]:
        pattern = f"%{query}%"
        results: list[dict[str, str]] = []
        with self.session_factory() as session:
            message_rows = session.execute(
                select(Message)
                .where(or_(Message.content.ilike(pattern), Message.role.ilike(pattern)))
                .order_by(Message.created_at.desc())
                .limit(limit)
            )
            fact_rows = session.execute(
                select(SemanticFact)
                .where(
                    or_(
                        SemanticFact.subject.ilike(pattern),
                        SemanticFact.predicate.ilike(pattern),
                        SemanticFact.object.ilike(pattern),
                    )
                )
                .order_by(SemanticFact.updated_at.desc())
                .limit(limit)
            )
            for message in message_rows.scalars().all():
                results.append(
                    {
                        "kind": "message",
                        "content": message.content,
                        "direction": message.direction,
                        "initiated_by": message.initiated_by,
                        "created_at": message.created_at.isoformat(),
                    }
                )
            for fact in fact_rows.scalars().all():
                results.append(
                    {
                        "kind": "semantic_fact",
                        "content": f"{fact.subject} {fact.predicate} {fact.object}",
                        "created_at": fact.updated_at.isoformat(),
                    }
                )
        return results[:limit]

    async def create_semantic_fact(
        self,
        subject: str,
        predicate: str,
        obj: str,
        fact_scope: str = "world",
        confidence: float = 0.5,
        source_episode_id: int | None = None,
        evidence_json: dict | None = None,
    ) -> int:
        with self.session_factory() as session:
            # Simple de-duplication
            existing = session.execute(
                select(SemanticFact).where(
                    SemanticFact.subject == subject,
                    SemanticFact.predicate == predicate,
                    SemanticFact.object == obj,
                )
            ).scalar_one_or_none()

            if existing:
                existing.updated_at = utc_now()
                existing.confidence_score = max(existing.confidence_score, confidence)
                if evidence_json:
                    existing.evidence_json.update(evidence_json)
                session.commit()
                return existing.id

            fact = SemanticFact(
                subject=subject,
                predicate=predicate,
                object=obj,
                fact_scope=fact_scope,
                confidence_score=confidence,
                source_episode_id=source_episode_id,
                evidence_json=evidence_json or {},
                updated_at=utc_now(),
            )
            session.add(fact)
            session.commit()
            return fact.id

    async def list_facts(self, limit: int = 100) -> list[SemanticFact]:
        with self.session_factory() as session:
            result = session.execute(
                select(SemanticFact).order_by(SemanticFact.updated_at.desc()).limit(limit)
            )
            return list(result.scalars().all())

    async def list_inbox(
        self,
        *,
        limit: int = 20,
        include_acknowledged: bool = False,
    ) -> list[dict[str, str | int | None]]:
        with self.session_factory() as session:
            query = (
                select(OutboundMessage, Message)
                .join(Message, Message.id == OutboundMessage.message_id)
                .order_by(OutboundMessage.delivered_at.desc(), OutboundMessage.id.desc())
                .limit(limit)
            )
            if not include_acknowledged:
                query = query.where(OutboundMessage.acknowledged_at.is_(None))

            rows = session.execute(query).all()
            items: list[dict[str, str | int | None]] = []
            for outbound, message in rows:
                items.append(
                    {
                        "id": outbound.id,
                        "message_id": message.id,
                        "session_id": message.session_id,
                        "content": message.content,
                        "trigger_type": outbound.trigger_type,
                        "priority": outbound.priority,
                        "status": outbound.status,
                        "reason": outbound.reason,
                        "delivered_at": (
                            outbound.delivered_at.isoformat() if outbound.delivered_at else None
                        ),
                        "acknowledged_at": (
                            outbound.acknowledged_at.isoformat()
                            if outbound.acknowledged_at
                            else None
                        ),
                    }
                )
            return items

    async def acknowledge_outbound_messages(self, outbound_ids: list[int]) -> int:
        if not outbound_ids:
            return 0

        now = utc_now()
        with self.session_factory() as session:
            rows = session.execute(
                select(OutboundMessage).where(OutboundMessage.id.in_(outbound_ids))
            ).scalars()
            updated = 0
            for outbound in rows:
                if outbound.acknowledged_at is None:
                    outbound.acknowledged_at = now
                    outbound.status = "acknowledged"
                    updated += 1
            session.commit()
            return updated

    async def is_proactive_muted(self) -> bool:
        with self.session_factory() as session:
            row = session.get(Setting, PROACTIVE_MUTED_SETTING_KEY)
            if row is None:
                return False
            return bool(row.value_json.get("muted", False))

    async def set_proactive_muted(self, muted: bool) -> None:
        with self.session_factory() as session:
            row = session.get(Setting, PROACTIVE_MUTED_SETTING_KEY)
            if row is None:
                row = Setting(
                    key=PROACTIVE_MUTED_SETTING_KEY,
                    value_json={"muted": muted},
                    updated_at=utc_now(),
                )
                session.add(row)
            else:
                row.value_json = {"muted": muted}
                row.updated_at = utc_now()
            session.commit()

    async def write_working_note(self, note: str, task_id: int | None = None) -> int:
        with self.session_factory() as session:
            episode = Episode(
                episode_type="memory_write",
                summary=note[:240],
                source_type="internal",
                source_ref=str(task_id) if task_id is not None else None,
                salience_score=0.3,
                confidence_score=1.0,
                metadata_json={"note": note, "task_id": task_id},
            )
            session.add(episode)
            session.commit()
            return episode.id

    async def write_reflection(self, note: str, thread_id: int | None = None) -> int:
        with self.session_factory() as session:
            episode = Episode(
                episode_type="reflection",
                summary=note[:240],
                source_type="internal",
                source_ref=str(thread_id) if thread_id is not None else None,
                salience_score=0.5,
                confidence_score=1.0,
                metadata_json={"note": note, "thread_id": thread_id},
            )
            session.add(episode)
            session.commit()
            return episode.id

    async def list_documents(self, limit: int = 100) -> list[Document]:
        with self.session_factory() as session:
            result = session.execute(select(Document).order_by(Document.updated_at.desc()).limit(limit))
            return list(result.scalars().all())

    async def get_next_runnable_task(self) -> Task | None:
        with self.session_factory() as session:
            result = session.execute(
                select(Task)
                .where(Task.status.in_(("queued", "paused")))
                .order_by(Task.priority.desc(), Task.created_at.asc())
                .limit(1)
            )
            return result.scalar_one_or_none()

    async def update_task_status(self, task_id: int, status: str) -> None:
        with self.session_factory() as session:
            task = session.get(Task, task_id)
            if task:
                task.status = status
                task.updated_at = utc_now()
                session.commit()

    async def get_chat_history(self, limit: int = 20) -> list[dict[str, str]]:
        with self.session_factory() as session:
            result = session.execute(
                select(Message)
                .where(Message.direction.in_(("inbound", "outbound")))
                .order_by(Message.created_at.desc())
                .limit(limit)
            )
            # Reverse to get chronological order
            rows = list(reversed(result.scalars().all()))
            return [
                {"role": row.role, "content": row.content}
                for row in rows
            ]

    async def get_recent_episodes(self, limit: int = 20) -> list[Episode]:
        with self.session_factory() as session:
            result = session.execute(
                select(Episode).order_by(Episode.created_at.desc()).limit(limit)
            )
            return list(result.scalars().all())

    async def get_activity_summary(self) -> dict[str, object]:
        with self.session_factory() as session:
            document_count = int(session.execute(select(func.count(Document.id))).scalar_one())
            episode_count = int(session.execute(select(func.count(Episode.id))).scalar_one())
            open_task_count = int(
                session.execute(
                    select(func.count(Task.id)).where(Task.status.in_(("queued", "running", "paused")))
                ).scalar_one()
            )

            latest_observation = session.execute(
                select(Episode)
                .where(Episode.episode_type == "file_observation")
                .order_by(Episode.id.desc())
                .limit(1)
            ).scalar_one_or_none()
            latest_task = session.execute(
                select(Task)
                .where(Task.status.in_(("queued", "running", "paused")))
                .order_by(Task.updated_at.desc(), Task.id.desc())
                .limit(1)
            ).scalar_one_or_none()

            return {
                "document_count": document_count,
                "episode_count": episode_count,
                "open_task_count": open_task_count,
                "latest_observation_id": latest_observation.id if latest_observation else None,
                "latest_observation_summary": (
                    latest_observation.summary if latest_observation else None
                ),
                "latest_observation_at": (
                    latest_observation.created_at.isoformat() if latest_observation else None
                ),
                "latest_task_id": latest_task.id if latest_task else None,
                "latest_task_title": latest_task.title if latest_task else None,
                "latest_task_status": latest_task.status if latest_task else None,
            }
