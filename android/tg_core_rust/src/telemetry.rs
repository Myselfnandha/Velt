use serde::Serialize;
use std::collections::{BTreeMap, VecDeque};
use std::sync::atomic::{AtomicI64, AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

const MAX_RECENT_ERRORS: usize = 20;
const MAX_ERROR_MSG_LEN: usize = 160;

#[derive(Clone, Debug, Default, Serialize)]
pub struct DcTelemetry {
    pub dc_id: i32,
    pub chunks_served: u64,
    pub bytes_delivered: u64,
    pub total_latency_ms: u64,
    pub avg_latency_ms: f64,
    pub last_latency_ms: u64,
    pub timeouts: u64,
    pub retries: u64,
    pub errors: u64,
    pub runner_drops: u64,
    pub runner_recoveries: u64,
    pub dc_disconnects: u64,
    pub flood_waits: u64,
    pub last_flood_wait_secs: u64,
}

impl DcTelemetry {
    fn recompute_avg(&mut self) {
        self.avg_latency_ms = if self.chunks_served > 0 {
            ((self.total_latency_ms as f64) / (self.chunks_served as f64) * 10.0).round() / 10.0
        } else {
            0.0
        };
    }
}

#[derive(Clone, Debug, Serialize)]
pub struct TelemetryEvent {
    pub ts_ms: u64,
    pub dc_id: i32,
    pub kind: String,
    pub message: String,
}

#[derive(Clone, Debug, Serialize)]
pub struct TelemetryMetrics {
    pub uptime_secs: u64,
    pub chunks_served: u64,
    pub bytes_delivered: u64,
    pub bytes_delivered_mb: f64,
    pub avg_latency_ms: f64,
    pub last_latency_ms: u64,
    pub timeouts: u64,
    pub retries: u64,
    pub errors: u64,
    pub runner_drops: u64,
    pub runner_recoveries: u64,
    pub dc_disconnects: u64,
    pub flood_waits: u64,
    pub last_flood_wait_secs: u64,
    pub ram_cache_hits: u64,
    pub disk_cache_hits: u64,
    pub singleflight_hits: u64,
    pub cache_misses: u64,
    pub cache_hit_ratio: f64,
    pub active_streams: usize,
    pub per_dc: Vec<DcTelemetry>,
    pub recent_errors: Vec<TelemetryEvent>,
}

pub struct ActiveStreamGuard {
    active_streams: Arc<AtomicUsize>,
}

impl Drop for ActiveStreamGuard {
    fn drop(&mut self) {
        let prev = self.active_streams.load(Ordering::Relaxed);
        if prev > 0 {
            let _ = self.active_streams.fetch_sub(1, Ordering::Relaxed);
        }
    }
}

#[derive(Default)]
struct MutableTelemetry {
    per_dc: BTreeMap<i32, DcTelemetry>,
    recent_errors: VecDeque<TelemetryEvent>,
}

pub struct TelemetryStore {
    started_at: Instant,
    chunks_served: AtomicU64,
    bytes_delivered: AtomicU64,
    total_latency_ms: AtomicU64,
    last_latency_ms: AtomicU64,
    timeouts: AtomicU64,
    retries: AtomicU64,
    errors: AtomicU64,
    runner_drops: AtomicU64,
    runner_recoveries: AtomicU64,
    dc_disconnects: AtomicU64,
    flood_waits: AtomicU64,
    last_flood_wait_secs: AtomicI64,
    ram_cache_hits: AtomicU64,
    disk_cache_hits: AtomicU64,
    singleflight_hits: AtomicU64,
    cache_misses: AtomicU64,
    active_streams: Arc<AtomicUsize>,
    inner: Mutex<MutableTelemetry>,
}

impl Default for TelemetryStore {
    fn default() -> Self {
        Self::new()
    }
}

fn now_unix_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

/// Keeps recent error strings short and free of control chars/newlines.
fn sanitize_error_message(raw: &str) -> String {
    let cleaned: String = raw
        .chars()
        .map(|c| if c.is_control() { ' ' } else { c })
        .collect();
    let trimmed = cleaned.trim();
    if trimmed.len() <= MAX_ERROR_MSG_LEN {
        trimmed.to_string()
    } else {
        let mut end = MAX_ERROR_MSG_LEN;
        while !trimmed.is_char_boundary(end) && end > 0 {
            end -= 1;
        }
        format!("{}...", &trimmed[..end])
    }
}

impl TelemetryStore {
    pub fn new() -> Self {
        Self {
            started_at: Instant::now(),
            chunks_served: AtomicU64::new(0),
            bytes_delivered: AtomicU64::new(0),
            total_latency_ms: AtomicU64::new(0),
            last_latency_ms: AtomicU64::new(0),
            timeouts: AtomicU64::new(0),
            retries: AtomicU64::new(0),
            errors: AtomicU64::new(0),
            runner_drops: AtomicU64::new(0),
            runner_recoveries: AtomicU64::new(0),
            dc_disconnects: AtomicU64::new(0),
            flood_waits: AtomicU64::new(0),
            last_flood_wait_secs: AtomicI64::new(0),
            ram_cache_hits: AtomicU64::new(0),
            disk_cache_hits: AtomicU64::new(0),
            singleflight_hits: AtomicU64::new(0),
            cache_misses: AtomicU64::new(0),
            active_streams: Arc::new(AtomicUsize::new(0)),
            inner: Mutex::new(MutableTelemetry::default()),
        }
    }

    pub fn track_active_stream(&self) -> ActiveStreamGuard {
        self.active_streams.fetch_add(1, Ordering::Relaxed);
        ActiveStreamGuard {
            active_streams: Arc::clone(&self.active_streams),
        }
    }

    pub fn record_ram_hit(&self) {
        self.ram_cache_hits.fetch_add(1, Ordering::Relaxed);
    }

    pub fn record_disk_hit(&self) {
        self.disk_cache_hits.fetch_add(1, Ordering::Relaxed);
    }

    pub fn record_singleflight_hit(&self) {
        self.singleflight_hits.fetch_add(1, Ordering::Relaxed);
    }

    pub fn record_cache_miss(&self) {
        self.cache_misses.fetch_add(1, Ordering::Relaxed);
    }

    pub fn record_chunk_success(&self, dc_id: i32, bytes: usize, latency_ms: u64) {
        let bytes_u64 = bytes as u64;
        self.chunks_served.fetch_add(1, Ordering::Relaxed);
        self.bytes_delivered.fetch_add(bytes_u64, Ordering::Relaxed);
        self.total_latency_ms
            .fetch_add(latency_ms, Ordering::Relaxed);
        self.last_latency_ms.store(latency_ms, Ordering::Relaxed);

        let mut inner = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let entry = inner.per_dc.entry(dc_id).or_insert_with(|| DcTelemetry {
            dc_id,
            ..DcTelemetry::default()
        });
        entry.chunks_served += 1;
        entry.bytes_delivered += bytes_u64;
        entry.total_latency_ms += latency_ms;
        entry.last_latency_ms = latency_ms;
        entry.recompute_avg();
    }

    pub fn record_retry(&self, dc_id: i32) {
        self.retries.fetch_add(1, Ordering::Relaxed);
        let mut inner = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let entry = inner.per_dc.entry(dc_id).or_insert_with(|| DcTelemetry {
            dc_id,
            ..DcTelemetry::default()
        });
        entry.retries += 1;
    }

    pub fn record_timeout(&self, dc_id: i32, message: &str) {
        self.timeouts.fetch_add(1, Ordering::Relaxed);
        let mut inner = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let entry = inner.per_dc.entry(dc_id).or_insert_with(|| DcTelemetry {
            dc_id,
            ..DcTelemetry::default()
        });
        entry.timeouts += 1;
        Self::push_event(&mut inner.recent_errors, dc_id, "timeout", message);
    }

    pub fn record_dc_disconnect(&self, dc_id: i32) {
        self.dc_disconnects.fetch_add(1, Ordering::Relaxed);
        let mut inner = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let entry = inner.per_dc.entry(dc_id).or_insert_with(|| DcTelemetry {
            dc_id,
            ..DcTelemetry::default()
        });
        entry.dc_disconnects += 1;
    }

    pub fn record_runner_drop(&self, dc_id: i32, message: &str) {
        self.runner_drops.fetch_add(1, Ordering::Relaxed);
        let mut inner = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let entry = inner.per_dc.entry(dc_id).or_insert_with(|| DcTelemetry {
            dc_id,
            ..DcTelemetry::default()
        });
        entry.runner_drops += 1;
        Self::push_event(&mut inner.recent_errors, dc_id, "runner_dropped", message);
    }

    pub fn record_runner_recovery(&self, dc_id: i32, message: &str) {
        self.runner_recoveries.fetch_add(1, Ordering::Relaxed);
        let mut inner = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let entry = inner.per_dc.entry(dc_id).or_insert_with(|| DcTelemetry {
            dc_id,
            ..DcTelemetry::default()
        });
        entry.runner_recoveries += 1;
        Self::push_event(&mut inner.recent_errors, dc_id, "runner_recovery", message);
    }

    pub fn record_flood_wait(&self, dc_id: i32, wait_secs: u64) {
        self.flood_waits.fetch_add(1, Ordering::Relaxed);
        self.last_flood_wait_secs
            .store(wait_secs.min(i64::MAX as u64) as i64, Ordering::Relaxed);
        let mut inner = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let entry = inner.per_dc.entry(dc_id).or_insert_with(|| DcTelemetry {
            dc_id,
            ..DcTelemetry::default()
        });
        entry.flood_waits += 1;
        entry.last_flood_wait_secs = wait_secs;
        Self::push_event(
            &mut inner.recent_errors,
            dc_id,
            "flood_wait",
            &format!("FLOOD_WAIT_{wait_secs}"),
        );
    }

    pub fn record_error(&self, dc_id: i32, kind: &str, message: &str) {
        self.errors.fetch_add(1, Ordering::Relaxed);
        let mut inner = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        let entry = inner.per_dc.entry(dc_id).or_insert_with(|| DcTelemetry {
            dc_id,
            ..DcTelemetry::default()
        });
        entry.errors += 1;
        Self::push_event(&mut inner.recent_errors, dc_id, kind, message);
    }

    fn push_event(buf: &mut VecDeque<TelemetryEvent>, dc_id: i32, kind: &str, message: &str) {
        while buf.len() >= MAX_RECENT_ERRORS {
            buf.pop_front();
        }
        buf.push_back(TelemetryEvent {
            ts_ms: now_unix_ms(),
            dc_id,
            kind: kind.to_string(),
            message: sanitize_error_message(message),
        });
    }

    pub fn snapshot(&self) -> TelemetryMetrics {
        let chunks = self.chunks_served.load(Ordering::Relaxed);
        let bytes = self.bytes_delivered.load(Ordering::Relaxed);
        let total_lat = self.total_latency_ms.load(Ordering::Relaxed);
        let avg_latency_ms = if chunks > 0 {
            ((total_lat as f64) / (chunks as f64) * 10.0).round() / 10.0
        } else {
            0.0
        };
        let bytes_delivered_mb = ((bytes as f64) / (1024.0 * 1024.0) * 100.0).round() / 100.0;

        let ram_cache_hits = self.ram_cache_hits.load(Ordering::Relaxed);
        let disk_cache_hits = self.disk_cache_hits.load(Ordering::Relaxed);
        let singleflight_hits = self.singleflight_hits.load(Ordering::Relaxed);
        let cache_misses = self.cache_misses.load(Ordering::Relaxed);
        let total_lookups = ram_cache_hits
            .saturating_add(disk_cache_hits)
            .saturating_add(cache_misses);
        let cache_hit_ratio = if total_lookups > 0 {
            (((ram_cache_hits.saturating_add(disk_cache_hits)) as f64) / (total_lookups as f64)
                * 1000.0)
                .round()
                / 1000.0
        } else {
            0.0
        };

        let inner = self.inner.lock().unwrap_or_else(|e| e.into_inner());
        TelemetryMetrics {
            uptime_secs: self.started_at.elapsed().as_secs(),
            chunks_served: chunks,
            bytes_delivered: bytes,
            bytes_delivered_mb,
            avg_latency_ms,
            last_latency_ms: self.last_latency_ms.load(Ordering::Relaxed),
            timeouts: self.timeouts.load(Ordering::Relaxed),
            retries: self.retries.load(Ordering::Relaxed),
            errors: self.errors.load(Ordering::Relaxed),
            runner_drops: self.runner_drops.load(Ordering::Relaxed),
            runner_recoveries: self.runner_recoveries.load(Ordering::Relaxed),
            dc_disconnects: self.dc_disconnects.load(Ordering::Relaxed),
            flood_waits: self.flood_waits.load(Ordering::Relaxed),
            last_flood_wait_secs: self.last_flood_wait_secs.load(Ordering::Relaxed).max(0) as u64,
            ram_cache_hits,
            disk_cache_hits,
            singleflight_hits,
            cache_misses,
            cache_hit_ratio,
            active_streams: self.active_streams.load(Ordering::Relaxed),
            per_dc: inner.per_dc.values().cloned().collect(),
            recent_errors: inner.recent_errors.iter().cloned().collect(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_telemetry_counters_per_dc_and_ring_buffer() {
        let store = TelemetryStore::new();
        {
            let _g = store.track_active_stream();
            assert_eq!(store.snapshot().active_streams, 1);
            store.record_ram_hit();
            store.record_disk_hit();
            store.record_singleflight_hit();
            store.record_cache_miss();
            store.record_chunk_success(1, 524_288, 2_000);
            store.record_chunk_success(4, 524_288, 400);
            store.record_timeout(1, "GetFile timeout on slot 0");
            store.record_dc_disconnect(1);
            store.record_flood_wait(1, 12);
            store.record_runner_drop(1, "SenderPoolRunner was dropped during retry at send");
            store.record_runner_recovery(1, "slot=0 express=true lanes=1");
            store.record_retry(1);
        }
        for i in 0..25 {
            store.record_error(1, "rpc", &format!("err-{i}\nline2"));
        }

        let snap = store.snapshot();
        assert_eq!(snap.active_streams, 0);
        assert_eq!(snap.chunks_served, 2);
        assert_eq!(snap.bytes_delivered, 1_048_576);
        assert_eq!(snap.avg_latency_ms, 1200.0);
        assert_eq!(snap.last_latency_ms, 400);
        assert_eq!(snap.ram_cache_hits, 1);
        assert_eq!(snap.disk_cache_hits, 1);
        assert_eq!(snap.singleflight_hits, 1);
        assert_eq!(snap.cache_misses, 1);
        assert!((snap.cache_hit_ratio - 0.667).abs() < 1e-6);
        assert_eq!(snap.timeouts, 1);
        assert_eq!(snap.dc_disconnects, 1);
        assert_eq!(snap.flood_waits, 1);
        assert_eq!(snap.last_flood_wait_secs, 12);
        assert_eq!(snap.runner_drops, 1);
        assert_eq!(snap.runner_recoveries, 1);
        assert_eq!(snap.retries, 1);
        assert_eq!(snap.errors, 25);
        assert_eq!(snap.per_dc.len(), 2);
        assert_eq!(snap.per_dc[0].dc_id, 1);
        assert_eq!(snap.per_dc[0].runner_drops, 1);
        assert_eq!(snap.per_dc[0].runner_recoveries, 1);
        assert_eq!(snap.per_dc[0].avg_latency_ms, 2000.0);
        assert_eq!(snap.per_dc[1].dc_id, 4);
        assert_eq!(snap.per_dc[1].runner_drops, 0);
        assert_eq!(snap.per_dc[1].runner_recoveries, 0);
        assert_eq!(snap.per_dc[1].avg_latency_ms, 400.0);
        assert_eq!(snap.recent_errors.len(), MAX_RECENT_ERRORS);
        assert!(!snap.recent_errors.last().unwrap().message.contains('\n'));
    }
}
