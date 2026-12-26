use bytes::Bytes;
use std::collections::{HashMap, VecDeque};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::UNIX_EPOCH;

pub const CHUNK_PAGE_SIZE: usize = 512 * 1024;
pub const DEFAULT_RAM_CACHE_BYTES: usize = 32 * 1024 * 1024;
pub const DEFAULT_DISK_CACHE_MAX_MB: u64 = 512;

#[derive(Hash, PartialEq, Eq, Clone, Copy, Debug)]
pub struct PageKey {
    pub dc_id: i32,
    pub doc_id: i64,
    pub offset: i64,
}

struct RamCacheInner {
    map: HashMap<PageKey, Bytes>,
    order: VecDeque<PageKey>,
    current_bytes: usize,
    max_bytes: usize,
}

pub struct RamRingCache {
    inner: Mutex<RamCacheInner>,
    bytes_metric: AtomicU64,
}

impl RamRingCache {
    pub fn new(max_bytes: usize) -> Self {
        Self {
            inner: Mutex::new(RamCacheInner {
                map: HashMap::new(),
                order: VecDeque::new(),
                current_bytes: 0,
                max_bytes,
            }),
            bytes_metric: AtomicU64::new(0),
        }
    }

    pub fn get(&self, key: &PageKey) -> Option<Bytes> {
        let mut inner = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let data = inner.map.get(key).cloned()?;
        if let Some(pos) = inner.order.iter().position(|k| k == key) {
            inner.order.remove(pos);
            inner.order.push_back(*key);
        }
        Some(data)
    }

    pub fn insert(&self, key: PageKey, data: Bytes) {
        if data.is_empty() {
            return;
        }
        let mut inner = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        if inner.max_bytes == 0 {
            return;
        }
        if data.len() > inner.max_bytes {
            return;
        }
        if let Some(prev) = inner.map.remove(&key) {
            inner.current_bytes = inner.current_bytes.saturating_sub(prev.len());
            if let Some(pos) = inner.order.iter().position(|k| k == &key) {
                inner.order.remove(pos);
            }
        }
        while inner.current_bytes + data.len() > inner.max_bytes {
            let Some(oldest) = inner.order.pop_front() else {
                break;
            };
            if let Some(removed) = inner.map.remove(&oldest) {
                inner.current_bytes = inner.current_bytes.saturating_sub(removed.len());
            }
        }
        inner.current_bytes += data.len();
        inner.order.push_back(key);
        inner.map.insert(key, data);
        self.bytes_metric
            .store(inner.current_bytes as u64, Ordering::Relaxed);
    }

    pub fn current_bytes(&self) -> u64 {
        self.bytes_metric.load(Ordering::Relaxed)
    }

    pub fn clear(&self) -> u64 {
        let mut inner = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let freed = inner.current_bytes as u64;
        inner.map.clear();
        inner.order.clear();
        inner.current_bytes = 0;
        self.bytes_metric.store(0, Ordering::Relaxed);
        freed
    }
}

#[derive(Clone, Debug)]
struct DiskEntry {
    path: PathBuf,
    size: u64,
    lru_seq: u64,
}

struct DiskIndex {
    entries: HashMap<String, DiskEntry>,
    total_bytes: u64,
    next_seq: u64,
}

static DISK_TMP_SEQ: AtomicU64 = AtomicU64::new(1);

pub struct DiskLruCache {
    chunks_dir: PathBuf,
    thumbs_dir: PathBuf,
    max_bytes: AtomicU64,
    total_bytes_metric: AtomicU64,
    index: Mutex<DiskIndex>,
}

impl DiskLruCache {
    pub fn new(cache_root: &Path, max_mb: u64) -> Result<Self, String> {
        let chunks_dir = cache_root.join("chunks");
        let thumbs_dir = cache_root.join("thumbs");
        std::fs::create_dir_all(&chunks_dir)
            .map_err(|e| format!("create chunks dir {chunks_dir:?}: {e}"))?;
        std::fs::create_dir_all(&thumbs_dir)
            .map_err(|e| format!("create thumbs dir {thumbs_dir:?}: {e}"))?;

        let mut initial_items: Vec<(String, PathBuf, u64, u128)> = Vec::new();
        for dir in [&chunks_dir, &thumbs_dir] {
            if let Ok(rd) = std::fs::read_dir(dir) {
                for entry in rd.flatten() {
                    let path = entry.path();
                    let name = entry.file_name().to_string_lossy().to_string();
                    if name.contains(".tmp.") {
                        let _ = std::fs::remove_file(&path);
                        continue;
                    }
                    if let Ok(meta) = entry.metadata() {
                        if meta.is_file() {
                            let mtime = meta
                                .modified()
                                .ok()
                                .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
                                .map(|d| d.as_nanos())
                                .unwrap_or(0);
                            let rel_key = format!(
                                "{}/{}",
                                dir.file_name().and_then(|n| n.to_str()).unwrap_or(""),
                                name
                            );
                            initial_items.push((rel_key, path, meta.len(), mtime));
                        }
                    }
                }
            }
        }

        initial_items.sort_by_key(|item| item.3);
        let mut entries = HashMap::with_capacity(initial_items.len());
        let mut total_bytes = 0u64;
        let mut seq = 1u64;
        for (key, path, size, _) in initial_items {
            total_bytes = total_bytes.saturating_add(size);
            entries.insert(
                key,
                DiskEntry {
                    path,
                    size,
                    lru_seq: seq,
                },
            );
            seq += 1;
        }

        let cache = Self {
            chunks_dir,
            thumbs_dir,
            max_bytes: AtomicU64::new(max_mb.saturating_mul(1024 * 1024)),
            total_bytes_metric: AtomicU64::new(total_bytes),
            index: Mutex::new(DiskIndex {
                entries,
                total_bytes,
                next_seq: seq,
            }),
        };
        cache.evict_to_budget();
        Ok(cache)
    }

    fn chunk_key_and_path(&self, dc_id: i32, doc_id: i64, offset: i64) -> (String, PathBuf) {
        let name = format!("c_{dc_id}_{doc_id}_{offset}.blk");
        (format!("chunks/{name}"), self.chunks_dir.join(name))
    }

    fn thumb_key_and_path(&self, chat_id: i64, message_id: i32) -> (String, PathBuf) {
        let name = format!("t_{chat_id}_{message_id}.jpg");
        (format!("thumbs/{name}"), self.thumbs_dir.join(name))
    }

    pub fn get_chunk(&self, dc_id: i32, doc_id: i64, offset: i64) -> Option<Bytes> {
        let (key, path) = self.chunk_key_and_path(dc_id, doc_id, offset);
        self.read_and_touch(&key, &path)
    }

    pub fn put_chunk(&self, dc_id: i32, doc_id: i64, offset: i64, data: &[u8]) {
        let (key, path) = self.chunk_key_and_path(dc_id, doc_id, offset);
        let _ = self.write_atomic_and_index(&key, &path, data);
    }

    pub fn get_thumb(&self, chat_id: i64, message_id: i32) -> Option<Bytes> {
        let (key, path) = self.thumb_key_and_path(chat_id, message_id);
        self.read_and_touch(&key, &path)
    }

    pub fn put_thumb(&self, chat_id: i64, message_id: i32, data: &[u8]) {
        let (key, path) = self.thumb_key_and_path(chat_id, message_id);
        let _ = self.write_atomic_and_index(&key, &path, data);
    }

    pub async fn get_chunk_async(
        self: &std::sync::Arc<Self>,
        dc_id: i32,
        doc_id: i64,
        offset: i64,
    ) -> Option<Bytes> {
        let cache = std::sync::Arc::clone(self);
        tokio::task::spawn_blocking(move || cache.get_chunk(dc_id, doc_id, offset))
            .await
            .ok()
            .flatten()
    }

    pub async fn put_chunk_async(
        self: &std::sync::Arc<Self>,
        dc_id: i32,
        doc_id: i64,
        offset: i64,
        data: Bytes,
    ) {
        let cache = std::sync::Arc::clone(self);
        let _ = tokio::task::spawn_blocking(move || {
            cache.put_chunk(dc_id, doc_id, offset, &data);
        })
        .await;
    }

    pub async fn get_thumb_async(
        self: &std::sync::Arc<Self>,
        chat_id: i64,
        message_id: i32,
    ) -> Option<Bytes> {
        let cache = std::sync::Arc::clone(self);
        tokio::task::spawn_blocking(move || cache.get_thumb(chat_id, message_id))
            .await
            .ok()
            .flatten()
    }

    pub async fn put_thumb_async(
        self: &std::sync::Arc<Self>,
        chat_id: i64,
        message_id: i32,
        data: Bytes,
    ) {
        let cache = std::sync::Arc::clone(self);
        let _ = tokio::task::spawn_blocking(move || {
            cache.put_thumb(chat_id, message_id, &data);
        })
        .await;
    }

    pub async fn set_max_mb_async(self: &std::sync::Arc<Self>, max_mb: u64) {
        let cache = std::sync::Arc::clone(self);
        let _ = tokio::task::spawn_blocking(move || {
            cache.set_max_mb(max_mb);
        })
        .await;
    }

    pub async fn clear_async(self: &std::sync::Arc<Self>) -> u64 {
        let cache = std::sync::Arc::clone(self);
        tokio::task::spawn_blocking(move || cache.clear())
            .await
            .unwrap_or(0)
    }

    fn read_and_touch(&self, key: &str, path: &Path) -> Option<Bytes> {
        let bytes = match std::fs::read(path) {
            Ok(b) => b,
            Err(_) => {
                let mut idx = self.index.lock().unwrap_or_else(|e| e.into_inner());
                if let Some(removed) = idx.entries.remove(key) {
                    idx.total_bytes = idx.total_bytes.saturating_sub(removed.size);
                    self.total_bytes_metric
                        .store(idx.total_bytes, Ordering::Relaxed);
                }
                return None;
            }
        };

        let mut idx = self.index.lock().unwrap_or_else(|e| e.into_inner());
        let seq = idx.next_seq;
        idx.next_seq += 1;
        if let Some(entry) = idx.entries.get_mut(key) {
            entry.lru_seq = seq;
        } else {
            let sz = bytes.len() as u64;
            idx.total_bytes = idx.total_bytes.saturating_add(sz);
            idx.entries.insert(
                key.to_string(),
                DiskEntry {
                    path: path.to_path_buf(),
                    size: sz,
                    lru_seq: seq,
                },
            );
            self.total_bytes_metric
                .store(idx.total_bytes, Ordering::Relaxed);
        }
        Some(Bytes::from(bytes))
    }

    fn write_atomic_and_index(&self, key: &str, path: &Path, data: &[u8]) -> Result<(), String> {
        let max_bytes = self.max_bytes.load(Ordering::Relaxed);
        if max_bytes == 0 || data.is_empty() || (data.len() as u64) > max_bytes {
            return Ok(());
        }

        let seq_id = DISK_TMP_SEQ.fetch_add(1, Ordering::Relaxed);
        let tmp_name = format!(
            "{}.tmp.{seq_id}",
            path.file_name().and_then(|n| n.to_str()).unwrap_or("cache")
        );
        let tmp_path = path.with_file_name(tmp_name);
        std::fs::write(&tmp_path, data).map_err(|e| format!("write cache tmp: {e}"))?;
        std::fs::rename(&tmp_path, path).map_err(|e| {
            let _ = std::fs::remove_file(&tmp_path);
            format!("rename cache tmp: {e}")
        })?;

        let new_size = data.len() as u64;
        let evicted_paths = {
            let mut idx = self.index.lock().unwrap_or_else(|e| e.into_inner());
            if let Some(old) = idx.entries.remove(key) {
                idx.total_bytes = idx.total_bytes.saturating_sub(old.size);
            }
            let seq = idx.next_seq;
            idx.next_seq += 1;
            idx.total_bytes = idx.total_bytes.saturating_add(new_size);
            idx.entries.insert(
                key.to_string(),
                DiskEntry {
                    path: path.to_path_buf(),
                    size: new_size,
                    lru_seq: seq,
                },
            );
            let paths = Self::evict_locked(&mut idx, max_bytes);
            self.total_bytes_metric
                .store(idx.total_bytes, Ordering::Relaxed);
            paths
        };
        for p in evicted_paths {
            let _ = std::fs::remove_file(p);
        }
        Ok(())
    }

    fn evict_locked(idx: &mut DiskIndex, max_bytes: u64) -> Vec<PathBuf> {
        if idx.total_bytes <= max_bytes {
            return Vec::new();
        }
        // fast path: avoid sorting when dropping one entry frees enough space
        if let Some((oldest_key, oldest_size)) = idx
            .entries
            .iter()
            .min_by_key(|(_, entry)| entry.lru_seq)
            .map(|(k, entry)| (k.clone(), entry.size))
        {
            if idx.total_bytes.saturating_sub(oldest_size) <= max_bytes {
                if let Some(entry) = idx.entries.remove(&oldest_key) {
                    idx.total_bytes = idx.total_bytes.saturating_sub(entry.size);
                    return vec![entry.path];
                }
            }
        }

        let mut by_age: Vec<(String, u64)> = idx
            .entries
            .iter()
            .map(|(k, v)| (k.clone(), v.lru_seq))
            .collect();
        by_age.sort_by_key(|(_, seq)| *seq);

        let mut evicted_paths = Vec::new();
        for (key, _) in by_age {
            if idx.total_bytes <= max_bytes {
                break;
            }
            if let Some(entry) = idx.entries.remove(&key) {
                idx.total_bytes = idx.total_bytes.saturating_sub(entry.size);
                evicted_paths.push(entry.path);
            }
        }
        evicted_paths
    }

    pub fn evict_to_budget(&self) {
        let max_bytes = self.max_bytes.load(Ordering::Relaxed);
        let evicted_paths = {
            let mut idx = self.index.lock().unwrap_or_else(|e| e.into_inner());
            let paths = Self::evict_locked(&mut idx, max_bytes);
            self.total_bytes_metric
                .store(idx.total_bytes, Ordering::Relaxed);
            paths
        };
        for p in evicted_paths {
            let _ = std::fs::remove_file(p);
        }
    }

    pub fn set_max_mb(&self, max_mb: u64) {
        self.max_bytes
            .store(max_mb.saturating_mul(1024 * 1024), Ordering::Relaxed);
        self.evict_to_budget();
    }

    pub fn max_mb(&self) -> u64 {
        self.max_bytes.load(Ordering::Relaxed) / (1024 * 1024)
    }

    pub fn current_bytes(&self) -> u64 {
        self.total_bytes_metric.load(Ordering::Relaxed)
    }

    fn drain_entries_for_clear(&self) -> Vec<(PathBuf, u64)> {
        let mut idx = self.index.lock().unwrap_or_else(|e| e.into_inner());
        let drained = idx
            .entries
            .drain()
            .map(|(_, entry)| (entry.path, entry.size))
            .collect();
        idx.total_bytes = 0;
        self.total_bytes_metric.store(0, Ordering::Relaxed);
        drained
    }

    pub fn clear(&self) -> u64 {
        let drained = self.drain_entries_for_clear();
        let mut freed = 0u64;
        for (path, size) in drained {
            if std::fs::remove_file(&path).is_ok() {
                freed = freed.saturating_add(size);
            }
        }
        for dir in [&self.chunks_dir, &self.thumbs_dir] {
            if let Ok(rd) = std::fs::read_dir(dir) {
                for entry in rd.flatten() {
                    if let Ok(meta) = entry.metadata() {
                        if meta.is_file() && std::fs::remove_file(entry.path()).is_ok() {
                            freed = freed.saturating_add(meta.len());
                        }
                    }
                }
            }
        }
        freed
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::AtomicU64;

    static TEST_DIR_SEQ: AtomicU64 = AtomicU64::new(1);

    fn temp_test_dir(prefix: &str) -> PathBuf {
        let id = TEST_DIR_SEQ.fetch_add(1, Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!(
            "tg_core_test_{prefix}_{}_{}",
            std::process::id(),
            id
        ));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn test_ram_ring_cache_lru_eviction_and_clear() {
        let cache = RamRingCache::new(10);
        let k1 = PageKey {
            dc_id: 2,
            doc_id: 1,
            offset: 0,
        };
        let k2 = PageKey {
            dc_id: 2,
            doc_id: 1,
            offset: 4,
        };
        let k3 = PageKey {
            dc_id: 2,
            doc_id: 1,
            offset: 8,
        };

        cache.insert(k1, Bytes::from_static(b"aaaa"));
        cache.insert(k2, Bytes::from_static(b"bbbb"));
        assert_eq!(cache.current_bytes(), 8);

        assert_eq!(cache.get(&k1).as_deref(), Some(&b"aaaa"[..]));

        cache.insert(k3, Bytes::from_static(b"cccc"));
        assert_eq!(cache.current_bytes(), 8);
        assert!(cache.get(&k1).is_some());
        assert!(cache.get(&k2).is_none());
        assert!(cache.get(&k3).is_some());

        let freed = cache.clear();
        assert_eq!(freed, 8);
        assert_eq!(cache.current_bytes(), 0);
    }

    #[test]
    fn test_disk_lru_cache_atomic_eviction_and_resize() {
        let dir = temp_test_dir("disk_lru");
        std::fs::create_dir_all(dir.join("chunks")).unwrap();
        std::fs::write(dir.join("chunks").join("c_2_1_0.blk.tmp.999"), b"stale").unwrap();

        let disk = DiskLruCache::new(&dir, 1).expect("init disk cache");
        assert!(!dir.join("chunks").join("c_2_1_0.blk.tmp.999").exists());

        let payload_a = vec![1u8; 400 * 1024];
        let payload_b = vec![2u8; 400 * 1024];
        let payload_c = vec![3u8; 400 * 1024];

        disk.put_chunk(2, 10, 0, &payload_a);
        disk.put_chunk(2, 10, 524288, &payload_b);
        assert_eq!(disk.current_bytes(), 800 * 1024);

        assert_eq!(disk.get_chunk(2, 10, 0).unwrap().len(), 400 * 1024);

        disk.put_chunk(2, 10, 1048576, &payload_c);
        assert_eq!(disk.current_bytes(), 800 * 1024);
        assert!(disk.get_chunk(2, 10, 0).is_some());
        assert!(disk.get_chunk(2, 10, 524288).is_none());
        assert!(disk.get_chunk(2, 10, 1048576).is_some());

        disk.put_thumb(123, 45, b"jpeg_bytes");
        assert_eq!(disk.get_thumb(123, 45).as_deref(), Some(&b"jpeg_bytes"[..]));

        disk.set_max_mb(0);
        assert_eq!(disk.current_bytes(), 0);
        assert!(disk.get_chunk(2, 10, 0).is_none());

        disk.set_max_mb(1);
        disk.put_thumb(123, 46, b"hello");
        let freed = disk.clear();
        assert_eq!(freed, 5);
        assert_eq!(disk.current_bytes(), 0);

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[tokio::test]
    async fn test_disk_lru_cache_async_offload() {
        let dir = temp_test_dir("disk_lru_async");
        let disk = std::sync::Arc::new(DiskLruCache::new(&dir, 1).expect("init disk cache"));
        disk.put_chunk_async(2, 99, 0, Bytes::from_static(b"chunk_payload"))
            .await;
        assert_eq!(
            disk.get_chunk_async(2, 99, 0).await.as_deref(),
            Some(&b"chunk_payload"[..])
        );
        disk.put_thumb_async(7, 8, Bytes::from_static(b"thumb_payload"))
            .await;
        assert_eq!(
            disk.get_thumb_async(7, 8).await.as_deref(),
            Some(&b"thumb_payload"[..])
        );
        let freed = disk.clear_async().await;
        assert!(freed >= b"chunk_payload".len() as u64 + b"thumb_payload".len() as u64);
        assert_eq!(disk.current_bytes(), 0);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[tokio::test]
    async fn test_disk_lru_cache_async_set_max_mb_eviction_and_misses() {
        let dir = temp_test_dir("disk_lru_async_resize");
        let disk = std::sync::Arc::new(DiskLruCache::new(&dir, 2).expect("init disk cache"));

        assert!(disk.get_chunk_async(2, 55, 0).await.is_none());
        assert!(disk.get_thumb_async(55, 1).await.is_none());

        let chunk_a = Bytes::from(vec![0x11u8; 512 * 1024]);
        let chunk_b = Bytes::from(vec![0x22u8; 512 * 1024]);
        let chunk_c = Bytes::from(vec![0x33u8; 512 * 1024]);

        disk.put_chunk_async(2, 100, 0, chunk_a).await;
        disk.put_chunk_async(2, 100, 524_288, chunk_b).await;
        disk.put_chunk_async(2, 100, 1_048_576, chunk_c).await;
        disk.put_thumb_async(100, 1, Bytes::from_static(b"thumb"))
            .await;

        assert_eq!(disk.current_bytes(), 3 * 512 * 1024 + 5);

        assert_eq!(
            disk.get_chunk_async(2, 100, 0).await.map(|b| b.len()),
            Some(512 * 1024)
        );

        disk.set_max_mb_async(1).await;
        assert_eq!(disk.max_mb(), 1);
        assert!(disk.current_bytes() <= 1024 * 1024);
        assert!(disk.get_chunk_async(2, 100, 524_288).await.is_none());
        assert!(disk.get_chunk_async(2, 100, 0).await.is_some());

        disk.set_max_mb_async(0).await;
        assert_eq!(disk.current_bytes(), 0);
        assert!(disk.get_chunk_async(2, 100, 0).await.is_none());
        assert!(disk.get_thumb_async(100, 1).await.is_none());

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_disk_cache_clear_drains_index_before_unlink() {
        let dir = temp_test_dir("disk_lru_drain_clear");
        let disk = DiskLruCache::new(&dir, 2).expect("init disk cache");
        disk.put_chunk(1, 7, 0, b"alpha");
        disk.put_chunk(1, 7, 524_288, b"beta");
        disk.put_thumb(7, 1, b"img");
        assert_eq!(disk.current_bytes(), 5 + 4 + 3);

        let drained = disk.drain_entries_for_clear();
        assert_eq!(drained.len(), 3);
        assert_eq!(disk.current_bytes(), 0);
        assert!(disk.index.lock().unwrap().entries.is_empty());
        assert!(drained.iter().all(|(path, _)| path.exists()));

        let freed = disk.clear();
        assert_eq!(freed, 5 + 4 + 3);
        assert!(drained.iter().all(|(path, _)| !path.exists()));

        let _ = std::fs::remove_dir_all(&dir);
    }
}
