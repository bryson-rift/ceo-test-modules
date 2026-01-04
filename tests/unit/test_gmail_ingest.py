from __future__ import annotations

import json
from pathlib import Path

from ceo_test_modules.gmail.ingest import (
    CHECKPOINT_SCHEMA_VERSION,
    iter_existing_message_ids,
    load_checkpoint,
    new_checkpoint,
    save_checkpoint,
)


def test_iter_existing_message_ids_handles_multiple_shapes(tmp_path: Path) -> None:
    p = tmp_path / "out.jsonl"
    p.write_text(
        "\n".join(
            [
                json.dumps({"message": {"id": "m1"}}),
                json.dumps({"id": "m2"}),
                "not-json",
                json.dumps({"message": {"id": "m3"}, "x": 1}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    seen = iter_existing_message_ids(p)
    assert seen == {"m1", "m2", "m3"}


def test_checkpoint_roundtrip(tmp_path: Path) -> None:
    out = tmp_path / "messages.jsonl"
    ckpt_path = tmp_path / "ckpt.json"

    ckpt = new_checkpoint(query="newer_than:7d", out_path=out, next_page_token="tok", processed=123)
    assert ckpt.schema_version == CHECKPOINT_SCHEMA_VERSION

    save_checkpoint(ckpt_path, ckpt)
    loaded = load_checkpoint(ckpt_path)
    assert loaded is not None
    assert loaded.query == "newer_than:7d"
    assert loaded.out_path == str(out)
    assert loaded.next_page_token == "tok"
    assert loaded.processed == 123

