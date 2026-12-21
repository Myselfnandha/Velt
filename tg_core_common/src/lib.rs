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

pub fn extract_flood_wait_secs(err_str: &str) -> Option<u64> {
    let idx = err_str.find("FLOOD")?;
    let sub = &err_str[idx..];
    if let Some(v_pos) = sub.find("Some(") {
        let num_str: String = sub[v_pos + 5..]
            .chars()
            .take_while(|c| c.is_ascii_digit())
            .collect();
        if let Ok(secs) = num_str.parse::<u64>() {
            return Some(secs);
        }
    }
    let digits: String = sub
        .chars()
        .skip_while(|c| !c.is_ascii_digit())
        .take_while(|c| c.is_ascii_digit())
        .collect();
    digits.parse::<u64>().ok()
}
