use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};
pub use tg_core_common::TokenBucket;
use tokio::sync::RwLock;

#[allow(dead_code)]
pub const OFFICIAL_DEVICE_MODEL: &str = "Desktop PC";
#[allow(dead_code)]
pub const OFFICIAL_SYSTEM_VERSION: &str = "Linux 6.x";
#[allow(dead_code)]
pub const OFFICIAL_APP_VERSION: &str = "5.0.1";
#[allow(dead_code)]
pub const OFFICIAL_LANG_CODE: &str = "en";

type ScopedBucketMap = HashMap<(String, usize), Arc<TokenBucket>>;
type ScopedSuccessMap = HashMap<(String, usize), u64>;

pub struct AntiBanPacer {
    initial_rate_mbs: f64,
    max_rate_mbs: f64,
    capacity_mb: f64,
    token_bucket: TokenBucket,
    scoped_buckets: Arc<RwLock<ScopedBucketMap>>,
    scoped_success_bytes: Arc<RwLock<ScopedSuccessMap>>,
    account_cooldowns: Arc<RwLock<HashMap<(String, usize), Instant>>>,
    success_bytes: AtomicU64,
}

impl AntiBanPacer {
    pub fn new(initial_rate_mbs: f64, max_rate_mbs: f64) -> Self {
        Self::with_capacity(initial_rate_mbs, max_rate_mbs, 32.0)
    }

    pub fn with_capacity(initial_rate_mbs: f64, max_rate_mbs: f64, capacity_mb: f64) -> Self {
        Self {
            initial_rate_mbs,
            max_rate_mbs,
            capacity_mb,
            token_bucket: TokenBucket::new(initial_rate_mbs, 4.0, max_rate_mbs, capacity_mb),
            scoped_buckets: Arc::new(RwLock::new(HashMap::new())),
            scoped_success_bytes: Arc::new(RwLock::new(HashMap::new())),
            account_cooldowns: Arc::new(RwLock::new(HashMap::new())),
            success_bytes: AtomicU64::new(0),
        }
    }

    async fn get_bucket(&self, tenant_id: &str, account_idx: usize) -> Arc<TokenBucket> {
        // evict idle non-default buckets under pressure so tenant churn can't grow memory forever
        let key = (tenant_id.to_string(), account_idx);
        {
            let map = self.scoped_buckets.read().await;
            if let Some(bucket) = map.get(&key) {
                return Arc::clone(bucket);
            }
        }
        let mut map = self.scoped_buckets.write().await;
        if map.len() > 256 && !map.contains_key(&key) {
            map.retain(|k, v| k.0 == "default" || Arc::strong_count(v) > 1);
            if map.len() > 512 {
                if let Some(evict_k) = map.keys().find(|k| k.0 != "default").cloned() {
                    map.remove(&evict_k);
                }
            }
        }
        Arc::clone(map.entry(key).or_insert_with(|| {
            Arc::new(TokenBucket::new(
                self.initial_rate_mbs,
                4.0,
                self.max_rate_mbs,
                self.capacity_mb,
            ))
        }))
    }

    pub async fn wait_for_slot_scoped(
        &self,
        tenant_id: &str,
        account_idx: usize,
        chunk_size: usize,
        is_unlimited: bool,
    ) {
        let key = (tenant_id.to_string(), account_idx);
        let cooldown = {
            let map = self.account_cooldowns.read().await;
            map.get(&key).copied()
        };

        if let Some(until) = cooldown {
            let now = Instant::now();
            if now < until {
                let rem = until - now;
                tokio::time::sleep(rem).await;
            }
        }

        let bucket = self.get_bucket(tenant_id, account_idx).await;
        bucket.acquire(chunk_size, is_unlimited).await;
    }

    #[allow(dead_code)]
    pub async fn wait_for_slot(&self, account_idx: usize, chunk_size: usize, is_unlimited: bool) {
        self.wait_for_slot_scoped("default", account_idx, chunk_size, is_unlimited)
            .await;
    }

    pub async fn report_success_scoped(&self, tenant_id: &str, account_idx: usize, bytes: usize) {
        let key = (tenant_id.to_string(), account_idx);
        let bucket = self.get_bucket(tenant_id, account_idx).await;
        let should_increase = {
            let mut map = self.scoped_success_bytes.write().await;
            if map.len() > 256 && !map.contains_key(&key) {
                if let Some(evict_k) = map.keys().find(|k| k.0 != "default").cloned() {
                    map.remove(&evict_k);
                }
            }
            let entry = map.entry(key).or_insert(0);
            *entry = entry.saturating_add(bytes as u64);
            if *entry >= 4 * 1024 * 1024 {
                *entry = 0;
                true
            } else {
                false
            }
        };
        if should_increase {
            bucket.apply_aimd_increase();
        }
        if tenant_id == "default" && account_idx == 0 {
            self.report_success(bytes);
        }
    }

    pub fn report_success(&self, bytes: usize) {
        let prev = self
            .success_bytes
            .fetch_add(bytes as u64, Ordering::Relaxed);
        if prev.saturating_add(bytes as u64) >= 4 * 1024 * 1024 {
            self.success_bytes.store(0, Ordering::Relaxed);
            self.token_bucket.apply_aimd_increase();
        }
    }

    pub async fn set_account_cap_scoped(
        &self,
        tenant_id: &str,
        account_idx: usize,
        max_rate_mbs: f64,
    ) {
        let clamped_max = max_rate_mbs.clamp(4.0, self.max_rate_mbs);
        let clamped_init = self.initial_rate_mbs.min(clamped_max);
        let key = (tenant_id.to_string(), account_idx);
        let mut map = self.scoped_buckets.write().await;
        map.insert(
            key,
            Arc::new(TokenBucket::new(
                clamped_init,
                4.0,
                clamped_max,
                self.capacity_mb,
            )),
        );
    }

    pub async fn report_flood_wait_scoped(
        &self,
        tenant_id: &str,
        account_idx: usize,
        seconds: u64,
    ) {
        let clamped_secs = seconds.min(86_400).saturating_add(1);
        let now = Instant::now();
        let until = now
            .checked_add(Duration::from_secs(clamped_secs))
            .unwrap_or(now);
        let key = (tenant_id.to_string(), account_idx);
        {
            let mut map = self.account_cooldowns.write().await;
            if map.len() > 256 {
                map.retain(|_, v| *v > now);
            }
            map.entry(key.clone())
                // never let a shorter flood wait shrink an active longer cooldown
                .and_modify(|existing| {
                    if until > *existing {
                        *existing = until;
                    }
                })
                .or_insert(until);
        }
        {
            let mut success_map = self.scoped_success_bytes.write().await;
            success_map.insert(key, 0);
        }
        let bucket = self.get_bucket(tenant_id, account_idx).await;
        bucket.apply_aimd_decrease();
        if tenant_id == "default" && account_idx == 0 {
            self.success_bytes.store(0, Ordering::Relaxed);
            self.token_bucket.apply_aimd_decrease();
        }
    }

    #[allow(dead_code)]
    pub async fn report_flood_wait(&self, account_idx: usize, seconds: u64) {
        self.report_flood_wait_scoped("default", account_idx, seconds)
            .await;
    }

    pub async fn is_account_cooling_scoped(&self, tenant_id: &str, account_idx: usize) -> bool {
        let map = self.account_cooldowns.read().await;
        let key = (tenant_id.to_string(), account_idx);
        if let Some(&until) = map.get(&key) {
            Instant::now() < until
        } else {
            false
        }
    }

    #[allow(dead_code)]
    pub async fn is_account_cooling(&self, account_idx: usize) -> bool {
        self.is_account_cooling_scoped("default", account_idx).await
    }

    pub fn get_throughput_rate(&self) -> f64 {
        self.token_bucket.get_current_rate_mbs()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn test_token_bucket_initialization_and_rate() {
        let tb = TokenBucket::new(12.0, 4.0, 32.0, 4.0);
        assert!((tb.get_current_rate_mbs() - 12.0).abs() < 0.1);
        tb.apply_aimd_increase();
        assert!((tb.get_current_rate_mbs() - 12.5).abs() < 0.1);
        tb.apply_aimd_decrease();
        assert!(tb.get_current_rate_mbs() < 12.5);
    }

    #[tokio::test]
    async fn test_antiban_pacer_flood_cooldown() {
        let pacer = AntiBanPacer::new(10.0, 20.0);
        assert!(!pacer.is_account_cooling(0).await);
        pacer.report_flood_wait(0, 1).await;
        assert!(pacer.is_account_cooling(0).await);
        tokio::time::sleep(Duration::from_millis(2100)).await;
        assert!(!pacer.is_account_cooling(0).await);
    }

    #[tokio::test]
    async fn test_antiban_pacer_flood_cooldown_preserves_longest_wait() {
        let pacer = AntiBanPacer::new(10.0, 20.0);
        pacer.report_flood_wait_scoped("tenant_a", 1, 10).await;
        pacer.report_flood_wait_scoped("tenant_a", 1, 1).await;
        tokio::time::sleep(Duration::from_millis(1200)).await;
        assert!(pacer.is_account_cooling_scoped("tenant_a", 1).await);
        assert!(!pacer.is_account_cooling_scoped("tenant_b", 1).await);
    }

    #[tokio::test]
    async fn test_antiban_pacer_aimd_increase() {
        let pacer = AntiBanPacer::new(10.0, 20.0);
        let initial = pacer.get_throughput_rate();
        pacer.report_success(5 * 1024 * 1024);
        assert!(pacer.get_throughput_rate() > initial);
    }

    #[tokio::test]
    async fn test_flood_wait_u64_max_no_overflow_or_panic() {
        let pacer = AntiBanPacer::new(10.0, 20.0);
        pacer
            .report_flood_wait_scoped("tenant_max", 0, u64::MAX)
            .await;
        assert!(pacer.is_account_cooling_scoped("tenant_max", 0).await);
    }

    #[tokio::test]
    async fn test_token_bucket_oversized_acquire_terminates() {
        let tb = TokenBucket::new(16.0, 4.0, 32.0, 1.0);
        tokio::time::timeout(
            Duration::from_millis(500),
            tb.acquire(64 * 1024 * 1024, false),
        )
        .await
        .expect("Oversized acquire must clamp to capacity and never spin indefinitely");
    }

    #[tokio::test]
    async fn test_per_tenant_aimd_isolation() {
        let pacer = AntiBanPacer::new(10.0, 20.0);
        pacer
            .report_success_scoped("tenant_a", 0, 5 * 1024 * 1024)
            .await;
        let rate_a_before = pacer.get_bucket("tenant_a", 0).await.get_current_rate_mbs();
        let rate_b_before = pacer.get_bucket("tenant_b", 0).await.get_current_rate_mbs();
        assert!(rate_a_before > rate_b_before);

        pacer.report_flood_wait_scoped("tenant_a", 0, 5).await;
        let rate_a_after = pacer.get_bucket("tenant_a", 0).await.get_current_rate_mbs();
        let rate_b_after = pacer.get_bucket("tenant_b", 0).await.get_current_rate_mbs();
        assert!(rate_a_after < rate_a_before);
        assert!((rate_b_after - rate_b_before).abs() < f64::EPSILON);
    }
}
