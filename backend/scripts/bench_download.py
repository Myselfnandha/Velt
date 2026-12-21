#!/usr/bin/env python3
"""
Repeatable Telegram MTProto download benchmark for TG_TOOL.

Downloads the same large file (>200 MB) N times (default: 3) through the
production StreamEngine pipeline and reports:
- per-run and median sustained MB/s
- target DC id
- worker count
- process CPU utilization (%)

Usage:
    python3 scripts/bench_download.py --chat <chat_id_or_me> --message-id <msg_id>
"""

import argparse
import asyncio
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

import psutil

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _extract_doc_info(message):
    media = getattr(message, "media", None)
    doc = getattr(media, "document", None) or getattr(message, "document", None)
    if doc is not None:
        size = int(getattr(doc, "size", 0) or 0)
        dc_id = getattr(doc, "dc_id", None)
        name = "bench_file.bin"
        for attr in getattr(doc, "attributes", []) or []:
            fn = getattr(attr, "file_name", None)
            if fn:
                name = fn
                break
        return size, dc_id, name
    file_obj = getattr(message, "file", None)
    if file_obj is not None:
        return int(getattr(file_obj, "size", 0) or 0), None, getattr(file_obj, "name", "bench_file.bin") or "bench_file.bin"
    return 0, None, "bench_file.bin"


async def run_benchmark(args: argparse.Namespace) -> int:
    from telethon import errors
    from app.telegram_client import TelegramClientManager, sender_pool
    from app.services.stream_engine import stream_engine
    from app.services.rate_governor import rate_governor
    from app.services.stream_buffer import stream_buffer
    from app.services.stream_cache import stream_cache_service
    from app.services.rust_bridge import rust_bridge

    if not args.use_rust:
        rust_bridge.trip_circuit(3600.0)

    try:
        return await _run_benchmark_inner(
            args, TelegramClientManager, stream_engine, rate_governor, stream_buffer, stream_cache_service, errors
        )
    except errors.FloodWaitError as fwe:
        print(f"FLOOD_WAIT: {fwe.seconds}s — stopping immediately per safety policy.", file=sys.stderr)
        return 3
    finally:
        try:
            await stream_engine.shutdown()
        except Exception:
            pass
        try:
            await sender_pool.disconnect_all()
        except Exception:
            pass
        try:
            await TelegramClientManager.disconnect()
        except Exception:
            pass


async def _run_benchmark_inner(args, TelegramClientManager, stream_engine, rate_governor, stream_buffer, stream_cache_service, errors) -> int:
    client = await TelegramClientManager.get_client()
    if not await client.is_user_authorized():
        print("ERROR: No authenticated Telegram session is available.", file=sys.stderr)
        return 2

    chat_target = int(args.chat) if str(args.chat).lstrip("-").isdigit() else args.chat
    msg = await client.get_messages(chat_target, ids=args.message_id)
    if not msg or not getattr(msg, "media", None):
        print(f"ERROR: Message {args.message_id} in {args.chat!r} has no downloadable media.", file=sys.stderr)
        return 2

    file_size, doc_dc_id, filename = _extract_doc_info(msg)
    client_dc_id = getattr(getattr(client, "session", None), "dc_id", None)
    dc_id = doc_dc_id or client_dc_id

    if file_size <= 0:
        print("ERROR: Could not determine media file size.", file=sys.stderr)
        return 2

    min_bytes = 200 * 1024 * 1024
    if file_size < min_bytes and not args.allow_small:
        print(
            f"ERROR: File {filename!r} is {file_size / (1024 * 1024):.2f} MB (< 200 MB). "
            "Provide a >200 MB file or pass --allow-small.",
            file=sys.stderr,
        )
        return 2

    total_projected_gb = (file_size * args.runs) / (1024 ** 3)
    if total_projected_gb > args.max_total_gb:
        print(
            f"ERROR: {args.runs} runs of {file_size / (1024 ** 2):.1f} MB = {total_projected_gb:.2f} GB, "
            f"which exceeds --max-total-gb={args.max_total_gb:.2f}.",
            file=sys.stderr,
        )
        return 2

    if args.max_senders:
        from app.telegram_client import sender_pool
        sender_pool.set_max_senders(args.max_senders)
        if dc_id:
            await sender_pool.prewarm_dc(client, dc_id, target_hot_senders=args.max_senders)

    worker_count = args.workers or int(os.getenv("TG_STREAM_WORKERS", "8"))
    proc = psutil.Process(os.getpid())

    print(f"Target: chat={args.chat!r} msg_id={args.message_id} file={filename!r}", flush=True)
    print(f"Size: {file_size / (1024 * 1024):.2f} MB ({file_size:,} bytes) | DC: {dc_id} | Workers: {worker_count} | Runs: {args.runs}", flush=True)
    print(f"Governor rate: {rate_governor._rate:.2f} MB/s (min={rate_governor._min_rate}, max={rate_governor._max_rate})", flush=True)
    print("-" * 72, flush=True)

    speeds_mbs = []
    cpu_pcts = []

    with tempfile.TemporaryDirectory(prefix="tg_bench_") as tmpdir:
        out_path = Path(args.output) if args.output else Path(tmpdir) / "bench_payload.bin"

        for run_idx in range(1, args.runs + 1):
            stream_buffer.clear()
            stream_cache_service.clear_cache()
            if out_path.exists():
                out_path.unlink()

            cpu_before = proc.cpu_times()
            t0 = time.perf_counter()
            downloaded = 0

            with open(out_path, "wb") as f:
                async for chunk in stream_engine.stream_media(
                    client=client,
                    chat_id=args.chat,
                    message_id=args.message_id,
                    start=0,
                    length=file_size,
                    file_size=file_size,
                    is_media_player=False,
                    clean_name=filename,
                    message=msg,
                    request_id=f"bench_run_{run_idx}",
                ):
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)

            elapsed = time.perf_counter() - t0
            cpu_after = proc.cpu_times()
            cpu_time = (cpu_after.user - cpu_before.user) + (cpu_after.system - cpu_before.system)
            cpu_pct = (cpu_time / elapsed) * 100.0 if elapsed > 0 else 0.0
            mb_s = (downloaded / (1024 * 1024)) / elapsed if elapsed > 0 else 0.0

            speeds_mbs.append(mb_s)
            cpu_pcts.append(cpu_pct)
            print(
                f"Run {run_idx}/{args.runs}: {downloaded / (1024 * 1024):.2f} MB in {elapsed:.2f}s "
                f"| {mb_s:.2f} MB/s | CPU {cpu_pct:.1f}%",
                flush=True,
            )

    med_speed = statistics.median(speeds_mbs)
    med_cpu = statistics.median(cpu_pcts)
    print("-" * 72)
    print(
        f"MEDIAN: {med_speed:.2f} MB/s | DC: {dc_id} | Workers: {worker_count} | CPU: {med_cpu:.1f}%"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="TG_TOOL repeatable MTProto download benchmark")
    parser.add_argument("--chat", default="me", help="Chat ID, username, or 'me'")
    parser.add_argument("--message-id", type=int, required=True, help="Message ID of >200 MB media")
    parser.add_argument("--runs", type=int, default=3, help="Number of benchmark runs (default: 3)")
    parser.add_argument("--workers", type=int, default=None, help="Override reported/configured worker count")
    parser.add_argument("--max-senders", type=int, default=None, help="Override max persistent MTProto senders per DC")
    parser.add_argument("--output", default=None, help="Optional output file path")
    parser.add_argument("--max-total-gb", type=float, default=2.0, help="Safety cap on total GB downloaded")
    parser.add_argument("--allow-small", action="store_true", help="Allow files smaller than 200 MB")
    parser.add_argument("--use-rust", action="store_true", help="Allow tg-rust-core instead of Python Telethon")
    args = parser.parse_args()

    return asyncio.run(run_benchmark(args))


if __name__ == "__main__":
    raise SystemExit(main())
