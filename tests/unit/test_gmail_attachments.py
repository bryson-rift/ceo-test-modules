from __future__ import annotations

from ceo_test_modules.gmail.attachments import list_attachments_from_normalized_message, sanitize_filename


def test_sanitize_filename() -> None:
    assert sanitize_filename("../a/b\\c?.pdf") == ".._a_b_c_.pdf"


def test_list_attachments_from_normalized_message() -> None:
    msg = {
        "attachments": [
            {"filename": "a.pdf", "attachment_id": "att1", "mime_type": "application/pdf", "size": 10, "part_id": "1"},
            {"filename": "", "attachment_id": "att2"},
        ]
    }
    out = list_attachments_from_normalized_message(msg)
    assert len(out) == 1
    assert out[0].filename == "a.pdf"
    assert out[0].attachment_id == "att1"

