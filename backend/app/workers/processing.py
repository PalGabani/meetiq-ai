from datetime import datetime, timezone
from uuid import uuid4

from celery import Celery
from sqlalchemy import delete, select
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.entities import Meeting, ProcessingJob, Recording, TranscriptRevision, TranscriptSegment
from app.providers.mock import extract_mock, transcribe_mock

celery_app = Celery("meetiq", broker=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    result_expires=3600,
)


def _utcnow():
    return datetime.now(timezone.utc)


def _fail(job: ProcessingJob, meeting: Meeting, code: str, db):
    job.status = "FAILED"
    job.error_code = code
    job.heartbeat_at = _utcnow()
    job.finished_at = _utcnow()
    meeting.status = "FAILED"
    db.commit()


def run_processing(job_id: str, session_factory: sessionmaker = SessionLocal):
    with session_factory() as db:
        job = db.scalar(
            select(ProcessingJob).where(ProcessingJob.id == job_id).with_for_update()
        )
        if job is None or job.status in {"RUNNING", "SUCCEEDED"}:
            return
        meeting = db.get(Meeting, job.meeting_id)
        recording = db.scalar(select(Recording).where(Recording.meeting_id == job.meeting_id))
        if meeting is None or recording is None:
            if meeting is not None:
                _fail(job, meeting, "RECORDING_MISSING", db)
            return
        if job.attempts >= 3:
            _fail(job, meeting, "MAX_ATTEMPTS_REACHED", db)
            return

        resume_stage = job.stage
        job.status = "RUNNING"
        job.attempts += 1
        job.heartbeat_at = _utcnow()
        job.started_at = job.started_at or _utcnow()
        job.error_code = None
        meeting.status = "TRANSCRIBING" if resume_stage in {"QUEUED", "TRANSCRIBING"} else "EXTRACTING"
        if resume_stage == "QUEUED":
            job.stage = "TRANSCRIBING"
        db.commit()

        if settings.stt_provider != "mock":
            _fail(job, meeting, "STT_PROVIDER_UNSUPPORTED", db)
            return

        if resume_stage in {"QUEUED", "TRANSCRIBING"}:
            provider_segments = transcribe_mock(recording.duration_ms // 1000)
            db.execute(delete(TranscriptSegment).where(TranscriptSegment.meeting_id == meeting.id))
            db.execute(delete(TranscriptRevision).where(TranscriptRevision.meeting_id == meeting.id))
            stored_segments = []
            for ordinal, segment in enumerate(provider_segments):
                start_ms, end_ms = segment["start_ms"], segment["end_ms"]
                if not (0 <= start_ms < end_ms <= recording.duration_ms):
                    _fail(job, meeting, "INVALID_TRANSCRIPT_TIMESTAMPS", db)
                    return
                stored_segments.append(
                    TranscriptSegment(
                        id=str(uuid4()),
                        meeting_id=meeting.id,
                        ordinal=ordinal,
                        start_ms=start_ms,
                        end_ms=end_ms,
                        speaker_label=segment.get("speaker_label"),
                        text=segment["text"],
                    )
                )
            db.add_all(stored_segments)
            db.flush()
            meeting.current_transcript_revision = 1
            db.add(
                TranscriptRevision(
                    meeting_id=meeting.id,
                    version=1,
                    segments=[
                        {
                            "id": segment.id,
                            "ordinal": segment.ordinal,
                            "start_ms": segment.start_ms,
                            "end_ms": segment.end_ms,
                            "speaker_label": segment.speaker_label,
                            "text": segment.text,
                        }
                        for segment in stored_segments
                    ],
                )
            )
            job.stage = "EXTRACTING"
            job.heartbeat_at = _utcnow()
            meeting.status = "EXTRACTING"
            db.commit()
        else:
            stored_segments = db.scalars(
                select(TranscriptSegment)
                .where(TranscriptSegment.meeting_id == meeting.id)
                .order_by(TranscriptSegment.ordinal)
            ).all()

        if settings.llm_provider != "mock":
            _fail(job, meeting, "LLM_PROVIDER_UNSUPPORTED", db)
            return
        extraction = extract_mock()
        valid_segment_ids = {segment.id for segment in stored_segments}
        evidence_ids = {
            evidence_id
            for group in ("decisions", "actions", "risks", "open_questions")
            for item in extraction[group]
            for evidence_id in item["evidence_segment_ids"]
        }
        if not evidence_ids.issubset(valid_segment_ids):
            _fail(job, meeting, "INVALID_EVIDENCE", db)
            return

        job.result_json = extraction
        job.stage = "READY"
        job.status = "SUCCEEDED"
        job.heartbeat_at = _utcnow()
        job.finished_at = _utcnow()
        meeting.status = "READY"
        db.commit()


@celery_app.task(name="meetiq.process_meeting", max_retries=3)
def process_meeting_job(job_id: str):
    run_processing(job_id)
