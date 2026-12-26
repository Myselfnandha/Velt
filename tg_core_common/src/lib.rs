use std::sync::Mutex;
use std::time::{Duration, Instant};

pub struct TokenBucket {
    capacity_mb: f64,
    min_rate_mbs: f64,
    max_rate_mbs: f64,
    state: Mutex<(f64, Instant, f64)>,
}

impl TokenBucket {
    pub fn new(
        initial_rate_mbs: f64,
        min_rate_mbs: f64,
        max_rate_mbs: f64,
        capacity_mb: f64,
    ) -> Self {
        Self {
            capacity_mb,
            min_rate_mbs,
            max_rate_mbs,
            state: Mutex::new((capacity_mb, Instant::now(), initial_rate_mbs)),
        }
    }

    pub async fn acquire(&self, size_bytes: usize, is_unlimited: bool) {
        // clamp oversized requests to bucket capacity so acquire can never spin forever
        if is_unlimited || size_bytes == 0 {
            return;
        }

        let needed_mb = ((size_bytes as f64) / (1024.0 * 1024.0)).min(self.capacity_mb);
        loop {
            let wait_duration = {
                let mut state = self.state.lock().unwrap_or_else(|e| e.into_inner());
                let now = Instant::now();
                let elapsed = now.duration_since(state.1).as_secs_f64();
                state.1 = now;
                state.0 = (state.0 + elapsed * state.2).min(self.capacity_mb);

                if state.0 >= needed_mb {
                    state.0 -= needed_mb;
                    return;
                }

                let deficit = needed_mb - state.0;
                let wait_secs = deficit / state.2.max(0.1);
                Duration::from_secs_f64(wait_secs.clamp(0.001, 0.2))
            };

            tokio::time::sleep(wait_duration).await;
        }
    }

    pub fn apply_aimd_increase(&self) {
        let mut state = self.state.lock().unwrap_or_else(|e| e.into_inner());
        state.2 = (state.2 + 0.5).min(self.max_rate_mbs);
    }

    pub fn apply_aimd_decrease(&self) {
        let mut state = self.state.lock().unwrap_or_else(|e| e.into_inner());
        state.2 = (state.2 * 0.7).max(self.min_rate_mbs);
    }

    pub fn get_current_rate_mbs(&self) -> f64 {
        let state = self.state.lock().unwrap_or_else(|e| e.into_inner());
        state.2
    }
}

fn parse_leading_digits(s: &str) -> Option<u64> {
    let digits: String = s.chars().take_while(|c| c.is_ascii_digit()).collect();
    if digits.is_empty() {
        None
    } else {
        digits.parse::<u64>().ok()
    }
}

pub fn extract_flood_wait_secs(err_str: &str) -> Option<u64> {
    // anchor on known telegram prefixes so unrelated error numbers don't trigger cooldowns
    if !err_str.contains("FLOOD_WAIT") && !err_str.contains("FLOOD_PREMIUM_WAIT") {
        return None;
    }

    for prefix in ["FLOOD_PREMIUM_WAIT_", "FLOOD_WAIT_"] {
        if let Some(idx) = err_str.find(prefix) {
            if let Some(secs) = parse_leading_digits(&err_str[idx + prefix.len()..]) {
                return Some(secs);
            }
        }
    }

    if let Some(idx) = err_str.find("value: Some(") {
        if let Some(secs) = parse_leading_digits(&err_str[idx + "value: Some(".len()..]) {
            return Some(secs);
        }
    }

    None
}

/// Maximum cooldown sleep duration (in seconds) allowed on the interactive Express lane
/// so background Bulk `FLOOD_WAIT` penalties never stall urgent seeks indefinitely.
pub const EXPRESS_MAX_COOLDOWN_SLEEP: Duration = Duration::from_secs(2);

/// Returns true when an error message indicates the underlying MTProto `SenderPoolRunner`
/// exited or was replaced during a concurrent session re-registration.
pub fn is_runner_dropped_error(msg: &str) -> bool {
    let lower = msg.to_ascii_lowercase();
    lower.contains("senderpoolrunner was dropped")
        || lower.contains("senderpoolrunner exited")
        || lower.contains("dropped during retry")
        || lower.contains("pool runner dropped")
        || lower.contains("dropped by runner")
        || lower.contains("sender pool channel closed")
}

/// Bounded insertion-order map that evicts the oldest entry when `max_entries` is exceeded.
/// Shared by both desktop `rust_core` and Android `tg_core_rust` to prevent unbounded state growth.
pub struct BoundedLruMap<K, V> {
    map: std::collections::HashMap<K, V>,
    order: std::collections::VecDeque<K>,
    max_entries: usize,
}

impl<K: Eq + std::hash::Hash + Clone, V> BoundedLruMap<K, V> {
    pub fn new(max_entries: usize) -> Self {
        Self {
            map: std::collections::HashMap::new(),
            order: std::collections::VecDeque::new(),
            max_entries: max_entries.max(1),
        }
    }

    pub fn insert(&mut self, key: K, value: V) {
        if self.map.contains_key(&key) {
            self.order.retain(|k| k != &key);
        } else if self.map.len() >= self.max_entries {
            if let Some(oldest) = self.order.pop_front() {
                self.map.remove(&oldest);
            }
        }
        self.order.push_back(key.clone());
        self.map.insert(key, value);
    }

    pub fn get(&self, key: &K) -> Option<&V> {
        self.map.get(key)
    }

    pub fn get_cloned(&mut self, key: &K) -> Option<V>
    where
        V: Clone,
    {
        if !self.map.contains_key(key) {
            return None;
        }
        self.order.retain(|k| k != key);
        self.order.push_back(key.clone());
        self.map.get(key).cloned()
    }

    pub fn evict_one_matching<F>(&mut self, mut can_evict: F)
    where
        F: FnMut(&V) -> bool,
    {
        let idx = self
            .order
            .iter()
            .position(|k| self.map.get(k).is_some_and(&mut can_evict))
            .unwrap_or(0);
        if let Some(key) = self.order.remove(idx) {
            self.map.remove(&key);
        }
    }

    pub fn len(&self) -> usize {
        self.map.len()
    }

    pub fn is_full(&self) -> bool {
        self.map.len() >= self.max_entries
    }

    pub fn is_empty(&self) -> bool {
        self.map.is_empty()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_extract_flood_wait_secs_anchored() {
        assert_eq!(
            extract_flood_wait_secs("RpcError { name: \"FLOOD_WAIT\", value: Some(42) }"),
            Some(42)
        );
        assert_eq!(
            extract_flood_wait_secs("RpcError { name: \"FLOOD_PREMIUM_WAIT\", value: Some(15) }"),
            Some(15)
        );
        assert_eq!(extract_flood_wait_secs("FLOOD_WAIT_7"), Some(7));
        assert_eq!(extract_flood_wait_secs("FLOOD_PREMIUM_WAIT_19"), Some(19));
        assert_eq!(
            extract_flood_wait_secs("FLOOD error code 420 on port 443"),
            None
        );
        assert_eq!(extract_flood_wait_secs("FLOOD_WAIT_FOO 99"), None);
        assert_eq!(
            extract_flood_wait_secs("CHANNEL_PRIVATE value: Some(123)"),
            None
        );
        assert_eq!(extract_flood_wait_secs("CHANNEL_PRIVATE"), None);
    }

    #[test]
    fn test_is_runner_dropped_error_and_express_cap() {
        assert_eq!(EXPRESS_MAX_COOLDOWN_SLEEP, Duration::from_secs(2));
        assert!(is_runner_dropped_error("Request dropped by runner"));
        assert!(is_runner_dropped_error("Sender pool channel closed"));
        assert!(!is_runner_dropped_error("FILE_REFERENCE_EXPIRED"));
    }

    #[test]
    fn test_bounded_lru_map_evicts_oldest() {
        let mut m = BoundedLruMap::new(2);
        m.insert("a", 1);
        m.insert("b", 2);
        m.insert("c", 3);
        assert_eq!(m.len(), 2);
        assert_eq!(m.get(&"a"), None);
        assert_eq!(m.get(&"b"), Some(&2));
        assert_eq!(m.get(&"c"), Some(&3));
    }
}
