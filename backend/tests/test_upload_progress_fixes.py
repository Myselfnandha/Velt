import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.main import app
from app.models import UploadStatus
from app.services.queue_manager import QueueManager, UploadItem
from app.services.uploader import UploadFailedError


@pytest.fixture
def authorized_upload_client(monkeypatch):
    monkeypatch.setattr("app.routes.upload._get_verified_principal", lambda req: None)
    monkeypatch.setattr(
        "app.routes.upload.TelegramClientManager.is_authorized",
        AsyncMock(return_value=True),
    )
    return TestClient(app)


def test_direct_upload_preserves_task_id_and_enqueues_non_null_id(
    authorized_upload_client, tmp_path, monkeypatch
):
    monkeypatch.setattr("app.routes.upload.TEMP_UPLOAD_DIR", tmp_path)
    enqueued_items = []

    async def _fake_add_task(item, scheduled_at=None):
        enqueued_items.append(item)
        return item.id

    monkeypatch.setattr("app.routes.upload.queue_manager.add_task", _fake_add_task)

    resp = authorized_upload_client.post(
        "/api/upload",
        files={"file": ("sadie-sink.3840x2160.mp4", b"video-bytes-1234", "video/mp4")},
        data={"chat_id": "me", "upload_id": "mp4-task-123"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["task_id"] == "mp4-task-123"
    assert len(enqueued_items) == 1
    assert enqueued_items[0].id == "mp4-task-123"
    assert enqueued_items[0].file_size == len(b"video-bytes-1234")


def test_direct_and_chunk_upload_reject_empty_zero_byte_files(
    authorized_upload_client, tmp_path, monkeypatch
):
    monkeypatch.setattr("app.routes.upload.TEMP_UPLOAD_DIR", tmp_path)

    resp_direct = authorized_upload_client.post(
        "/api/upload",
        files={"file": ("empty_folder", b"", "application/octet-stream")},
        data={"chat_id": "me", "upload_id": "empty-direct-1"},
    )
    assert resp_direct.status_code == 400
    assert "empty" in resp_direct.json()["detail"].lower()

    resp_chunk = authorized_upload_client.post(
        "/api/upload/chunk",
        files={"file": ("blob", b"", "application/octet-stream")},
        data={
            "upload_id": "empty-chunk-1",
            "chunk_index": 0,
            "total_chunks": 1,
            "offset": 0,
            "total_size": 0,
            "filename": "empty_folder",
        },
    )
    assert resp_chunk.status_code == 400
    assert "empty" in resp_chunk.json()["detail"].lower()


@pytest.mark.asyncio
async def test_queue_manager_rejects_zero_byte_file(tmp_path):
    empty_file = tmp_path / "empty.bin"
    empty_file.write_bytes(b"")

    qm = QueueManager(max_concurrent=1)
    item = UploadItem(
        task_id="zero-1",
        file_path=empty_file,
        original_filename="empty.bin",
        chat_id="me",
        is_temp_file=False,
    )
    fake_client = SimpleNamespace(is_user_authorized=AsyncMock(return_value=True))

    with pytest.raises(UploadFailedError, match="empty"):
        await qm._process_upload(item, client=fake_client)


@pytest.mark.asyncio
async def test_queue_manager_emits_progress_and_speed_for_fast_single_mp4(tmp_path, monkeypatch):
    mp4_file = tmp_path / "sadie-sink.3840x2160.mp4"
    mp4_file.write_bytes(b"x" * 1024)

    events = []

    def _capture(item: UploadItem):
        events.append(
            (
                item.status,
                item.progress,
                item.uploaded_bytes,
                item.speed,
                item.current_part,
                item.total_parts,
            )
        )

    qm = QueueManager(max_concurrent=1)
    qm.set_callbacks(progress_emitter=_capture)
    item = UploadItem(
        task_id="mp4-fast-1",
        file_path=mp4_file,
        original_filename="sadie-sink.3840x2160.mp4",
        chat_id="me",
        is_temp_file=False,
    )
    fake_client = SimpleNamespace(is_user_authorized=AsyncMock(return_value=True))

    async def _fake_send_file(**kwargs):
        cb = kwargs["progress_callback"]
        await asyncio.sleep(0.02)
        cb(512, 1024)
        cb(1024, 1024)
        return SimpleNamespace(id=101)

    monkeypatch.setattr("app.services.queue_manager.send_file_to_telegram", _fake_send_file)

    await qm._process_upload(item, client=fake_client)

    uploading_events = [e for e in events if e[0] == UploadStatus.UPLOADING]
    assert any(e[1] == 50.0 and e[2] == 512 and e[3] > 0 for e in uploading_events)
    assert events[-1][0] == UploadStatus.COMPLETED
    assert events[-1][1] == 100.0


@pytest.mark.asyncio
async def test_queue_manager_resets_split_progress_and_tracks_multipart_upload(tmp_path, monkeypatch):
    mkv_file = tmp_path / "odyssey.mkv"
    mkv_file.write_bytes(b"a" * 250)

    monkeypatch.setattr("app.services.queue_manager.SPLIT_THRESHOLD", 100)
    monkeypatch.setattr("app.services.queue_manager.TelegramClientManager._cached_me", {"is_premium": False})

    events = []

    def _capture(item: UploadItem):
        events.append(
            (
                item.status,
                item.progress,
                item.uploaded_bytes,
                item.speed,
                item.current_part,
                item.total_parts,
            )
        )

    qm = QueueManager(max_concurrent=1)
    qm.set_callbacks(progress_emitter=_capture)
    item = UploadItem(
        task_id="mkv-split-1",
        file_path=mkv_file,
        original_filename="odyssey.mkv",
        chat_id="me",
        is_temp_file=False,
    )
    fake_client = SimpleNamespace(is_user_authorized=AsyncMock(return_value=True))

    async def _fake_send_file(**kwargs):
        cb = kwargs["progress_callback"]
        slice_len = kwargs["byte_length"]
        await asyncio.sleep(0.02)
        cb(slice_len // 2, slice_len)
        cb(slice_len, slice_len)
        return SimpleNamespace(id=200 + item.current_part)

    monkeypatch.setattr("app.services.queue_manager.send_file_to_telegram", _fake_send_file)

    await qm._process_upload(item, client=fake_client)

    splitting_idx = next(i for i, e in enumerate(events) if e[0] == UploadStatus.SPLITTING)
    assert events[splitting_idx][1] == 100.0
    assert events[splitting_idx][5] == 3

    first_uploading = events[splitting_idx + 1]
    assert first_uploading[0] == UploadStatus.UPLOADING
    assert first_uploading[1] == 0.0
    assert first_uploading[2] == 0

    uploading_events = [e for e in events if e[0] == UploadStatus.UPLOADING]
    assert any(e[4] == 1 and 0.0 < e[1] < 45.0 for e in uploading_events)
    assert any(e[4] == 2 and 40.0 <= e[1] <= 80.0 for e in uploading_events)
    assert any(e[4] == 3 and e[1] >= 80.0 for e in uploading_events)
    assert events[-1][0] == UploadStatus.COMPLETED
    assert events[-1][1] == 100.0


def test_caption_template_expansion_and_per_item_options(tmp_path):
    f1 = tmp_path / "movie.mp4"
    f1.write_bytes(b"abc")
    item = UploadItem(
        task_id="opt-1",
        file_path=f1,
        original_filename="movie.mp4",
        chat_id=-100123456,
        chat_name="Movies",
        caption="File: {filename} (#{index}) on {date}",
        send_as="document",
        silent=True,
        auto_split=False,
        queue_index=3,
    )
    assert "File: movie.mp4 (#3) on " in item.caption
    assert "{filename}" not in item.caption
    assert "{index}" not in item.caption
    assert "{date}" not in item.caption
    assert item.silent is True
    assert item.auto_split is False
    assert item.send_as == "document"
    assert item.chat_id == -100123456
    assert item.chat_name == "Movies"


@pytest.mark.asyncio
async def test_never_marks_completed_without_telegram_confirmation(tmp_path, monkeypatch):
    f = tmp_path / "unconfirmed.mp4"
    f.write_bytes(b"12345")

    qm = QueueManager(max_concurrent=1)
    item = UploadItem(
        task_id="unconf-1",
        file_path=f,
        original_filename="unconfirmed.mp4",
        chat_id="me",
        is_temp_file=False,
    )
    fake_client = SimpleNamespace(is_user_authorized=AsyncMock(return_value=True))

    async def _fake_send_none(**kwargs):
        kwargs["progress_callback"](5, 5)
        return None

    monkeypatch.setattr("app.services.queue_manager.send_file_to_telegram", _fake_send_none)

    with pytest.raises(UploadFailedError, match="confirm"):
        await qm._process_upload(item, client=fake_client)
    assert item.status != UploadStatus.COMPLETED


# retrying one failed upload part shouldnt reset progress for parts already accepted
@pytest.mark.asyncio
async def test_retrying_state_and_partial_part_retry(tmp_path, monkeypatch):
    f = tmp_path / "large.mkv"
    f.write_bytes(b"z" * 250)

    monkeypatch.setattr("app.services.queue_manager.SPLIT_THRESHOLD", 100)
    monkeypatch.setattr("app.services.queue_manager.TelegramClientManager._cached_me", {"is_premium": False})

    events = []

    def _capture(it: UploadItem):
        events.append((it.status, it.current_part, it.part_progress, it.progress, it.error_message))

    qm = QueueManager(max_concurrent=1)
    qm.set_callbacks(progress_emitter=_capture)
    item = UploadItem(
        task_id="retry-parts-1",
        file_path=f,
        original_filename="large.mkv",
        chat_id="me",
        is_temp_file=False,
    )
    await qm.add_task(item)
    fake_client = SimpleNamespace(is_user_authorized=AsyncMock(return_value=True))

    called_parts = []

    async def _fail_on_part2(**kwargs):
        called_parts.append(item.current_part)
        kwargs["status_callback"]("retrying", "Retrying (1/3): transient")
        kwargs["status_callback"]("uploading", None)
        if item.current_part == 2:
            raise UploadFailedError("Part 2 failed")
        slice_len = kwargs["byte_length"]
        kwargs["progress_callback"](slice_len, slice_len)
        return SimpleNamespace(id=300 + item.current_part)

    monkeypatch.setattr("app.services.queue_manager.send_file_to_telegram", _fail_on_part2)

    with pytest.raises(UploadFailedError, match="Part 2 failed"):
        await qm._process_upload(item, client=fake_client)

    assert any(e[0] == UploadStatus.RETRYING for e in events)
    assert item.completed_part_indices == {1}
    assert item.message_ids == [301]
    assert called_parts == [1, 2]

    item.status = UploadStatus.FAILED
    assert qm.retry_task("retry-parts-1") is True
    assert item.status == UploadStatus.QUEUED

    called_parts_retry = []

    async def _succeed_remaining(**kwargs):
        called_parts_retry.append(item.current_part)
        slice_len = kwargs["byte_length"]
        kwargs["progress_callback"](slice_len, slice_len)
        return SimpleNamespace(id=300 + item.current_part)

    monkeypatch.setattr("app.services.queue_manager.send_file_to_telegram", _succeed_remaining)
    await qm._process_upload(item, client=fake_client)

    assert called_parts_retry == [2, 3]
    assert item.completed_part_indices == {1, 2, 3}
    assert item.message_ids == [301, 302, 303]
    assert item.status == UploadStatus.COMPLETED


@pytest.mark.asyncio
async def test_destination_unavailable_pauses_task_with_reason(tmp_path, monkeypatch):
    from app.services.uploader import UploadDestinationUnavailableError

    f = tmp_path / "dest.mp4"
    f.write_bytes(b"data")

    qm = QueueManager(max_concurrent=1)
    item = UploadItem(
        task_id="dest-pause-1",
        file_path=f,
        original_filename="dest.mp4",
        chat_id=-100999,
        is_temp_file=False,
    )
    fake_client = SimpleNamespace(is_user_authorized=AsyncMock(return_value=True))

    async def _fake_dest_unavail(**kwargs):
        raise UploadDestinationUnavailableError("Destination chat '-100999' is unavailable: Peer not found")

    monkeypatch.setattr("app.services.queue_manager.send_file_to_telegram", _fake_dest_unavail)
    monkeypatch.setattr(qm, "_resolve_client_for_item", AsyncMock(return_value=fake_client))

    qm.start_workers()
    try:
        await qm.add_task(item)
        await asyncio.wait_for(qm.queue.join(), timeout=2.0)
        assert item.status == UploadStatus.PAUSED
        assert "unavailable" in (item.error_message or "").lower()
        assert not item.pause_event.is_set()
    finally:
        await qm.stop_workers()


# concurrent upload updates need reconciliation to agree on final state
def test_concurrency_and_reconciliation_endpoints(authorized_upload_client, tmp_path, monkeypatch):
    from app.routes.upload import queue_manager as global_qm
    from app.socket_handlers import _item_to_state_dict

    monkeypatch.setattr("app.routes.upload._get_verified_principal", lambda req: None)
    monkeypatch.setattr("app.auth.verify_admin_auth", lambda: None)

    res = authorized_upload_client.get("/api/settings/concurrency")
    assert res.status_code == 200
    assert "max_concurrent" in res.json()

    f = tmp_path / "recon.mp4"
    f.write_bytes(b"1234567890")
    item = UploadItem(
        task_id="recon-1",
        file_path=f,
        original_filename="recon.mp4",
        chat_id="me",
        chat_name="Saved Messages",
        caption="Hello {filename}",
        send_as="media",
        silent=True,
        is_temp_file=False,
    )
    item.uploaded_bytes = 5
    item.progress = 50.0
    item.part_uploaded_bytes = 5
    item.part_total_bytes = 10
    item.part_progress = 50.0
    global_qm.tasks[item.id] = item
    try:
        tasks_res = authorized_upload_client.get("/api/tasks")
        assert tasks_res.status_code == 200
        row = next(r for r in tasks_res.json() if r["id"] == "recon-1")
        for key in (
            "task_id",
            "total_bytes",
            "uploaded_bytes",
            "part_progress",
            "part_uploaded_bytes",
            "part_total_bytes",
            "current_part",
            "total_parts",
            "status",
            "silent",
            "send_as",
            "caption",
        ):
            assert key in row
        assert row["total_bytes"] == 10
        assert row["uploaded_bytes"] == 5
        assert row["part_progress"] == 50.0
        assert row["silent"] is True

        snap = _item_to_state_dict(item)
        assert snap["task_id"] == "recon-1"
        assert snap["total_bytes"] == 10
        assert snap["part_progress"] == 50.0
        assert snap["silent"] is True
    finally:
        global_qm.tasks.pop(item.id, None)


def test_batch_clear_and_delete_task_emit_snapshot(authorized_upload_client, tmp_path, monkeypatch):
    from app.routes.upload import queue_manager as global_qm

    snapshots = []

    async def _fake_emit_scoped(event, data, user_id=None):
        if event == "queue:snapshot":
            snapshots.append((event, data, user_id))

    monkeypatch.setattr("app.socket_handlers.emit_scoped_event", _fake_emit_scoped)

    f = tmp_path / "done.mp4"
    f.write_bytes(b"123")
    t_done = UploadItem("clear-1", f, "done.mp4", "me", is_temp_file=False)
    t_done.status = UploadStatus.COMPLETED
    t_canceled = UploadItem("clear-2", f, "canceled.mp4", "me", is_temp_file=False)
    t_canceled.status = UploadStatus.CANCELLED
    t_active = UploadItem("keep-3", f, "active.mp4", "me", is_temp_file=False)
    t_active.status = UploadStatus.QUEUED

    global_qm.tasks["clear-1"] = t_done
    global_qm.tasks["clear-2"] = t_canceled
    global_qm.tasks["keep-3"] = t_active
    try:
        res_clear = authorized_upload_client.post("/api/upload/batch/clear")
        assert res_clear.status_code == 200
        assert res_clear.json()["count"] == 2
        assert "clear-1" not in global_qm.tasks
        assert "clear-2" not in global_qm.tasks
        assert "keep-3" in global_qm.tasks
        assert len(snapshots) >= 1

        res_del = authorized_upload_client.delete("/api/tasks/keep-3")
        assert res_del.status_code == 200
        assert "keep-3" not in global_qm.tasks
        assert t_active.cancel_event.is_set()
    finally:
        for tid in ("clear-1", "clear-2", "keep-3"):
            global_qm.tasks.pop(tid, None)


@pytest.mark.asyncio
async def test_set_max_concurrent_one_strictly_serializes_uploads(tmp_path, monkeypatch):
    f1 = tmp_path / "a.mp4"
    f2 = tmp_path / "b.mp4"
    f1.write_bytes(b"1234")
    f2.write_bytes(b"5678")

    qm = QueueManager(max_concurrent=2)
    fake_client = SimpleNamespace(is_user_authorized=AsyncMock(return_value=True))
    monkeypatch.setattr(qm, "_resolve_client_for_item", AsyncMock(return_value=fake_client))

    active_now = 0
    max_observed = 0

    async def _slow_send(**kwargs):
        nonlocal active_now, max_observed
        active_now += 1
        max_observed = max(max_observed, active_now)
        await asyncio.sleep(0.05)
        kwargs["progress_callback"](4, 4)
        active_now -= 1
        return SimpleNamespace(id=999)

    monkeypatch.setattr("app.services.queue_manager.send_file_to_telegram", _slow_send)

    qm.start_workers()
    try:
        await asyncio.sleep(0.01)
        qm.set_max_concurrent(1)
        await qm.add_task(UploadItem("s-1", f1, "a.mp4", "me", is_temp_file=False))
        await qm.add_task(UploadItem("s-2", f2, "b.mp4", "me", is_temp_file=False))
        await asyncio.wait_for(qm.queue.join(), timeout=2.0)
        assert max_observed == 1
    finally:
        await qm.stop_workers()
