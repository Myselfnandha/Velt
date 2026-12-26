use bytes::Bytes;
use grammers_client::Client;
use grammers_session::Session;
use grammers_tl_types as tl;
use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::Arc;
use tg_core_common::BoundedLruMap;
use tokio::sync::{watch, Mutex, RwLock, Semaphore};

use crate::cache::{DiskLruCache, PageKey, RamRingCache, CHUNK_PAGE_SIZE};
use crate::safety::{extract_flood_wait_secs, AntiBanPacer, EXPRESS_MAX_COOLDOWN_SLEEP};
use crate::session::{MultiAccountPool, MAX_SLOTS};
use crate::telemetry::TelemetryStore;

#[derive(Clone, Debug)]
pub struct MediaStreamMeta {
    pub chat_id: i64,
    pub message_id: i32,
    pub dc_id: i32,
    pub doc_id: i64,
    pub access_hash: i64,
    pub file_reference: Vec<u8>,
    pub size_bytes: u64,
    pub mime_type: String,
    pub filename: String,
    pub is_photo: bool,
    pub photo_thumb_size: String,
}

pub type DcAuthKey = (usize, i32);
type AccountSemaphoreMap = HashMap<usize, Arc<Semaphore>>;
type RefreshLockMap = BoundedLruMap<(i64, i32), Arc<Mutex<()>>>;
type PageFetchWatch = watch::Receiver<Option<Result<Bytes, String>>>;

struct InFlightEntry {
    gen: u64,
    rx: PageFetchWatch,
}

const MAX_MEDIA_META_ENTRIES: usize = 1024;
const MAX_REFRESH_LOCK_ENTRIES: usize = 256;

#[derive(Clone, Debug)]
enum DcAuthState {
    Authing {
        rx: watch::Receiver<Option<Result<(), String>>>,
    },
    Authed,
    Failed {
        reason: String,
        backoff_until: std::time::Instant,
        failures: u32,
    },
}

pub struct StreamEngine {
    pub ram_cache: Arc<RamRingCache>,
    pub disk_cache: Arc<DiskLruCache>,
    pub pacer: Arc<AntiBanPacer>,
    pub telemetry: Arc<TelemetryStore>,
    dc_auth_states: Arc<RwLock<HashMap<DcAuthKey, DcAuthState>>>,
    dc_disconnect_cooldowns: Mutex<HashMap<(usize, i32, bool), std::time::Instant>>,
    media_meta: Mutex<BoundedLruMap<(i64, i32), MediaStreamMeta>>,
    refresh_locks: Mutex<RefreshLockMap>,
    in_flight: Arc<Mutex<HashMap<PageKey, InFlightEntry>>>,
    in_flight_gen: AtomicU64,
    bulk_semaphore: Arc<Semaphore>,
    per_account_limit: usize,
    account_semaphores: RwLock<AccountSemaphoreMap>,
    express_semaphores: RwLock<AccountSemaphoreMap>,
    prefetch_semaphore: Arc<Semaphore>,
    prefetch_gen_tx: watch::Sender<u64>,
    prefetch_target: std::sync::Mutex<Option<(i64, i32, i64)>>,
    slot_rr: AtomicUsize,
}

const MAX_FETCH_ATTEMPTS: usize = 3;
const DC_DISCONNECT_COOLDOWN: std::time::Duration = std::time::Duration::from_secs(5);
const MTPROTO_RPC_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(15);

async fn wait_for_prefetch_gen_change(rx: &mut watch::Receiver<u64>, expected_gen: u64) {
    while *rx.borrow_and_update() == expected_gen {
        if rx.changed().await.is_err() {
            return;
        }
    }
}

fn is_runner_dropped_error(err_str: &str) -> bool {
    tg_core_common::is_runner_dropped_error(err_str)
}

fn should_disconnect_dc_now(
    cooldowns: &mut HashMap<(usize, i32, bool), std::time::Instant>,
    key: (usize, i32, bool),
    now: std::time::Instant,
) -> bool {
    if let Some(last) = cooldowns.get(&key) {
        if now.duration_since(*last) < DC_DISCONNECT_COOLDOWN {
            return false;
        }
    }
    cooldowns.insert(key, now);
    true
}

fn is_permanent_file_rpc_error(err_str: &str) -> bool {
    err_str.contains("CHANNEL_PRIVATE")
        || err_str.contains("CHAT_ID_INVALID")
        || err_str.contains("PEER_ID_INVALID")
        || err_str.contains("MSG_ID_INVALID")
        || err_str.contains("LOCATION_INVALID")
        || err_str.contains("FILE_ID_INVALID")
}

fn retry_backoff_duration(retry_round: usize) -> std::time::Duration {
    std::time::Duration::from_millis(250u64.saturating_mul(1u64 << retry_round.min(3)))
}

fn remove_in_flight_if_gen(map: &mut HashMap<PageKey, InFlightEntry>, key: &PageKey, gen: u64) {
    if map.get(key).is_some_and(|entry| entry.gen == gen) {
        map.remove(key);
    }
}

struct InFlightGuard {
    in_flight: Arc<Mutex<HashMap<PageKey, InFlightEntry>>>,
    key: PageKey,
    gen: u64,
    tx: Option<watch::Sender<Option<Result<Bytes, String>>>>,
}

impl Drop for InFlightGuard {
    fn drop(&mut self) {
        if let Some(tx) = self.tx.take() {
            let _ = tx.send(Some(Err("in-flight page fetch cancelled".to_string())));
        }
        if let Ok(mut map) = self.in_flight.try_lock() {
            remove_in_flight_if_gen(&mut map, &self.key, self.gen);
        } else {
            let in_flight = Arc::clone(&self.in_flight);
            let key = self.key;
            let gen = self.gen;
            if let Ok(handle) = tokio::runtime::Handle::try_current() {
                handle.spawn(async move {
                    let mut map = in_flight.lock().await;
                    remove_in_flight_if_gen(&mut map, &key, gen);
                });
            }
        }
    }
}

impl StreamEngine {
    pub fn new(
        ram_cache: Arc<RamRingCache>,
        disk_cache: Arc<DiskLruCache>,
        pacer: Arc<AntiBanPacer>,
    ) -> Self {
        Self::new_with_telemetry(
            ram_cache,
            disk_cache,
            pacer,
            Arc::new(TelemetryStore::new()),
        )
    }

    pub fn new_with_telemetry(
        ram_cache: Arc<RamRingCache>,
        disk_cache: Arc<DiskLruCache>,
        pacer: Arc<AntiBanPacer>,
        telemetry: Arc<TelemetryStore>,
    ) -> Self {
        Self::with_limits_and_telemetry(ram_cache, disk_cache, pacer, telemetry, 16, 12)
    }

    pub fn with_limits(
        ram_cache: Arc<RamRingCache>,
        disk_cache: Arc<DiskLruCache>,
        pacer: Arc<AntiBanPacer>,
        max_bulk_connections: usize,
        per_account_limit: usize,
    ) -> Self {
        Self::with_limits_and_telemetry(
            ram_cache,
            disk_cache,
            pacer,
            Arc::new(TelemetryStore::new()),
            max_bulk_connections,
            per_account_limit,
        )
    }

    pub fn with_limits_and_telemetry(
        ram_cache: Arc<RamRingCache>,
        disk_cache: Arc<DiskLruCache>,
        pacer: Arc<AntiBanPacer>,
        telemetry: Arc<TelemetryStore>,
        max_bulk_connections: usize,
        per_account_limit: usize,
    ) -> Self {
        let (prefetch_gen_tx, _) = watch::channel(1u64);
        Self {
            ram_cache,
            disk_cache,
            pacer,
            telemetry,
            dc_auth_states: Arc::new(RwLock::new(HashMap::new())),
            dc_disconnect_cooldowns: Mutex::new(HashMap::new()),
            media_meta: Mutex::new(BoundedLruMap::new(MAX_MEDIA_META_ENTRIES)),
            refresh_locks: Mutex::new(BoundedLruMap::new(MAX_REFRESH_LOCK_ENTRIES)),
            in_flight: Arc::new(Mutex::new(HashMap::new())),
            in_flight_gen: AtomicU64::new(1),
            bulk_semaphore: Arc::new(Semaphore::new(max_bulk_connections.max(1))),
            per_account_limit: per_account_limit.max(1),
            account_semaphores: RwLock::new(HashMap::new()),
            express_semaphores: RwLock::new(HashMap::new()),
            prefetch_semaphore: Arc::new(Semaphore::new(4)),
            prefetch_gen_tx,
            prefetch_target: std::sync::Mutex::new(None),
            slot_rr: AtomicUsize::new(0),
        }
    }

    pub fn advance_prefetch_gen(&self) -> u64 {
        let mut next = 1u64;
        self.prefetch_gen_tx.send_modify(|g| {
            *g = g.wrapping_add(1);
            next = *g;
        });
        next
    }

    pub fn current_prefetch_gen(&self) -> u64 {
        *self.prefetch_gen_tx.borrow()
    }

    pub fn advance_prefetch_gen_for_target(
        &self,
        chat_id: i64,
        message_id: i32,
        next_page_offset: i64,
    ) -> u64 {
        let should_advance = {
            let mut target = self
                .prefetch_target
                .lock()
                .unwrap_or_else(|e| e.into_inner());
            let page_sz = CHUNK_PAGE_SIZE as i64;
            let advance = match *target {
                Some((c, m, last_off)) => {
                    c != chat_id
                        || m != message_id
                        || next_page_offset < last_off
                        || next_page_offset > last_off + page_sz * 4
                }
                None => false,
            };
            *target = Some((chat_id, message_id, next_page_offset));
            advance
        };
        if should_advance {
            self.advance_prefetch_gen()
        } else {
            self.current_prefetch_gen()
        }
    }

    async fn maybe_disconnect_dc(
        &self,
        slot: usize,
        dc_id: i32,
        is_express: bool,
        handle: &grammers_mtsender::SenderPoolHandle,
    ) {
        let should = {
            let mut map = self.dc_disconnect_cooldowns.lock().await;
            should_disconnect_dc_now(
                &mut map,
                (slot, dc_id, is_express),
                std::time::Instant::now(),
            )
        };
        if should {
            handle.disconnect_from_dc(dc_id);
            self.telemetry.record_dc_disconnect(dc_id);
        }
    }

    pub async fn put_media_meta(&self, meta: MediaStreamMeta) {
        let mut lru = self.media_meta.lock().await;
        lru.insert((meta.chat_id, meta.message_id), meta);
    }

    pub async fn get_media_meta(&self, chat_id: i64, message_id: i32) -> Option<MediaStreamMeta> {
        self.media_meta
            .lock()
            .await
            .get_cloned(&(chat_id, message_id))
    }

    pub async fn clear_authed_dcs_for_slot(&self, slot: usize) {
        let mut st = self.dc_auth_states.write().await;
        st.retain(|(s, _), _| *s != slot);
    }

    pub async fn clear_authed_dc(&self, slot: usize, dc_id: i32) {
        let mut st = self.dc_auth_states.write().await;
        st.remove(&(slot, dc_id));
    }

    pub async fn is_dc_authed(&self, slot: usize, dc_id: i32) -> bool {
        let map = self.dc_auth_states.read().await;
        matches!(map.get(&(slot, dc_id)), Some(DcAuthState::Authed))
    }

    pub async fn cleanup_account_semaphores(&self, slot: Option<usize>) {
        let mut bulk = self.account_semaphores.write().await;
        let mut exp = self.express_semaphores.write().await;
        match slot {
            Some(s) => {
                bulk.remove(&s);
                exp.remove(&s);
            }
            None => {
                bulk.clear();
                exp.clear();
            }
        }
    }

    async fn get_lane_semaphore(
        sem_map: &RwLock<AccountSemaphoreMap>,
        slot: usize,
        limit: usize,
    ) -> Arc<Semaphore> {
        {
            let map = sem_map.read().await;
            if let Some(sem) = map.get(&slot) {
                return Arc::clone(sem);
            }
        }
        let mut map = sem_map.write().await;
        Arc::clone(
            map.entry(slot)
                .or_insert_with(|| Arc::new(Semaphore::new(limit))),
        )
    }

    async fn get_account_semaphore(&self, slot: usize, is_express: bool) -> Arc<Semaphore> {
        if is_express {
            Self::get_lane_semaphore(
                &self.express_semaphores,
                slot,
                self.per_account_limit.max(16),
            )
            .await
        } else {
            Self::get_lane_semaphore(&self.account_semaphores, slot, self.per_account_limit).await
        }
    }

    async fn get_refresh_lock(&self, key: (i64, i32)) -> Arc<Mutex<()>> {
        let mut lru = self.refresh_locks.lock().await;
        if let Some(lock) = lru.get_cloned(&key) {
            return lock;
        }
        while lru.is_full() {
            lru.evict_one_matching(|lock| lock.try_lock().is_ok());
        }
        let lock = Arc::new(Mutex::new(()));
        lru.insert(key, Arc::clone(&lock));
        lock
    }

    async fn copy_auth_to_dc_inner(
        client: &Client,
        dc_id: i32,
        slot: usize,
        pacer: &AntiBanPacer,
    ) -> Result<(), String> {
        for attempt in 0..2 {
            let exp = tl::functions::auth::ExportAuthorization { dc_id };
            let res =
                match tokio::time::timeout(std::time::Duration::from_secs(12), client.invoke(&exp))
                    .await
                {
                    Ok(Ok(r)) => r,
                    Ok(Err(e)) => {
                        let err_str = format!("{e:?}");
                        if err_str.contains("DC_ID_INVALID") {
                            return Ok(());
                        }
                        if let Some(secs) = extract_flood_wait_secs(&err_str) {
                            pacer.report_flood_wait(slot, secs).await;
                            return Err(format!("FLOOD_WAIT_{secs}: {err_str}"));
                        }
                        return Err(format!("ExportAuthorization error: {err_str}"));
                    }
                    Err(_) => return Err("ExportAuthorization timed out".to_string()),
                };

            match res {
                tl::enums::auth::ExportedAuthorization::Authorization(auth) => {
                    let imp = tl::functions::auth::ImportAuthorization {
                        id: auth.id,
                        bytes: auth.bytes,
                    };
                    match tokio::time::timeout(
                        std::time::Duration::from_secs(12),
                        client.invoke_in_dc(dc_id, &imp),
                    )
                    .await
                    {
                        Ok(Ok(_)) => return Ok(()),
                        Ok(Err(e)) => {
                            let err_str = format!("{e:?}");
                            if err_str.contains("DC_ID_INVALID") {
                                return Ok(());
                            }
                            if let Some(secs) = extract_flood_wait_secs(&err_str) {
                                pacer.report_flood_wait(slot, secs).await;
                                return Err(format!("FLOOD_WAIT_{secs}: {err_str}"));
                            }
                            if err_str.contains("AUTH_BYTES_INVALID") && attempt == 0 {
                                tokio::time::sleep(std::time::Duration::from_millis(75)).await;
                                continue;
                            }
                            return Err(format!("ImportAuthorization error: {err_str}"));
                        }
                        Err(_) => return Err("ImportAuthorization timed out".to_string()),
                    }
                }
            }
        }
        Err("ImportAuthorization failed after retry".to_string())
    }

    async fn ensure_dc_authed(
        &self,
        client: &Client,
        slot: usize,
        dc_id: i32,
        home_dc: i32,
    ) -> Result<(), String> {
        if dc_id == home_dc {
            return Ok(());
        }
        let c = client.clone();
        let pacer = Arc::clone(&self.pacer);
        self.ensure_dc_authed_with(slot, dc_id, move || async move {
            Self::copy_auth_to_dc_inner(&c, dc_id, slot, &pacer).await
        })
        .await
    }

    pub async fn ensure_dc_authed_with<F, Fut>(
        &self,
        slot: usize,
        dc_id: i32,
        handshake_fn: F,
    ) -> Result<(), String>
    where
        F: FnOnce() -> Fut + Send + 'static,
        Fut: std::future::Future<Output = Result<(), String>> + Send + 'static,
    {
        let key: DcAuthKey = (slot, dc_id);

        let maybe_rx = {
            let map = self.dc_auth_states.read().await;
            match map.get(&key) {
                Some(DcAuthState::Authed) => return Ok(()),
                Some(DcAuthState::Authing { rx }) => Some(rx.clone()),
                Some(DcAuthState::Failed {
                    reason,
                    backoff_until,
                    ..
                }) if std::time::Instant::now() < *backoff_until => {
                    return Err(format!("DC {dc_id} auth in backoff ({reason})"));
                }
                _ => None,
            }
        };
        if let Some(mut rx) = maybe_rx {
            let _ = rx.wait_for(|v| v.is_some()).await;
            let res = rx
                .borrow()
                .as_ref()
                .cloned()
                .unwrap_or_else(|| Err(format!("DC {dc_id} auth channel closed")));
            return res;
        }

        let mut rx = {
            // singleflight under write lock so concurrent callers share one dc auth
            let mut map = self.dc_auth_states.write().await;
            let prev_failures = match map.get(&key) {
                Some(DcAuthState::Authed) => return Ok(()),
                Some(DcAuthState::Authing { rx }) => {
                    let mut rx_c = rx.clone();
                    drop(map);
                    let _ = rx_c.wait_for(|v| v.is_some()).await;
                    let res = rx_c
                        .borrow()
                        .as_ref()
                        .cloned()
                        .unwrap_or_else(|| Err(format!("DC {dc_id} auth channel closed")));
                    return res;
                }
                Some(DcAuthState::Failed {
                    reason,
                    backoff_until,
                    failures,
                }) => {
                    if std::time::Instant::now() < *backoff_until {
                        return Err(format!("DC {dc_id} auth in backoff ({reason})"));
                    }
                    *failures
                }
                _ => 0,
            };

            let (tx, rx) = watch::channel(None);
            map.insert(key, DcAuthState::Authing { rx: rx.clone() });

            let states_ref = Arc::clone(&self.dc_auth_states);
            tokio::spawn(async move {
                let res = handshake_fn().await;
                match &res {
                    Ok(()) => {
                        let mut st = states_ref.write().await;
                        st.insert(key, DcAuthState::Authed);
                    }
                    Err(err) => {
                        let backoff = if let Some(fw_secs) = extract_flood_wait_secs(err) {
                            std::time::Duration::from_secs(fw_secs.max(1))
                        } else {
                            let next_f = prev_failures.saturating_add(1);
                            let secs = (1u64 << next_f.saturating_sub(1).min(5)).min(30);
                            std::time::Duration::from_secs(secs)
                        };
                        let next_failures = prev_failures.saturating_add(1);
                        let mut st = states_ref.write().await;
                        st.insert(
                            key,
                            DcAuthState::Failed {
                                reason: err.clone(),
                                backoff_until: std::time::Instant::now() + backoff,
                                failures: next_failures,
                            },
                        );
                    }
                }
                let _ = tx.send(Some(res));
            });

            rx
        };

        let _ = rx.wait_for(|v| v.is_some()).await;
        let res = rx
            .borrow()
            .as_ref()
            .cloned()
            .unwrap_or_else(|| Err(format!("DC {dc_id} auth channel closed")));
        res
    }

    pub async fn fetch_page(
        self: &Arc<Self>,
        pool: &Arc<MultiAccountPool>,
        meta: &MediaStreamMeta,
        page_offset: i64,
        is_express: bool,
    ) -> Result<Bytes, String> {
        let pool = Arc::clone(pool);
        let meta_for_fetch = meta.clone();
        self.fetch_page_with(meta, page_offset, move || async move {
            self.fetch_page_from_telegram(&pool, &meta_for_fetch, page_offset, is_express)
                .await
        })
        .await
    }

    async fn fetch_page_with<F, Fut>(
        &self,
        meta: &MediaStreamMeta,
        page_offset: i64,
        fetcher: F,
    ) -> Result<Bytes, String>
    where
        F: FnOnce() -> Fut,
        Fut: std::future::Future<Output = Result<Bytes, String>>,
    {
        let key = PageKey {
            dc_id: meta.dc_id,
            doc_id: meta.doc_id,
            offset: page_offset,
        };

        if let Some(bytes) = self.ram_cache.get(&key) {
            self.telemetry.record_ram_hit();
            self.pacer.record_delivered_bytes(bytes.len());
            return Ok(bytes);
        }

        if let Some(bytes) = self
            .disk_cache
            .get_chunk_async(meta.dc_id, meta.doc_id, page_offset)
            .await
        {
            self.telemetry.record_disk_hit();
            self.ram_cache.insert(key, bytes.clone());
            self.pacer.record_delivered_bytes(bytes.len());
            return Ok(bytes);
        }

        self.telemetry.record_cache_miss();

        let mut guard = {
            let mut map = self.in_flight.lock().await;
            if let Some(existing) = map.get(&key) {
                let mut existing_rx = existing.rx.clone();
                drop(map);
                loop {
                    if let Some(res) = existing_rx.borrow().clone() {
                        if res.is_ok() {
                            self.telemetry.record_singleflight_hit();
                        }
                        return res;
                    }
                    if existing_rx.changed().await.is_err() {
                        return Err("in-flight page fetch dropped".to_string());
                    }
                }
            }
            let (tx, rx) = watch::channel(None);
            let gen = self.in_flight_gen.fetch_add(1, Ordering::Relaxed);
            map.insert(key, InFlightEntry { gen, rx });
            InFlightGuard {
                in_flight: Arc::clone(&self.in_flight),
                key,
                gen,
                tx: Some(tx),
            }
        };

        let result = fetcher().await;

        if let Ok(ref data) = result {
            self.ram_cache.insert(key, data.clone());
            self.disk_cache
                .put_chunk_async(meta.dc_id, meta.doc_id, page_offset, data.clone())
                .await;
        }

        if let Some(tx) = guard.tx.take() {
            let _ = tx.send(Some(result.clone()));
        }
        {
            let mut map = self.in_flight.lock().await;
            remove_in_flight_if_gen(&mut map, &key, guard.gen);
        }
        drop(guard);
        result
    }

    async fn fetch_page_from_telegram(
        &self,
        pool: &Arc<MultiAccountPool>,
        meta: &MediaStreamMeta,
        page_offset: i64,
        is_express: bool,
    ) -> Result<Bytes, String> {
        let authorized = pool.authorized_slot_indices().await;
        if authorized.is_empty() {
            return Err("No authorized Telegram accounts".to_string());
        }

        let mut candidates = Vec::with_capacity(MAX_SLOTS);
        for slot in &authorized {
            if !pool.is_chat_inaccessible(*slot, meta.chat_id).await {
                candidates.push(*slot);
            }
        }
        if candidates.is_empty() {
            candidates = authorized;
        }

        let rr_idx = self.slot_rr.fetch_add(1, Ordering::Relaxed);
        let mut ordered = Vec::with_capacity(candidates.len());
        for i in 0..candidates.len() {
            let s = candidates[(rr_idx + i) % candidates.len()];
            if !self.pacer.is_cooling(s).await {
                ordered.push(s);
            }
        }
        for s in candidates {
            if !ordered.contains(&s) {
                ordered.push(s);
            }
        }

        let mut current_meta = meta.clone();
        let mut last_err = String::from("No accounts succeeded");
        let total_attempts = ordered.len().max(MAX_FETCH_ATTEMPTS);

        for attempt in 0..total_attempts {
            let slot = ordered[attempt % ordered.len()];
            let Some(slot_entry) = pool.get_slot(slot).await else {
                continue;
            };

            let max_cooldown_wait = if is_express {
                Some(EXPRESS_MAX_COOLDOWN_SLEEP)
            } else {
                None
            };
            if let Err(rem_secs) = self
                .pacer
                .wait_for_slot_bounded(slot, CHUNK_PAGE_SIZE, is_express, max_cooldown_wait)
                .await
            {
                last_err = format!("FLOOD_WAIT_{rem_secs}: express slot {slot} cooling");
                if attempt + 1 >= ordered.len() {
                    break;
                }
                continue;
            }

            let _account_permit = self
                .get_account_semaphore(slot, is_express)
                .await
                .acquire_owned()
                .await
                .map_err(|e| e.to_string())?;

            let _permit = if !is_express {
                Some(
                    self.bulk_semaphore
                        .acquire()
                        .await
                        .map_err(|e| e.to_string())?,
                )
            } else {
                None
            };

            let (mut client, mut pool_handle) = if is_express {
                slot_entry.express_client_and_handle()
            } else {
                slot_entry.next_bulk_client_and_handle()
            };

            if !slot_entry.is_runner_alive(is_express) {
                let msg = format!("SenderPoolRunner exited on slot {slot} (express={is_express})");
                self.telemetry.record_runner_drop(current_meta.dc_id, &msg);
                let recovered = slot_entry.recover_dead_lanes(is_express, false);
                if recovered > 0 {
                    self.telemetry.record_runner_recovery(
                        current_meta.dc_id,
                        &format!("slot={slot} express={is_express} lanes={recovered}"),
                    );
                    (client, pool_handle) = if is_express {
                        slot_entry.express_client_and_handle()
                    } else {
                        slot_entry.next_bulk_client_and_handle()
                    };
                } else {
                    last_err = msg;
                    if attempt > 0 {
                        self.telemetry.record_retry(current_meta.dc_id);
                    }
                    continue;
                }
            }

            if attempt > 0 {
                self.telemetry.record_retry(current_meta.dc_id);
            }

            let home_dc = slot_entry
                .session
                .home_dc_id()
                .unwrap_or(current_meta.dc_id);
            if let Err(e) = self
                .ensure_dc_authed(&client, slot, current_meta.dc_id, home_dc)
                .await
            {
                let in_backoff = e.contains("auth in backoff");
                last_err = e;
                if in_backoff && attempt + 1 >= ordered.len() {
                    break;
                }
                if attempt + 1 < total_attempts && attempt + 1 >= ordered.len() {
                    tokio::time::sleep(retry_backoff_duration(attempt + 1 - ordered.len())).await;
                }
                continue;
            }

            let location = if current_meta.is_photo {
                tl::enums::InputFileLocation::InputPhotoFileLocation(
                    tl::types::InputPhotoFileLocation {
                        id: current_meta.doc_id,
                        access_hash: current_meta.access_hash,
                        file_reference: current_meta.file_reference.clone(),
                        thumb_size: current_meta.photo_thumb_size.clone(),
                    },
                )
            } else {
                tl::enums::InputFileLocation::InputDocumentFileLocation(
                    tl::types::InputDocumentFileLocation {
                        id: current_meta.doc_id,
                        access_hash: current_meta.access_hash,
                        file_reference: current_meta.file_reference.clone(),
                        thumb_size: String::new(),
                    },
                )
            };

            let req = tl::functions::upload::GetFile {
                precise: true,
                cdn_supported: false,
                location,
                offset: page_offset,
                limit: CHUNK_PAGE_SIZE as i32,
            };

            let timeout_secs = if is_express { 12 } else { 20 };
            let wire_start = std::time::Instant::now();
            let res = tokio::time::timeout(
                std::time::Duration::from_secs(timeout_secs),
                client.invoke_in_dc(current_meta.dc_id, &req),
            )
            .await;

            match res {
                Ok(Ok(tl::enums::upload::File::File(f))) => {
                    let lat_ms = wire_start.elapsed().as_millis() as u64;
                    self.telemetry
                        .record_chunk_success(current_meta.dc_id, f.bytes.len(), lat_ms);
                    self.pacer.report_success(slot, f.bytes.len()).await;
                    return Ok(Bytes::from(f.bytes));
                }
                Ok(Ok(tl::enums::upload::File::CdnRedirect(_))) => {
                    self.telemetry.record_error(
                        current_meta.dc_id,
                        "cdn_redirect",
                        "CDN redirects unsupported",
                    );
                    return Err("CDN redirects unsupported".to_string());
                }
                Ok(Err(e)) => {
                    let err_str = format!("{e:?}");
                    if err_str.contains("AUTH_KEY_UNREGISTERED") {
                        self.maybe_disconnect_dc(
                            slot,
                            current_meta.dc_id,
                            is_express,
                            &pool_handle,
                        )
                        .await;
                        self.clear_authed_dc(slot, current_meta.dc_id).await;
                        if self
                            .ensure_dc_authed(&client, slot, current_meta.dc_id, home_dc)
                            .await
                            .is_ok()
                        {
                            let retry_start = std::time::Instant::now();
                            if let Ok(Ok(tl::enums::upload::File::File(f))) = tokio::time::timeout(
                                std::time::Duration::from_secs(timeout_secs),
                                client.invoke_in_dc(current_meta.dc_id, &req),
                            )
                            .await
                            {
                                let lat_ms = retry_start.elapsed().as_millis() as u64;
                                self.telemetry.record_chunk_success(
                                    current_meta.dc_id,
                                    f.bytes.len(),
                                    lat_ms,
                                );
                                self.pacer.report_success(slot, f.bytes.len()).await;
                                return Ok(Bytes::from(f.bytes));
                            }
                        }
                        self.telemetry
                            .record_error(current_meta.dc_id, "auth_key", &err_str);
                        last_err = err_str;
                    } else if err_str.contains("FILE_REFERENCE_EXPIRED") {
                        if let Ok(refreshed) = self
                            .refresh_file_reference(
                                pool,
                                current_meta.chat_id,
                                current_meta.message_id,
                            )
                            .await
                        {
                            current_meta = refreshed;
                            let retry_loc = if current_meta.is_photo {
                                tl::enums::InputFileLocation::InputPhotoFileLocation(
                                    tl::types::InputPhotoFileLocation {
                                        id: current_meta.doc_id,
                                        access_hash: current_meta.access_hash,
                                        file_reference: current_meta.file_reference.clone(),
                                        thumb_size: current_meta.photo_thumb_size.clone(),
                                    },
                                )
                            } else {
                                tl::enums::InputFileLocation::InputDocumentFileLocation(
                                    tl::types::InputDocumentFileLocation {
                                        id: current_meta.doc_id,
                                        access_hash: current_meta.access_hash,
                                        file_reference: current_meta.file_reference.clone(),
                                        thumb_size: String::new(),
                                    },
                                )
                            };
                            let retry_req = tl::functions::upload::GetFile {
                                precise: true,
                                cdn_supported: false,
                                location: retry_loc,
                                offset: page_offset,
                                limit: CHUNK_PAGE_SIZE as i32,
                            };
                            let retry_start = std::time::Instant::now();
                            if let Ok(Ok(tl::enums::upload::File::File(f))) = tokio::time::timeout(
                                std::time::Duration::from_secs(timeout_secs),
                                client.invoke_in_dc(current_meta.dc_id, &retry_req),
                            )
                            .await
                            {
                                let lat_ms = retry_start.elapsed().as_millis() as u64;
                                self.telemetry.record_chunk_success(
                                    current_meta.dc_id,
                                    f.bytes.len(),
                                    lat_ms,
                                );
                                self.pacer.report_success(slot, f.bytes.len()).await;
                                return Ok(Bytes::from(f.bytes));
                            }
                        }
                        self.telemetry.record_error(
                            current_meta.dc_id,
                            "file_ref_expired",
                            &err_str,
                        );
                        last_err = err_str;
                    } else if let Some(wait_secs) = extract_flood_wait_secs(&err_str) {
                        self.telemetry
                            .record_flood_wait(current_meta.dc_id, wait_secs);
                        self.pacer.report_flood_wait(slot, wait_secs).await;
                        last_err = format!("FLOOD_WAIT_{wait_secs}: {err_str}");
                        if wait_secs > 5 && attempt + 1 >= ordered.len() {
                            break;
                        }
                        continue;
                    } else if is_runner_dropped_error(&err_str) {
                        self.telemetry
                            .record_runner_drop(current_meta.dc_id, &err_str);
                        let recovered = slot_entry.recover_dead_lanes(is_express, true);
                        if recovered > 0 {
                            self.telemetry.record_runner_recovery(
                                current_meta.dc_id,
                                &format!("slot={slot} express={is_express} lanes={recovered}"),
                            );
                        }
                        last_err = err_str;
                    } else if is_permanent_file_rpc_error(&err_str) {
                        self.telemetry
                            .record_error(current_meta.dc_id, "permanent_rpc", &err_str);
                        if slot > 0 {
                            pool.mark_chat_inaccessible(slot, current_meta.chat_id)
                                .await;
                        }
                        last_err = err_str;
                        if attempt + 1 >= ordered.len() {
                            break;
                        }
                        continue;
                    } else {
                        self.telemetry
                            .record_error(current_meta.dc_id, "rpc", &err_str);
                        last_err = err_str;
                    }
                }
                Err(_) => {
                    let msg = format!("GetFile timeout on slot {slot}");
                    self.telemetry.record_timeout(current_meta.dc_id, &msg);
                    self.maybe_disconnect_dc(slot, current_meta.dc_id, is_express, &pool_handle)
                        .await;
                    last_err = msg;
                }
            }

            if attempt + 1 < total_attempts && attempt + 1 >= ordered.len() {
                tokio::time::sleep(retry_backoff_duration(attempt + 1 - ordered.len())).await;
            }
        }

        Err(last_err)
    }

    pub async fn refresh_file_reference(
        &self,
        pool: &Arc<MultiAccountPool>,
        chat_id: i64,
        message_id: i32,
    ) -> Result<MediaStreamMeta, String> {
        let lock = self.get_refresh_lock((chat_id, message_id)).await;
        let _guard = lock.lock().await;

        let slot0 = pool
            .primary_slot()
            .await
            .ok_or_else(|| "Primary account not connected".to_string())?;
        let peer_ref = crate::session::normalize_peer_ref_for_messages(
            chat_id,
            slot0.resolve_peer_ref_with_dialogs(chat_id).await?,
        );
        let msgs = tokio::time::timeout(
            MTPROTO_RPC_TIMEOUT,
            slot0
                .express_client
                .get_messages_by_id(peer_ref, &[message_id]),
        )
        .await
        .map_err(|_| "Timed out refreshing message".to_string())?
        .map_err(|e| format!("Failed to refresh message: {e}"))?;
        let msg = msgs
            .into_iter()
            .flatten()
            .next()
            .ok_or_else(|| "Message not found".to_string())?;

        let meta = extract_stream_meta_from_message(chat_id, &msg, None)
            .ok_or_else(|| "Message has no streamable media".to_string())?;
        self.put_media_meta(meta.clone()).await;
        Ok(meta)
    }

    pub fn spawn_prewarm(self: &Arc<Self>, pool: Arc<MultiAccountPool>, meta: MediaStreamMeta) {
        if meta.size_bytes == 0 {
            return;
        }
        let gen = self.advance_prefetch_gen();
        {
            let mut target = self
                .prefetch_target
                .lock()
                .unwrap_or_else(|e| e.into_inner());
            *target = Some((meta.chat_id, meta.message_id, 0));
        }

        let engine_head = Arc::clone(self);
        let pool_head = Arc::clone(&pool);
        let meta_head = meta.clone();
        let mut rx_head = self.prefetch_gen_tx.subscribe();
        let rx_head_check = rx_head.clone();
        tokio::spawn(async move {
            tokio::select! {
                biased;
                _ = wait_for_prefetch_gen_change(&mut rx_head, gen) => {}
                _ = async move {
                    if *rx_head_check.borrow() != gen {
                        return;
                    }
                    let _ = engine_head
                        .fetch_page(&pool_head, &meta_head, 0, true)
                        .await;
                } => {}
            }
        });

        let page_sz = CHUNK_PAGE_SIZE as u64;
        if meta.size_bytes > page_sz {
            let raw_tail = meta.size_bytes.saturating_sub(page_sz);
            let tail_offset = (raw_tail - (raw_tail % page_sz)) as i64;
            if tail_offset > 0 {
                let engine_tail = Arc::clone(self);
                let mut rx_tail = self.prefetch_gen_tx.subscribe();
                let rx_tail_check = rx_tail.clone();
                tokio::spawn(async move {
                    tokio::select! {
                        biased;
                        _ = wait_for_prefetch_gen_change(&mut rx_tail, gen) => {}
                        _ = async move {
                            if *rx_tail_check.borrow() != gen {
                                return;
                            }
                            let _ = engine_tail
                                .fetch_page(&pool, &meta, tail_offset, true)
                                .await;
                        } => {}
                    }
                });
            }
        }
    }

    pub fn spawn_lookahead(
        self: &Arc<Self>,
        pool: Arc<MultiAccountPool>,
        meta: MediaStreamMeta,
        next_page_offset: i64,
    ) {
        let gen =
            self.advance_prefetch_gen_for_target(meta.chat_id, meta.message_id, next_page_offset);
        let page_sz = CHUNK_PAGE_SIZE as i64;
        for step in 0..2i64 {
            let off = next_page_offset + step * page_sz;
            if off < 0 || (off as u64) >= meta.size_bytes {
                break;
            }
            let key = PageKey {
                dc_id: meta.dc_id,
                doc_id: meta.doc_id,
                offset: off,
            };
            if self.ram_cache.get(&key).is_some() {
                continue;
            }
            let engine = Arc::clone(self);
            let pool_ref = Arc::clone(&pool);
            let meta_ref = meta.clone();
            let mut rx_cancel = self.prefetch_gen_tx.subscribe();
            let rx_check = rx_cancel.clone();
            tokio::spawn(async move {
                tokio::select! {
                    biased;
                    _ = wait_for_prefetch_gen_change(&mut rx_cancel, gen) => {}
                    _ = async move {
                        let Ok(_permit) = engine.prefetch_semaphore.acquire().await else {
                            return;
                        };
                        if *rx_check.borrow() != gen {
                            return;
                        }
                        let _ = engine.fetch_page(&pool_ref, &meta_ref, off, false).await;
                    } => {}
                }
            });
        }
    }
}

pub fn extract_stream_meta_from_message(
    chat_id: i64,
    msg: &grammers_client::message::Message,
    override_filename: Option<&str>,
) -> Option<MediaStreamMeta> {
    use grammers_client::media::Media;
    let media = msg.media()?;
    match media {
        Media::Document(doc) => match doc.raw.document.as_ref()? {
            tl::enums::Document::Document(d) => {
                let fname = override_filename
                    .filter(|s| !s.trim().is_empty())
                    .map(|s| s.to_string())
                    .or_else(|| doc.name().filter(|n| !n.is_empty()).map(|n| n.to_string()))
                    .unwrap_or_else(|| format!("file_{}.bin", d.id));
                Some(MediaStreamMeta {
                    chat_id,
                    message_id: msg.id(),
                    dc_id: d.dc_id,
                    doc_id: d.id,
                    access_hash: d.access_hash,
                    file_reference: d.file_reference.clone(),
                    size_bytes: d.size.max(0) as u64,
                    mime_type: if d.mime_type.is_empty() {
                        "application/octet-stream".to_string()
                    } else {
                        d.mime_type.clone()
                    },
                    filename: fname,
                    is_photo: false,
                    photo_thumb_size: String::new(),
                })
            }
            tl::enums::Document::Empty(_) => None,
        },
        Media::Sticker(st) => match st.document.raw.document.as_ref()? {
            tl::enums::Document::Document(d) => {
                let fname = override_filename
                    .filter(|s| !s.trim().is_empty())
                    .map(|s| s.to_string())
                    .or_else(|| st.document.name().map(|n| n.to_string()))
                    .unwrap_or_else(|| format!("sticker_{}.webp", d.id));
                Some(MediaStreamMeta {
                    chat_id,
                    message_id: msg.id(),
                    dc_id: d.dc_id,
                    doc_id: d.id,
                    access_hash: d.access_hash,
                    file_reference: d.file_reference.clone(),
                    size_bytes: d.size.max(0) as u64,
                    mime_type: if d.mime_type.is_empty() {
                        "image/webp".to_string()
                    } else {
                        d.mime_type.clone()
                    },
                    filename: fname,
                    is_photo: false,
                    photo_thumb_size: String::new(),
                })
            }
            tl::enums::Document::Empty(_) => None,
        },
        Media::Photo(photo) => {
            let best_thumb = photo.thumbs().into_iter().max_by_key(|t| t.size());
            let thumb_type = best_thumb
                .as_ref()
                .map(|t| t.photo_type())
                .unwrap_or_else(|| "w".to_string());
            let size = best_thumb.map(|t| t.size() as u64).unwrap_or(0);
            match photo.raw.photo.as_ref()? {
                tl::enums::Photo::Photo(p) => Some(MediaStreamMeta {
                    chat_id,
                    message_id: msg.id(),
                    dc_id: p.dc_id,
                    doc_id: p.id,
                    access_hash: p.access_hash,
                    file_reference: p.file_reference.clone(),
                    size_bytes: size,
                    mime_type: "image/jpeg".to_string(),
                    filename: override_filename
                        .filter(|s| !s.trim().is_empty())
                        .map(|s| s.to_string())
                        .unwrap_or_else(|| format!("photo_{}.jpg", p.id)),
                    is_photo: true,
                    photo_thumb_size: thumb_type,
                }),
                tl::enums::Photo::Empty(_) => None,
            }
        }
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::AtomicUsize;

    fn test_engine(max_bulk: usize, per_account_limit: usize) -> Arc<StreamEngine> {
        let dir = std::env::temp_dir().join(format!(
            "tg_core_stream_test_{}_{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap_or_default()
                .as_nanos()
        ));
        let ram = Arc::new(RamRingCache::new(1024 * 1024));
        let disk = Arc::new(DiskLruCache::new(&dir, 1).expect("init test disk cache"));
        let pacer = Arc::new(AntiBanPacer::new(10.0, 20.0, 16.0));
        Arc::new(StreamEngine::with_limits(
            ram,
            disk,
            pacer,
            max_bulk,
            per_account_limit,
        ))
    }

    #[tokio::test]
    async fn test_dc_auth_singleflight_10_concurrent_cancel_first() {
        let engine = test_engine(8, 12);
        let handshakes = Arc::new(AtomicUsize::new(0));

        let mut handles = Vec::new();
        for i in 0..10 {
            let eng = Arc::clone(&engine);
            let hs = Arc::clone(&handshakes);
            handles.push(tokio::spawn(async move {
                let fut = eng.ensure_dc_authed_with(0, 2, move || {
                    let hs = Arc::clone(&hs);
                    async move {
                        hs.fetch_add(1, Ordering::SeqCst);
                        tokio::time::sleep(std::time::Duration::from_millis(250)).await;
                        Ok(())
                    }
                });
                if i == 0 {
                    tokio::time::timeout(std::time::Duration::from_millis(50), fut)
                        .await
                        .map_err(|_| "caller_0_cancelled".to_string())
                        .and_then(|r| r)
                } else {
                    fut.await
                }
            }));
        }

        let mut ok_count = 0usize;
        let mut cancelled_0 = false;
        for (i, h) in handles.into_iter().enumerate() {
            let r = h.await.unwrap();
            if i == 0 {
                assert_eq!(r.unwrap_err(), "caller_0_cancelled");
                cancelled_0 = true;
            } else {
                r.expect("concurrent callers 1..9 must succeed");
                ok_count += 1;
            }
        }
        assert!(cancelled_0);
        assert_eq!(ok_count, 9);
        assert_eq!(
            handshakes.load(Ordering::SeqCst),
            1,
            "singleflight: exactly 1 handshake"
        );
        assert!(engine.is_dc_authed(0, 2).await);
    }

    #[tokio::test]
    async fn test_dc_auth_cancel_mid_handshake_reuses_completed_auth() {
        let engine = test_engine(8, 12);
        let handshakes = Arc::new(AtomicUsize::new(0));

        let hs1 = Arc::clone(&handshakes);
        let first = tokio::time::timeout(
            std::time::Duration::from_millis(40),
            engine.ensure_dc_authed_with(0, 2, move || async move {
                hs1.fetch_add(1, Ordering::SeqCst);
                tokio::time::sleep(std::time::Duration::from_millis(120)).await;
                Ok(())
            }),
        )
        .await;
        assert!(
            first.is_err(),
            "first caller timed out/cancelled mid-handshake"
        );

        tokio::time::sleep(std::time::Duration::from_millis(150)).await;
        assert!(engine.is_dc_authed(0, 2).await);

        let hs2 = Arc::clone(&handshakes);
        engine
            .ensure_dc_authed_with(0, 2, move || async move {
                hs2.fetch_add(1, Ordering::SeqCst);
                Ok(())
            })
            .await
            .expect("second request must succeed using cached auth");
        assert_eq!(handshakes.load(Ordering::SeqCst), 1);
    }

    #[tokio::test]
    async fn test_dc_auth_failure_backoff_and_flood_wait() {
        let engine = test_engine(8, 12);

        let r1 = engine
            .ensure_dc_authed_with(0, 2, || async {
                Err("FLOOD_WAIT_5: FloodWait(Some(5))".to_string())
            })
            .await;
        assert!(r1.is_err());
        assert!(!engine.is_dc_authed(0, 2).await);

        let r2 = engine
            .ensure_dc_authed_with(0, 2, || async {
                panic!("handshake must not run during backoff");
            })
            .await;
        assert!(r2.unwrap_err().contains("auth in backoff"));
    }

    #[tokio::test]
    async fn test_express_and_bulk_semaphore_lane_isolation() {
        let engine = test_engine(2, 2);

        let bulk_sem = engine.get_account_semaphore(0, false).await;
        let _b1 = bulk_sem.acquire().await.unwrap();
        let _b2 = bulk_sem.acquire().await.unwrap();
        let _g1 = engine.bulk_semaphore.acquire().await.unwrap();
        let _g2 = engine.bulk_semaphore.acquire().await.unwrap();

        assert!(bulk_sem.try_acquire().is_err());
        assert!(engine.bulk_semaphore.try_acquire().is_err());

        let express_sem = engine.get_account_semaphore(0, true).await;
        let exp_permit = express_sem
            .try_acquire()
            .expect("express lane must not be starved by saturated bulk lane");
        drop(exp_permit);

        engine.cleanup_account_semaphores(Some(0)).await;
        assert!(engine.account_semaphores.read().await.is_empty());
        assert!(engine.express_semaphores.read().await.is_empty());
    }

    #[test]
    fn test_retry_backoff_and_permanent_rpc_classification() {
        assert_eq!(
            retry_backoff_duration(0),
            std::time::Duration::from_millis(250)
        );
        assert_eq!(
            retry_backoff_duration(1),
            std::time::Duration::from_millis(500)
        );
        assert_eq!(
            retry_backoff_duration(2),
            std::time::Duration::from_millis(1000)
        );
        assert_eq!(
            retry_backoff_duration(9),
            std::time::Duration::from_millis(2000)
        );

        assert!(is_permanent_file_rpc_error("RpcError(400: MSG_ID_INVALID)"));
        assert!(is_permanent_file_rpc_error("CHANNEL_PRIVATE"));
        assert!(is_permanent_file_rpc_error("CHAT_ID_INVALID"));
        assert!(is_permanent_file_rpc_error("PEER_ID_INVALID"));
        assert!(is_permanent_file_rpc_error("LOCATION_INVALID"));
        assert!(is_permanent_file_rpc_error("FILE_ID_INVALID"));
        assert!(!is_permanent_file_rpc_error("FILE_REFERENCE_EXPIRED"));
        assert!(!is_permanent_file_rpc_error("FLOOD_WAIT_5"));
        assert!(!is_permanent_file_rpc_error("GetFile timeout on slot 0"));
        assert!(!is_permanent_file_rpc_error("connection reset by peer"));
    }

    #[test]
    fn test_bounded_lru_map_direct_eviction() {
        let mut map: BoundedLruMap<&str, i32> = BoundedLruMap::new(2);
        map.insert("a", 1);
        map.insert("b", 2);
        assert_eq!(map.len(), 2);

        assert_eq!(map.get_cloned(&"a"), Some(1));

        map.insert("a", 10);
        assert_eq!(map.len(), 2);
        assert_eq!(map.get_cloned(&"b"), Some(2));

        map.insert("c", 3);
        assert_eq!(map.len(), 2);
        assert_eq!(map.get_cloned(&"a"), None);
        assert_eq!(map.get_cloned(&"b"), Some(2));
        assert_eq!(map.get_cloned(&"c"), Some(3));
    }

    #[tokio::test]
    async fn test_in_flight_guard_notifies_waiter_on_cancel() {
        let engine = test_engine(4, 4);
        let meta = MediaStreamMeta {
            chat_id: 2002,
            message_id: 77,
            dc_id: 2,
            doc_id: 888_002,
            access_hash: 456,
            file_reference: vec![9, 8, 7],
            size_bytes: 1024,
            mime_type: "video/mp4".to_string(),
            filename: "clip.mp4".to_string(),
            is_photo: false,
            photo_thumb_size: String::new(),
        };

        let eng_leader = Arc::clone(&engine);
        let meta_leader = meta.clone();
        let leader = tokio::spawn(async move {
            let _ = tokio::time::timeout(
                std::time::Duration::from_millis(40),
                eng_leader.fetch_page_with(&meta_leader, 0, || async {
                    tokio::time::sleep(std::time::Duration::from_millis(300)).await;
                    Ok(Bytes::from_static(b"never"))
                }),
            )
            .await;
        });

        tokio::time::sleep(std::time::Duration::from_millis(10)).await;

        let waiter_res = engine
            .fetch_page_with(&meta, 0, || async {
                Ok(Bytes::from_static(b"should_not_run_while_in_flight"))
            })
            .await;

        leader.await.unwrap();
        let err = waiter_res.unwrap_err();
        assert!(
            err.contains("cancelled"),
            "waiter must be notified on leader cancel, got: {err}"
        );
        assert!(engine.in_flight.lock().await.is_empty());
    }

    #[tokio::test]
    async fn test_in_flight_guard_generation_prevents_stale_removal() {
        let engine = test_engine(4, 4);
        let key = PageKey {
            dc_id: 2,
            doc_id: 777_001,
            offset: 0,
        };
        let (tx_old, rx_old) = watch::channel(None);
        let (tx_new, rx_new) = watch::channel(None);

        let old_guard = InFlightGuard {
            in_flight: Arc::clone(&engine.in_flight),
            key,
            gen: 1,
            tx: Some(tx_old),
        };
        {
            let mut map = engine.in_flight.lock().await;
            map.insert(key, InFlightEntry { gen: 1, rx: rx_old });
            map.insert(key, InFlightEntry { gen: 2, rx: rx_new });
        }

        drop(old_guard);

        let map = engine.in_flight.lock().await;
        let entry = map
            .get(&key)
            .expect("stale guard drop must NOT remove newer leader entry");
        assert_eq!(entry.gen, 2);
        drop(tx_new);
    }

    #[tokio::test]
    async fn test_singleflight_waiter_records_telemetry_hit() {
        let engine = test_engine(4, 4);
        let meta = MediaStreamMeta {
            chat_id: 3003,
            message_id: 88,
            dc_id: 2,
            doc_id: 888_003,
            access_hash: 789,
            file_reference: vec![1, 2, 3],
            size_bytes: 1024,
            mime_type: "video/mp4".to_string(),
            filename: "sf.mp4".to_string(),
            is_photo: false,
            photo_thumb_size: String::new(),
        };

        let eng_leader = Arc::clone(&engine);
        let meta_leader = meta.clone();
        let leader = tokio::spawn(async move {
            eng_leader
                .fetch_page_with(&meta_leader, 0, || async {
                    tokio::time::sleep(std::time::Duration::from_millis(40)).await;
                    Ok(Bytes::from_static(b"coalesced-data"))
                })
                .await
        });

        tokio::time::sleep(std::time::Duration::from_millis(10)).await;
        let waiter_res = engine
            .fetch_page_with(&meta, 0, || async {
                Ok(Bytes::from_static(b"should_not_run"))
            })
            .await
            .expect("waiter should receive leader bytes");
        assert_eq!(waiter_res, Bytes::from_static(b"coalesced-data"));
        assert_eq!(
            leader.await.unwrap().unwrap(),
            Bytes::from_static(b"coalesced-data")
        );
        assert_eq!(engine.telemetry.snapshot().singleflight_hits, 1);
    }

    #[tokio::test]
    async fn test_refresh_file_reference_disconnected_and_uncached_self_user() {
        let engine = test_engine(4, 4);
        let pool = Arc::new(MultiAccountPool::new([0x44u8; 32]));
        let err = engine
            .refresh_file_reference(&pool, 6_161_427_514, 10)
            .await
            .unwrap_err();
        assert!(err.contains("Primary account not connected"));

        use grammers_session::types::PeerId;
        let self_id = 6_161_427_514_i64;
        let sess_dir =
            std::env::temp_dir().join(format!("tg_core_uncached_{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&sess_dir);
        std::fs::create_dir_all(&sess_dir).unwrap();
        let sess = crate::session::FileSession::new_staged(
            sess_dir.join("slot_0.json"),
            Arc::new(crate::session::SessionKey::new([0x44u8; 32])),
        );
        assert!(
            crate::session::resolve_session_peer_ref(&sess, self_id)
                .await
                .unwrap()
                .is_none(),
            "uncached self_user must return None before fallback"
        );
        let fallback_ref = PeerId::self_user().to_ambient_ref();
        let normalized = crate::session::normalize_peer_ref_for_messages(self_id, fallback_ref);
        assert_eq!(normalized.id, PeerId::user(self_id).unwrap());
        let _ = std::fs::remove_dir_all(&sess_dir);
    }

    #[tokio::test]
    async fn test_fetch_page_cancellation_cleans_in_flight() {
        let engine = test_engine(4, 4);
        let meta = MediaStreamMeta {
            chat_id: 1001,
            message_id: 42,
            dc_id: 2,
            doc_id: 999_001,
            access_hash: 123,
            file_reference: vec![1, 2, 3],
            size_bytes: 1024,
            mime_type: "video/mp4".to_string(),
            filename: "video.mp4".to_string(),
            is_photo: false,
            photo_thumb_size: String::new(),
        };

        let timed_out = tokio::time::timeout(
            std::time::Duration::from_millis(30),
            engine.fetch_page_with(&meta, 0, || async {
                tokio::time::sleep(std::time::Duration::from_millis(250)).await;
                Ok(Bytes::from_static(b"late"))
            }),
        )
        .await;
        assert!(timed_out.is_err(), "first fetch should be cancelled");
        assert!(
            engine.in_flight.lock().await.is_empty(),
            "Drop guard must remove cancelled key from in_flight"
        );

        let second = engine
            .fetch_page_with(&meta, 0, || async { Ok(Bytes::from_static(b"fresh-page")) })
            .await
            .expect("subsequent fetch must not be poisoned by cancelled in_flight");
        assert_eq!(second, Bytes::from_static(b"fresh-page"));
    }

    #[test]
    fn test_normalize_peer_ref_for_messages_avoids_self_user() {
        use grammers_session::types::PeerId;
        let self_id = 6_161_427_514_i64;
        let self_ref = PeerId::self_user().to_ambient_ref();
        let normalized = crate::session::normalize_peer_ref_for_messages(self_id, self_ref);
        assert_eq!(normalized.id, PeerId::user(self_id).unwrap());
        assert_ne!(normalized.id, PeerId::self_user());

        let other_id = 123_456_789_i64;
        let other_ref = PeerId::from_bot_api_dialog_id(other_id)
            .unwrap()
            .to_ambient_ref();
        let unchanged = crate::session::normalize_peer_ref_for_messages(other_id, other_ref);
        assert_eq!(unchanged.id, other_ref.id);
    }

    #[tokio::test]
    async fn test_media_meta_and_refresh_locks_bounded_lru() {
        let dir = std::env::temp_dir().join(format!(
            "tg_core_stream_lru_{}_{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_nanos())
                .unwrap_or(1)
        ));
        let ram = Arc::new(RamRingCache::new(1024 * 1024));
        let disk = Arc::new(DiskLruCache::new(&dir, 1).expect("init test disk cache"));
        let pacer = Arc::new(AntiBanPacer::new(16.0, 48.0, 24.0));
        let engine = StreamEngine::new(ram, disk, pacer);

        let make_meta = |msg_id: i32| MediaStreamMeta {
            chat_id: 1,
            message_id: msg_id,
            dc_id: 2,
            doc_id: msg_id as i64,
            access_hash: 0,
            file_reference: vec![],
            size_bytes: 100,
            mime_type: "application/octet-stream".to_string(),
            filename: "f.bin".to_string(),
            is_photo: false,
            photo_thumb_size: String::new(),
        };

        for id in 0..MAX_MEDIA_META_ENTRIES as i32 {
            engine.put_media_meta(make_meta(id)).await;
        }
        assert!(engine.get_media_meta(1, 0).await.is_some());

        engine
            .put_media_meta(make_meta(MAX_MEDIA_META_ENTRIES as i32))
            .await;
        assert!(engine.get_media_meta(1, 0).await.is_some());
        assert!(engine.get_media_meta(1, 1).await.is_none());
        assert!(engine
            .get_media_meta(1, MAX_MEDIA_META_ENTRIES as i32)
            .await
            .is_some());

        let active_lock = engine.get_refresh_lock((1, 0)).await;
        let _active_guard = active_lock.lock().await;
        for id in 1..=(MAX_REFRESH_LOCK_ENTRIES as i32 + 10) {
            let _ = engine.get_refresh_lock((1, id)).await;
        }
        let still_same = engine.get_refresh_lock((1, 0)).await;
        assert!(Arc::ptr_eq(&active_lock, &still_same));
        assert_eq!(
            engine.refresh_locks.lock().await.len(),
            MAX_REFRESH_LOCK_ENTRIES
        );

        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_dc_disconnect_cooldown_debounces_burst_timeouts() {
        let mut map = HashMap::new();
        let t0 = std::time::Instant::now();
        let key = (0usize, 1i32, true);
        assert!(should_disconnect_dc_now(&mut map, key, t0));
        assert!(!should_disconnect_dc_now(
            &mut map,
            key,
            t0 + std::time::Duration::from_secs(2)
        ));
        assert!(should_disconnect_dc_now(
            &mut map,
            (0usize, 4i32, true),
            t0 + std::time::Duration::from_secs(2)
        ));
        assert!(should_disconnect_dc_now(
            &mut map,
            key,
            t0 + std::time::Duration::from_secs(6)
        ));
    }

    #[test]
    fn test_is_runner_dropped_error_matches_grammers_variants() {
        assert!(is_runner_dropped_error(
            "Dropped(\"SenderPoolRunner was dropped during retry at send\")"
        ));
        assert!(is_runner_dropped_error(
            "Dropped(\"SenderPooLRunner was dropped\")"
        ));
        assert!(is_runner_dropped_error("SenderPoolRunner exited"));
        assert!(!is_runner_dropped_error("GetFile timeout on slot 0"));
    }

    #[tokio::test]
    async fn test_prefetch_generation_cancels_superseded_task() {
        let engine = test_engine(4, 4);
        let gen1 = engine.advance_prefetch_gen_for_target(100, 1, 0);
        assert_eq!(
            engine.advance_prefetch_gen_for_target(100, 1, CHUNK_PAGE_SIZE as i64),
            gen1
        );

        let mut rx = engine.prefetch_gen_tx.subscribe();
        let completed = Arc::new(std::sync::atomic::AtomicBool::new(false));
        let completed_bg = Arc::clone(&completed);
        let handle = tokio::spawn(async move {
            tokio::select! {
                biased;
                _ = wait_for_prefetch_gen_change(&mut rx, gen1) => false,
                _ = async move {
                    tokio::time::sleep(std::time::Duration::from_secs(5)).await;
                    completed_bg.store(true, Ordering::SeqCst);
                    true
                } => true,
            }
        });

        tokio::task::yield_now().await;
        let gen2 = engine.advance_prefetch_gen_for_target(100, 1, 0);
        assert!(gen2 > gen1);
        let finished_normally = handle.await.unwrap();
        assert!(!finished_normally);
        assert!(!completed.load(Ordering::SeqCst));

        let gen3 = engine.advance_prefetch_gen_for_target(100, 2, 0);
        assert!(gen3 > gen2);
    }
}
