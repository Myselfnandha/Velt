use grammers_client::media::{Attribute, Uploaded};
use grammers_client::message::InputMessage;
use grammers_client::Client;
use grammers_tl_types as tl;
use serde::Serialize;
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};
use tokio::io::{AsyncReadExt, AsyncSeekExt};
use tokio::sync::{watch, Mutex, RwLock, Semaphore};

use crate::cache::CHUNK_PAGE_SIZE;
use crate::safety::{extract_flood_wait_secs, AntiBanPacer};
use crate::session::MultiAccountPool;

const BIG_FILE_THRESHOLD: u64 = 10 * 1024 * 1024;
const UPLOAD_WORKERS: usize = 4;

#[derive(Clone, Debug, Serialize)]
pub struct TaskSnapshot {
    pub task_id: String,
    pub kind: String,
    pub status: String,
    pub progress_bytes: u64,
    pub total_bytes: u64,
    pub speed_bps: u64,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
}

struct TaskEntry {
    task_id: String,
    kind: String,
    status: RwLock<String>,
    progress_bytes: AtomicU64,
    total_bytes: u64,
    speed_bps: AtomicU64,
    error: RwLock<Option<String>>,
    started_at: Instant,
    cancelled: AtomicBool,
    cancel_tx: watch::Sender<bool>,
}

impl TaskEntry {
    fn is_cancelled(&self) -> bool {
        self.cancelled.load(Ordering::Acquire)
    }

    fn cancel(&self) {
        self.cancelled.store(true, Ordering::Release);
        let _ = self.cancel_tx.send(true);
    }

    fn subscribe_cancel(&self) -> watch::Receiver<bool> {
        self.cancel_tx.subscribe()
    }

    async fn snapshot(&self) -> TaskSnapshot {
        let status = self.status.read().await.clone();
        let error = self.error.read().await.clone();
        TaskSnapshot {
            task_id: self.task_id.clone(),
            kind: self.kind.clone(),
            status,
            progress_bytes: self.progress_bytes.load(Ordering::Relaxed),
            total_bytes: self.total_bytes,
            speed_bps: self.speed_bps.load(Ordering::Relaxed),
            error,
        }
    }
}

struct TaskStore {
    tasks: HashMap<String, Arc<TaskEntry>>,
    task_order: Vec<String>,
}

pub struct UploadEngine {
    pacer: Arc<AntiBanPacer>,
    upload_semaphore: Arc<Semaphore>,
    tasks: RwLock<TaskStore>,
}

impl UploadEngine {
    pub fn new(pacer: Arc<AntiBanPacer>, max_concurrent_parts: usize) -> Self {
        Self {
            pacer,
            upload_semaphore: Arc::new(Semaphore::new(max_concurrent_parts.max(1))),
            tasks: RwLock::new(TaskStore {
                tasks: HashMap::new(),
                task_order: Vec::new(),
            }),
        }
    }

    pub async fn list_tasks(&self) -> Vec<TaskSnapshot> {
        let entries: Vec<Arc<TaskEntry>> = {
            let store = self.tasks.read().await;
            store
                .task_order
                .iter()
                .rev()
                .filter_map(|id| store.tasks.get(id).cloned())
                .collect()
        };
        let mut out = Vec::with_capacity(entries.len());
        for e in entries {
            out.push(e.snapshot().await);
        }
        out
    }

    pub async fn get_task(&self, task_id: &str) -> Option<TaskSnapshot> {
        let entry = self.tasks.read().await.tasks.get(task_id).cloned()?;
        Some(entry.snapshot().await)
    }

    pub async fn cancel_upload(&self, task_id: &str) -> Option<TaskSnapshot> {
        let entry = self.tasks.read().await.tasks.get(task_id).cloned()?;
        let mut status = entry.status.write().await;
        if matches!(status.as_str(), "queued" | "running") {
            entry.cancel();
            *status = "cancelled".to_string();
        }
        drop(status);
        Some(entry.snapshot().await)
    }

    pub async fn start_upload(
        self: &Arc<Self>,
        pool: Arc<MultiAccountPool>,
        chat_id: i64,
        file_path: String,
        filename: String,
        mime_type: String,
        caption: String,
    ) -> Result<String, String> {
        let path = PathBuf::from(&file_path);
        let meta = tokio::fs::metadata(&path)
            .await
            .map_err(|e| format!("Cannot read upload file {file_path}: {e}"))?;
        if !meta.is_file() {
            return Err("Upload path is not a file".to_string());
        }
        let total_bytes = meta.len();
        if total_bytes == 0 {
            return Err("Cannot upload empty file (0 bytes)".to_string());
        }

        let _primary = pool
            .primary_slot()
            .await
            .ok_or_else(|| "Primary account not connected".to_string())?;

        let task_id = random_hex_id(12);
        let (cancel_tx, _) = watch::channel(false);
        let entry = Arc::new(TaskEntry {
            task_id: task_id.clone(),
            kind: "upload".to_string(),
            status: RwLock::new("queued".to_string()),
            progress_bytes: AtomicU64::new(0),
            total_bytes,
            speed_bps: AtomicU64::new(0),
            error: RwLock::new(None),
            started_at: Instant::now(),
            cancelled: AtomicBool::new(false),
            cancel_tx,
        });

        {
            let mut store = self.tasks.write().await;
            if store.task_order.len() >= 100 {
                let oldest = store.task_order.remove(0);
                store.tasks.remove(&oldest);
            }
            store.task_order.push(task_id.clone());
            store.tasks.insert(task_id.clone(), Arc::clone(&entry));
        }

        let engine = Arc::clone(self);
        tokio::spawn(async move {
            {
                let mut status = entry.status.write().await;
                if entry.is_cancelled() || status.as_str() == "cancelled" {
                    *status = "cancelled".to_string();
                    return;
                }
                *status = "running".to_string();
            }
            match engine
                .run_upload_job(
                    pool,
                    Arc::clone(&entry),
                    chat_id,
                    path,
                    filename,
                    mime_type,
                    caption,
                    total_bytes,
                )
                .await
            {
                Ok(()) => {
                    if entry.is_cancelled() {
                        *entry.status.write().await = "cancelled".to_string();
                    } else {
                        *entry.status.write().await = "completed".to_string();
                    }
                }
                Err(e) => {
                    if entry.is_cancelled() {
                        *entry.status.write().await = "cancelled".to_string();
                    } else {
                        *entry.error.write().await = Some(e);
                        *entry.status.write().await = "failed".to_string();
                    }
                }
            }
        });

        Ok(task_id)
    }

    #[allow(clippy::too_many_arguments)]
    async fn run_upload_job(
        &self,
        pool: Arc<MultiAccountPool>,
        entry: Arc<TaskEntry>,
        chat_id: i64,
        path: PathBuf,
        filename: String,
        mime_type: String,
        caption: String,
        total_bytes: u64,
    ) -> Result<(), String> {
        let slot0 = pool
            .primary_slot()
            .await
            .ok_or_else(|| "Primary account disconnected".to_string())?;

        let peer_ref = slot0.resolve_peer_ref_with_dialogs(chat_id).await?;

        let file_id = random_i64();
        let part_size = CHUNK_PAGE_SIZE as u64;
        let total_parts = total_bytes.div_ceil(part_size) as i32;
        let is_big = total_bytes > BIG_FILE_THRESHOLD;

        let clean_name = if filename.trim().is_empty() {
            path.file_name()
                .and_then(|n| n.to_str())
                .unwrap_or("upload.bin")
                .to_string()
        } else {
            filename
        };

        let uploaded = if is_big {
            let file = tokio::fs::File::open(&path)
                .await
                .map_err(|e| format!("open file: {e}"))?;
            let reader = Arc::new(Mutex::new((file, 0i32)));
            let mut workers = Vec::with_capacity(UPLOAD_WORKERS);

            for _ in 0..UPLOAD_WORKERS {
                let reader_ref = Arc::clone(&reader);
                let slot_ref = Arc::clone(&slot0);
                let entry_ref = Arc::clone(&entry);
                let pacer_ref = Arc::clone(&self.pacer);
                let sem_ref = Arc::clone(&self.upload_semaphore);

                workers.push(tokio::spawn(async move {
                    loop {
                        if entry_ref.is_cancelled() {
                            return Err("Upload cancelled".to_string());
                        }
                        let (part_idx, chunk) = {
                            let mut guard = reader_ref.lock().await;
                            let idx = guard.1;
                            if idx >= total_parts {
                                break;
                            }
                            let offset = (idx as u64) * part_size;
                            guard.1 += 1;
                            guard
                                .0
                                .seek(std::io::SeekFrom::Start(offset))
                                .await
                                .map_err(|e| format!("seek upload file: {e}"))?;
                            let to_read = (total_bytes - offset).min(part_size) as usize;
                            let mut buf = vec![0u8; to_read];
                            guard
                                .0
                                .read_exact(&mut buf)
                                .await
                                .map_err(|e| format!("read upload file: {e}"))?;
                            (idx, buf)
                        };

                        let client = slot_ref.next_bulk_client();
                        upload_part_with_retry(
                            &client,
                            &pacer_ref,
                            &sem_ref,
                            0,
                            file_id,
                            part_idx,
                            total_parts,
                            chunk,
                            true,
                            &entry_ref,
                        )
                        .await?;
                    }
                    Ok::<(), String>(())
                }));
            }

            for w in workers {
                w.await.map_err(|e| format!("upload worker panic: {e}"))??;
            }

            Uploaded::from_raw(
                tl::types::InputFileBig {
                    id: file_id,
                    parts: total_parts,
                    name: clean_name.clone(),
                }
                .into(),
            )
        } else {
            let mut file = tokio::fs::File::open(&path)
                .await
                .map_err(|e| format!("open file: {e}"))?;
            let mut md5 = md5::Context::new();

            for part_idx in 0..total_parts {
                if entry.is_cancelled() {
                    return Err("Upload cancelled".to_string());
                }
                let offset = (part_idx as u64) * part_size;
                let to_read = (total_bytes - offset).min(part_size) as usize;
                let mut buf = vec![0u8; to_read];
                file.read_exact(&mut buf)
                    .await
                    .map_err(|e| format!("read upload file: {e}"))?;
                md5.consume(&buf);

                upload_part_with_retry(
                    &slot0.express_client,
                    &self.pacer,
                    &self.upload_semaphore,
                    0,
                    file_id,
                    part_idx,
                    total_parts,
                    buf,
                    false,
                    &entry,
                )
                .await?;
            }

            Uploaded::from_raw(
                tl::types::InputFile {
                    id: file_id,
                    parts: total_parts,
                    name: clean_name.clone(),
                    md5_checksum: format!("{:x}", md5.finalize()),
                }
                .into(),
            )
        };

        let mut msg = InputMessage::new().text(caption);
        if !mime_type.trim().is_empty() {
            msg = msg.mime_type(mime_type.trim());
        }
        let mime_lower = mime_type.to_ascii_lowercase();
        let name_lower = clean_name.to_ascii_lowercase();
        if mime_lower.starts_with("video/")
            || name_lower.ends_with(".mp4")
            || name_lower.ends_with(".mkv")
            || name_lower.ends_with(".mov")
            || name_lower.ends_with(".webm")
        {
            msg = msg.document(uploaded).attribute(Attribute::Video {
                round_message: false,
                supports_streaming: true,
                duration: Duration::ZERO,
                w: 0,
                h: 0,
            });
        } else if mime_lower.starts_with("image/")
            && !mime_lower.contains("gif")
            && !mime_lower.contains("svg")
            && !is_big
        {
            msg = msg.photo(uploaded);
        } else {
            msg = msg.file(uploaded);
        }

        if entry.is_cancelled() {
            return Err("Upload cancelled".to_string());
        }

        slot0
            .express_client
            .send_message(peer_ref, msg)
            .await
            .map_err(|e| format!("send uploaded media: {e}"))?;

        Ok(())
    }
}

#[allow(clippy::too_many_arguments)]
async fn upload_part_with_retry(
    client: &Client,
    pacer: &AntiBanPacer,
    semaphore: &Semaphore,
    slot: usize,
    file_id: i64,
    file_part: i32,
    file_total_parts: i32,
    bytes: Vec<u8>,
    is_big: bool,
    entry: &TaskEntry,
) -> Result<(), String> {
    let bytes_len = bytes.len();
    let mut cancel_rx = entry.subscribe_cancel();
    for attempt in 0..4 {
        if entry.is_cancelled() {
            return Err("Upload cancelled".to_string());
        }
        tokio::select! {
            _ = pacer.wait_for_slot(slot, bytes_len, false) => {}
            _ = cancel_rx.changed() => {
                if entry.is_cancelled() {
                    return Err("Upload cancelled".to_string());
                }
            }
        }
        let _permit = tokio::select! {
            res = semaphore.acquire() => res.map_err(|e| e.to_string())?,
            _ = cancel_rx.changed() => {
                if entry.is_cancelled() {
                    return Err("Upload cancelled".to_string());
                }
                semaphore.acquire().await.map_err(|e| e.to_string())?
            }
        };

        let invoke_res = if is_big {
            let req = tl::functions::upload::SaveBigFilePart {
                file_id,
                file_part,
                file_total_parts,
                bytes: bytes.clone(),
            };
            tokio::select! {
                res = tokio::time::timeout(Duration::from_secs(25), client.invoke(&req)) => res,
                _ = cancel_rx.changed() => {
                    if entry.is_cancelled() {
                        return Err("Upload cancelled".to_string());
                    }
                    tokio::time::timeout(Duration::from_secs(25), client.invoke(&req)).await
                }
            }
        } else {
            let req = tl::functions::upload::SaveFilePart {
                file_id,
                file_part,
                bytes: bytes.clone(),
            };
            tokio::select! {
                res = tokio::time::timeout(Duration::from_secs(25), client.invoke(&req)) => res,
                _ = cancel_rx.changed() => {
                    if entry.is_cancelled() {
                        return Err("Upload cancelled".to_string());
                    }
                    tokio::time::timeout(Duration::from_secs(25), client.invoke(&req)).await
                }
            }
        };

        match invoke_res {
            Ok(Ok(true)) => {
                pacer.report_success(slot, bytes_len).await;
                let done = entry
                    .progress_bytes
                    .fetch_add(bytes_len as u64, Ordering::Relaxed)
                    + bytes_len as u64;
                let elapsed = entry.started_at.elapsed().as_secs_f64().max(0.05);
                entry
                    .speed_bps
                    .store((done as f64 / elapsed) as u64, Ordering::Relaxed);
                return Ok(());
            }
            Ok(Ok(false)) => {
                if attempt == 3 {
                    return Err("Telegram rejected uploaded file part".to_string());
                }
            }
            Ok(Err(e)) => {
                let err_str = format!("{e:?}");
                if let Some(wait_secs) = extract_flood_wait_secs(&err_str) {
                    pacer.report_flood_wait(slot, wait_secs).await;
                    if attempt == 3 {
                        return Err(format!("FLOOD_WAIT_{wait_secs}: {err_str}"));
                    }
                    continue;
                }
                if attempt == 3 {
                    return Err(format!("SaveFilePart error: {err_str}"));
                }
            }
            Err(_) => {
                if attempt == 3 {
                    return Err("SaveFilePart timed out after 25s".to_string());
                }
            }
        }
        tokio::select! {
            _ = tokio::time::sleep(Duration::from_millis(250 * (attempt as u64 + 1))) => {}
            _ = cancel_rx.changed() => {
                if entry.is_cancelled() {
                    return Err("Upload cancelled".to_string());
                }
            }
        }
    }
    Err("Upload part failed".to_string())
}

pub fn random_hex_id(bytes_len: usize) -> String {
    let mut buf = vec![0u8; bytes_len];
    if getrandom::fill(&mut buf).is_err() {
        let nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos())
            .unwrap_or(1);
        return format!("{nanos:016x}");
    }
    let mut s = String::with_capacity(bytes_len * 2);
    for b in buf {
        use std::fmt::Write;
        let _ = write!(&mut s, "{b:02x}");
    }
    s
}

fn random_i64() -> i64 {
    let mut buf = [0u8; 8];
    if getrandom::fill(&mut buf).is_ok() {
        i64::from_le_bytes(buf)
    } else {
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos() as i64)
            .unwrap_or(123456789)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn make_test_entry(id: &str, status: &str) -> Arc<TaskEntry> {
        let (cancel_tx, _) = watch::channel(false);
        Arc::new(TaskEntry {
            task_id: id.to_string(),
            kind: "upload".to_string(),
            status: RwLock::new(status.to_string()),
            progress_bytes: AtomicU64::new(0),
            total_bytes: 1024,
            speed_bps: AtomicU64::new(0),
            error: RwLock::new(None),
            started_at: Instant::now(),
            cancelled: AtomicBool::new(false),
            cancel_tx,
        })
    }

    #[tokio::test]
    async fn test_upload_cancel_and_task_store_ordering() {
        let pacer = Arc::new(AntiBanPacer::new(16.0, 48.0, 24.0));
        let engine = UploadEngine::new(pacer, 4);

        assert!(engine.cancel_upload("nonexistent").await.is_none());

        {
            let mut store = engine.tasks.write().await;
            let e1 = make_test_entry("t1", "running");
            let e2 = make_test_entry("t2", "completed");
            store.task_order.push("t1".to_string());
            store.tasks.insert("t1".to_string(), e1);
            store.task_order.push("t2".to_string());
            store.tasks.insert("t2".to_string(), e2);
        }

        let listed = engine.list_tasks().await;
        assert_eq!(listed.len(), 2);
        assert_eq!(listed[0].task_id, "t2");
        assert_eq!(listed[1].task_id, "t1");

        let cancelled = engine.cancel_upload("t1").await.expect("t1 exists");
        assert_eq!(cancelled.status, "cancelled");

        // Completed task remains completed on cancel_upload
        let completed = engine.cancel_upload("t2").await.expect("t2 exists");
        assert_eq!(completed.status, "completed");
    }

    #[tokio::test]
    async fn test_upload_cancel_propagates_watch_and_flag() {
        let pacer = Arc::new(AntiBanPacer::new(16.0, 48.0, 24.0));
        let engine = UploadEngine::new(pacer, 4);

        let entry = make_test_entry("q1", "queued");
        let mut rx = entry.subscribe_cancel();
        assert!(!*rx.borrow());
        assert!(!entry.is_cancelled());

        {
            let mut store = engine.tasks.write().await;
            store.task_order.push("q1".to_string());
            store.tasks.insert("q1".to_string(), Arc::clone(&entry));
        }

        let snap = engine.cancel_upload("q1").await.expect("q1 exists");
        assert_eq!(snap.status, "cancelled");
        assert!(entry.is_cancelled());
        tokio::time::timeout(Duration::from_secs(1), rx.changed())
            .await
            .expect("cancel_tx must notify watch receiver without delay")
            .expect("sender must remain open");
        assert!(*rx.borrow());
    }

    #[tokio::test]
    async fn test_upload_start_validation_errors() {
        let pacer = Arc::new(AntiBanPacer::new(16.0, 48.0, 24.0));
        let engine = Arc::new(UploadEngine::new(pacer, 4));
        let pool = Arc::new(MultiAccountPool::new([0x11u8; 32]));

        let base = std::env::temp_dir().join(format!("tg_core_upload_val_{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&base);
        std::fs::create_dir_all(&base).unwrap();

        // Missing file
        let missing = base.join("does_not_exist.bin");
        let err = engine
            .start_upload(
                Arc::clone(&pool),
                123,
                missing.to_string_lossy().to_string(),
                "does_not_exist.bin".to_string(),
                "application/octet-stream".to_string(),
                String::new(),
            )
            .await
            .unwrap_err();
        assert!(err.contains("Cannot read upload file"));

        // Directory instead of file
        let err_dir = engine
            .start_upload(
                Arc::clone(&pool),
                123,
                base.to_string_lossy().to_string(),
                "dir".to_string(),
                "application/octet-stream".to_string(),
                String::new(),
            )
            .await
            .unwrap_err();
        assert!(err_dir.contains("not a file"));

        // Empty 0-byte file
        let empty = base.join("empty.bin");
        std::fs::write(&empty, b"").unwrap();
        let err_empty = engine
            .start_upload(
                Arc::clone(&pool),
                123,
                empty.to_string_lossy().to_string(),
                "empty.bin".to_string(),
                "application/octet-stream".to_string(),
                String::new(),
            )
            .await
            .unwrap_err();
        assert!(err_empty.contains("empty file"));

        // Valid non-empty file, but primary account not connected
        let valid = base.join("valid.bin");
        std::fs::write(&valid, b"hello world").unwrap();
        let err_pool = engine
            .start_upload(
                pool,
                123,
                valid.to_string_lossy().to_string(),
                "valid.bin".to_string(),
                "application/octet-stream".to_string(),
                String::new(),
            )
            .await
            .unwrap_err();
        assert!(err_pool.contains("Primary account not connected"));

        let _ = std::fs::remove_dir_all(&base);
    }

    #[tokio::test]
    async fn test_upload_concurrent_list_start_cancel_no_deadlock() {
        let pacer = Arc::new(AntiBanPacer::new(16.0, 48.0, 24.0));
        let engine = Arc::new(UploadEngine::new(pacer, 4));
        let pool = Arc::new(MultiAccountPool::new([0x22u8; 32]));

        let base = std::env::temp_dir().join(format!("tg_core_upload_conc_{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&base);
        std::fs::create_dir_all(&base).unwrap();
        let sample = base.join("sample.bin");
        std::fs::write(&sample, b"payload").unwrap();

        let mut entries = Vec::new();
        {
            let mut store = engine.tasks.write().await;
            for i in 0..20 {
                let id = format!("task-{i}");
                let e = make_test_entry(&id, "running");
                store.task_order.push(id.clone());
                store.tasks.insert(id, Arc::clone(&e));
                entries.push(e);
            }
        }

        let work = async {
            let mut handles = Vec::new();

            // Concurrent list_tasks() & get_task() readers
            for _ in 0..4 {
                let eng = Arc::clone(&engine);
                handles.push(tokio::spawn(async move {
                    for i in 0..40 {
                        let list = eng.list_tasks().await;
                        assert!(!list.is_empty());
                        let _ = eng.get_task(&format!("task-{}", i % 20)).await;
                        tokio::task::yield_now().await;
                    }
                }));
            }

            // Concurrent cancel_upload() callers
            for w in 0..4 {
                let eng = Arc::clone(&engine);
                handles.push(tokio::spawn(async move {
                    for i in 0..20 {
                        let id = format!("task-{}", (i + w) % 20);
                        let _ = eng.cancel_upload(&id).await;
                        tokio::task::yield_now().await;
                    }
                }));
            }

            // Concurrent start_upload() callers + simulated store writes
            for w in 0..4 {
                let eng = Arc::clone(&engine);
                let p = Arc::clone(&pool);
                let path_str = sample.to_string_lossy().to_string();
                handles.push(tokio::spawn(async move {
                    for i in 0..15 {
                        let _ = eng
                            .start_upload(
                                Arc::clone(&p),
                                100,
                                path_str.clone(),
                                "sample.bin".to_string(),
                                "application/octet-stream".to_string(),
                                String::new(),
                            )
                            .await;
                        let dyn_id = format!("dyn-{w}-{i}");
                        let dyn_entry = make_test_entry(&dyn_id, "queued");
                        {
                            let mut store = eng.tasks.write().await;
                            store.task_order.push(dyn_id.clone());
                            store.tasks.insert(dyn_id.clone(), Arc::clone(&dyn_entry));
                        }
                        *dyn_entry.status.write().await = "running".to_string();
                        let _ = eng.cancel_upload(&dyn_id).await;
                    }
                }));
            }

            for h in handles {
                h.await.unwrap();
            }
        };

        tokio::time::timeout(Duration::from_secs(5), work)
            .await
            .expect("concurrent list_tasks/start_upload/cancel_upload must not deadlock");

        for e in &entries {
            assert!(e.is_cancelled(), "all pre-seeded tasks must be cancelled");
            assert_eq!(*e.status.read().await, "cancelled");
        }
        let _ = std::fs::remove_dir_all(&base);
    }
}
