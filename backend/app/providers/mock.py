def transcribe_mock(duration_seconds: int = 1800):
    return [
        {"segment_id": "s12", "start_ms": 200000, "end_ms": 205000, "speaker_label": "Priya", "text": "I will send the test report by Friday."},
        {"segment_id": "s13", "start_ms": 205000, "end_ms": 210000, "speaker_label": "Alex", "text": "Please include the API migration timeline."},
    ]


def extract_mock():
    return {
        "summary": "The team reviewed testing progress and assigned follow-up work.",
        "topics": ["Testing", "API migration"],
        "decisions": [{"text": "Include API migration dates in the report", "evidence_segment_ids": ["s13"]}],
        "actions": [{"text": "Send test report", "evidence_segment_ids": ["s12"], "owner": "Priya", "due_date": None, "priority": "medium"}],
        "risks": [],
        "open_questions": [{"text": "When will the migration environment be ready?", "evidence_segment_ids": ["s13"]}],
    }
