def transcribe_mock(duration_seconds: int = 1800):
    end_ms = max(1, min(duration_seconds * 1000, 4000))
    return [
        {
            "start_ms": 0,
            "end_ms": end_ms,
            "speaker_label": None,
            "text": "[Demo mode] This transcript is not derived from the uploaded audio.",
        },
    ]


def extract_mock():
    return {
        "summary": "Demo processing completed. The output is not based on the uploaded recording.",
        "topics": [],
        "decisions": [],
        "actions": [],
        "risks": [],
        "open_questions": [],
    }
