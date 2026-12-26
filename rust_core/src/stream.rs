use bytes::Bytes;
use grammers_client::Client;
use grammers_mtsender::SenderPoolHandle;
use grammers_tl_types as tl;
use std::collections::{HashMap, VecDeque};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use tokio::sync::{RwLock, Semaphore};

use crate::safety::AntiBanPacer;

#[derive(Copy, Clone, Debug, PartialEq, Eq)]
pub enum StreamPriority {
    High,
    Bulk,
}

#[derive(Hash, PartialEq, Eq, Clone, Debug)]
pub struct ChunkKey {
    pub tenant_id: String,
    pub dc_id: i32,
    pub doc_id: i64,
    pub offset: i64,
    pub limit: i32,
}

pub const CACHE_PAGE_SIZE: i64 = 512 * 1024;
pub const MAX_CHUNK_SIZE_BYTES: i32 = 4 * 1024 * 1024;

struct CacheState {
    entries: HashMap<ChunkKey, Bytes>,
    keys: VecDeque<ChunkKey>,
    total_bytes: usize,
}

pub struct ChunkRingCache {
    state: RwLock<CacheState>,
    max_entries: usize,
    max_bytes: usize,
}

impl ChunkRingCache {
    pub fn new(max_entries: usize) -> Self {
        let max_bytes = max_entries
            .saturating_mul(CACHE_PAGE_SIZE as usize)
            .max(4 * 1024 * 1024);
        Self {
            state: RwLock::new(CacheState {
                entries: HashMap::with_capacity(max_entries),
                keys: VecDeque::with_capacity(max_entries),
                total_bytes: 0,
            }),
            max_entries,
            max_bytes,
        }
    }

    fn insert_single(
        st: &mut CacheState,
        max_entries: usize,
        max_bytes: usize,
        key: ChunkKey,
        data: Bytes,
    ) {
        if let Some(prev) = st.entries.get(&key) {
            st.total_bytes = st.total_bytes.saturating_sub(prev.len());
        } else {
            st.keys.push_back(key.clone());
        }
        st.total_bytes = st.total_bytes.saturating_add(data.len());
        st.entries.insert(key, data);

        while st.entries.len() > max_entries || (st.total_bytes > max_bytes && st.entries.len() > 1)
        {
            if let Some(oldest) = st.keys.pop_front() {
                if let Some(removed) = st.entries.remove(&oldest) {
                    st.total_bytes = st.total_bytes.saturating_sub(removed.len());
                }
            } else {
                break;
            }
        }
    }

    fn touch_key(keys: &mut VecDeque<ChunkKey>, key: &ChunkKey) {
        if let Some(pos) = keys.iter().position(|k| k == key) {
            if let Some(k) = keys.remove(pos) {
                keys.push_back(k);
            }
        }
    }

    pub async fn get(&self, key: &ChunkKey) -> Option<Bytes> {
        let mut st = self.state.write().await;
        if let Some(exact) = st.entries.get(key).cloned() {
            Self::touch_key(&mut st.keys, key);
            return Some(exact);
        }
        if key.offset < 0 || key.limit <= 0 || key.limit > MAX_CHUNK_SIZE_BYTES {
            return None;
        }
        let page_sz = CACHE_PAGE_SIZE;
        let first_page = key.offset - (key.offset % page_sz);
        let end_offset = key.offset.checked_add(key.limit as i64)?;
        let mut assembled = bytes::BytesMut::with_capacity(key.limit as usize);
        let mut touched_pages: Vec<ChunkKey> = Vec::new();
        let mut cur_page = first_page;
        while cur_page < end_offset {
            let p_key = ChunkKey {
                tenant_id: key.tenant_id.clone(),
                dc_id: key.dc_id,
                doc_id: key.doc_id,
                offset: cur_page,
                limit: page_sz as i32,
            };
            let page_bytes = st.entries.get(&p_key)?;
            let slice_start = (key.offset.max(cur_page) - cur_page) as usize;
            let page_end = cur_page + page_bytes.len() as i64;
            let slice_end = (end_offset.min(page_end) - cur_page) as usize;
            if slice_start > slice_end || slice_end > page_bytes.len() {
                return None;
            }
            assembled.extend_from_slice(&page_bytes[slice_start..slice_end]);
            touched_pages.push(p_key);
            if (page_bytes.len() as i64) < page_sz {
                if page_end < end_offset {
                    return None;
                }
                break;
            }
            cur_page += page_sz;
        }
        if assembled.len() == key.limit as usize {
            for p_key in &touched_pages {
                Self::touch_key(&mut st.keys, p_key);
            }
            Some(assembled.freeze())
        } else {
            None
        }
    }

    pub async fn insert(&self, key: ChunkKey, data: Bytes) {
        if data.is_empty() {
            return;
        }
        let mut st = self.state.write().await;

        let page_sz = CACHE_PAGE_SIZE as usize;
        if key.offset % CACHE_PAGE_SIZE == 0
            && data.len() == key.limit as usize
            && data.len() >= page_sz
            && data.len().is_multiple_of(page_sz)
        {
            let pages = data.len() / page_sz;
            for p_idx in 0..pages {
                let p_off = key.offset + (p_idx * page_sz) as i64;
                let p_key = ChunkKey {
                    tenant_id: key.tenant_id.clone(),
                    dc_id: key.dc_id,
                    doc_id: key.doc_id,
                    offset: p_off,
                    limit: page_sz as i32,
                };
                let slice = data.slice((p_idx * page_sz)..((p_idx + 1) * page_sz));
                Self::insert_single(&mut st, self.max_entries, self.max_bytes, p_key, slice);
            }
            return;
        }
        Self::insert_single(&mut st, self.max_entries, self.max_bytes, key, data);
    }
}

type AuthedDcKey = (String, usize, i32, bool);
pub type DcAuthKey = (String, usize, i32);
type AccountSemaphoreMap = HashMap<(String, usize), Arc<Semaphore>>;

#[derive(Clone, Debug)]
enum DcAuthState {
    Authing {
        rx: tokio::sync::watch::Receiver<Option<Result<(), String>>>,
    },
    Authed,
    Failed {
        reason: String,
        backoff_until: std::time::Instant,
        failures: u32,
    },
}
type SessionGenMap = HashMap<(String, String), (u64, Arc<tokio::sync::Notify>)>;
type InFlightKey = (ChunkKey, Option<usize>);
#[derive(Clone)]
struct InFlightEntry {
    tx: tokio::sync::broadcast::Sender<Result<Bytes, String>>,
    active: Arc<AtomicBool>,
}
type InFlightMap = HashMap<InFlightKey, InFlightEntry>;

struct InFlightGuard {
    in_flight: Arc<tokio::sync::Mutex<InFlightMap>>,
    key: InFlightKey,
    tx: tokio::sync::broadcast::Sender<Result<Bytes, String>>,
    active: Arc<AtomicBool>,
    completed: bool,
}

impl Drop for InFlightGuard {
    fn drop(&mut self) {
        // flip active off before broadcasting so waking waiters don't re-subscribe to this entry
        if !self.completed {
            self.active.store(false, Ordering::Release);
            let active_ptr = Arc::clone(&self.active);
            if let Ok(mut map) = self.in_flight.try_lock() {
                if let Some(cur) = map.get(&self.key) {
                    if Arc::ptr_eq(&cur.active, &active_ptr) {
                        map.remove(&self.key);
                    }
                }
            } else {
                let in_flight = Arc::clone(&self.in_flight);
                let key = self.key.clone();
                tokio::spawn(async move {
                    let mut map = in_flight.lock().await;
                    if let Some(cur) = map.get(&key) {
                        if Arc::ptr_eq(&cur.active, &active_ptr) {
                            map.remove(&key);
                        }
                    }
                });
            }
            let _ = self.tx.send(Err("INFLIGHT_CANCELLED".to_string()));
        }
    }
}

type DcDisconnectCooldownMap = HashMap<AuthedDcKey, std::time::Instant>;

pub struct StreamEngine {
    cache: Arc<ChunkRingCache>,
    bulk_semaphore: Arc<Semaphore>,
    per_account_limit: usize,
    account_semaphores: Arc<RwLock<AccountSemaphoreMap>>,
    express_semaphores: Arc<RwLock<AccountSemaphoreMap>>,
    pacer: Arc<AntiBanPacer>,
    authed_dcs: Arc<RwLock<std::collections::HashSet<AuthedDcKey>>>,
    dc_auth_states: Arc<RwLock<HashMap<DcAuthKey, DcAuthState>>>,
    dc_disconnect_cooldowns: Arc<RwLock<DcDisconnectCooldownMap>>,
    in_flight: Arc<tokio::sync::Mutex<InFlightMap>>,
    session_generations: Arc<RwLock<SessionGenMap>>,
}

const DC_DISCONNECT_COOLDOWN: std::time::Duration = std::time::Duration::from_secs(5);

pub use tg_core_common::is_runner_dropped_error;

impl StreamEngine {
    #[allow(dead_code)]
    pub fn new(pacer: Arc<AntiBanPacer>, max_bulk_connections: usize) -> Self {
        Self::with_limits(pacer, max_bulk_connections, 256, 12)
    }

    pub fn with_limits(
        pacer: Arc<AntiBanPacer>,
        max_bulk_connections: usize,
        cache_entries: usize,
        per_account_limit: usize,
    ) -> Self {
        Self {
            cache: Arc::new(ChunkRingCache::new(cache_entries.max(8))),
            bulk_semaphore: Arc::new(Semaphore::new(max_bulk_connections.max(1))),
            per_account_limit: per_account_limit.max(1),
            account_semaphores: Arc::new(RwLock::new(HashMap::new())),
            express_semaphores: Arc::new(RwLock::new(HashMap::new())),
            pacer,
            authed_dcs: Arc::new(RwLock::new(std::collections::HashSet::new())),
            dc_auth_states: Arc::new(RwLock::new(HashMap::new())),
            dc_disconnect_cooldowns: Arc::new(RwLock::new(HashMap::new())),
            in_flight: Arc::new(tokio::sync::Mutex::new(HashMap::new())),
            session_generations: Arc::new(RwLock::new(HashMap::new())),
        }
    }

    pub(crate) fn parse_flood_wait_secs(err_str: &str) -> Option<u64> {
        tg_core_common::extract_flood_wait_secs(err_str)
    }

    pub async fn cleanup_account_semaphores(&self, tenant_id: &str, account_idx: Option<usize>) {
        let mut bulk = self.account_semaphores.write().await;
        let mut exp = self.express_semaphores.write().await;
        match account_idx {
            Some(idx) => {
                let k = (tenant_id.to_string(), idx);
                bulk.remove(&k);
                exp.remove(&k);
            }
            None => {
                bulk.retain(|(t, _), _| t != tenant_id);
                exp.retain(|(t, _), _| t != tenant_id);
            }
        }
    }

    async fn get_lane_semaphore(
        sem_map: &RwLock<AccountSemaphoreMap>,
        tenant_id: &str,
        account_idx: usize,
        limit: usize,
    ) -> Arc<Semaphore> {
        let key = (tenant_id.to_string(), account_idx);
        {
            let map = sem_map.read().await;
            if let Some(sem) = map.get(&key) {
                return Arc::clone(sem);
            }
        }
        let mut map = sem_map.write().await;
        Arc::clone(
            map.entry(key)
                .or_insert_with(|| Arc::new(Semaphore::new(limit))),
        )
    }

    async fn get_account_semaphore(
        &self,
        tenant_id: &str,
        account_idx: usize,
        priority: StreamPriority,
    ) -> Arc<Semaphore> {
        if priority == StreamPriority::High {
            Self::get_lane_semaphore(
                &self.express_semaphores,
                tenant_id,
                account_idx,
                self.per_account_limit.max(16),
            )
            .await
        } else {
            Self::get_lane_semaphore(
                &self.account_semaphores,
                tenant_id,
                account_idx,
                self.per_account_limit,
            )
            .await
        }
    }

    async fn copy_auth_to_dc_inner(
        client: &Client,
        dc_id: i32,
        tenant_id: &str,
        account_idx: usize,
        pacer: &AntiBanPacer,
    ) -> Result<(), String> {
        let t_start = std::time::Instant::now();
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
                        if let Some(secs) = Self::parse_flood_wait_secs(&err_str) {
                            pacer
                                .report_flood_wait_scoped(tenant_id, account_idx, secs)
                                .await;
                            return Err(format!("FLOOD_WAIT_{secs}: {err_str}"));
                        }
                        return Err(format!("ExportAuthorization error: {e:?}"));
                    }
                    Err(_) => {
                        return Err("ExportAuthorization timed out after 12s".to_string());
                    }
                };
            tracing::info!(
                "DC {dc_id} auth export done in {}ms (tenant={tenant_id}, account={account_idx})",
                t_start.elapsed().as_millis()
            );
            match res {
                tl::enums::auth::ExportedAuthorization::Authorization(auth) => {
                    let t_imp = std::time::Instant::now();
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
                        Ok(Ok(_)) => {
                            tracing::info!(
                                "DC {dc_id} auth import done in {}ms (tenant={tenant_id}, account={account_idx})",
                                t_imp.elapsed().as_millis()
                            );
                            return Ok(());
                        }
                        Ok(Err(e)) => {
                            let err_str = format!("{e:?}");
                            if err_str.contains("DC_ID_INVALID") {
                                return Ok(());
                            }
                            if let Some(secs) = Self::parse_flood_wait_secs(&err_str) {
                                pacer
                                    .report_flood_wait_scoped(tenant_id, account_idx, secs)
                                    .await;
                                return Err(format!("FLOOD_WAIT_{secs}: {err_str}"));
                            }
                            if err_str.contains("AUTH_BYTES_INVALID") && attempt == 0 {
                                tokio::time::sleep(std::time::Duration::from_millis(75)).await;
                                continue;
                            }
                            return Err(format!("ImportAuthorization error: {e:?}"));
                        }
                        Err(_) => return Err("ImportAuthorization timed out after 12s".to_string()),
                    }
                }
            }
        }
        Err("ImportAuthorization failed after retry".to_string())
    }

    pub async fn is_dc_authed(&self, tenant_id: &str, account_idx: usize, dc_id: i32) -> bool {
        let key = (tenant_id.to_string(), account_idx, dc_id);
        let map = self.dc_auth_states.read().await;
        matches!(map.get(&key), Some(DcAuthState::Authed))
    }

    pub async fn ensure_dc_authed(
        &self,
        client: &Client,
        tenant_id: &str,
        account_idx: usize,
        dc_id: i32,
    ) -> Result<(), String> {
        let c = client.clone();
        let tid = tenant_id.to_string();
        let pacer = Arc::clone(&self.pacer);
        self.ensure_dc_authed_with(tenant_id, account_idx, dc_id, move || {
            let c = c.clone();
            let tid = tid.clone();
            let pacer = Arc::clone(&pacer);
            async move { Self::copy_auth_to_dc_inner(&c, dc_id, &tid, account_idx, &pacer).await }
        })
        .await
    }

    pub async fn ensure_dc_authed_with<F, Fut>(
        &self,
        tenant_id: &str,
        account_idx: usize,
        dc_id: i32,
        handshake_fn: F,
    ) -> Result<(), String>
    where
        F: FnOnce() -> Fut + Send + 'static,
        Fut: std::future::Future<Output = Result<(), String>> + Send + 'static,
    {
        let key: DcAuthKey = (tenant_id.to_string(), account_idx, dc_id);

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
            tracing::info!(
                "joined in-flight auth for DC {dc_id} (tenant={tenant_id}, account={account_idx})"
            );
            let _ = rx.wait_for(|v| v.is_some()).await;
            let res = rx
                .borrow()
                .as_ref()
                .cloned()
                .unwrap_or_else(|| Err(format!("DC {dc_id} auth channel closed")));
            return res;
        }

        let mut rx = {
            let mut map = self.dc_auth_states.write().await;
            let prev_failures = match map.get(&key) {
                Some(DcAuthState::Authed) => return Ok(()),
                Some(DcAuthState::Authing { rx }) => {
                    let mut rx_c = rx.clone();
                    drop(map);
                    tracing::info!(
                        "joined in-flight auth for DC {dc_id} (tenant={tenant_id}, account={account_idx})"
                    );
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

            let (tx, rx) = tokio::sync::watch::channel(None);
            map.insert(key.clone(), DcAuthState::Authing { rx: rx.clone() });
            tracing::info!("DC {dc_id} auth start (tenant={tenant_id}, account={account_idx})");

            let states_ref = Arc::clone(&self.dc_auth_states);
            let authed_ref = Arc::clone(&self.authed_dcs);
            let tid_owned = tenant_id.to_string();
            let key_owned = key.clone();
            tokio::spawn(async move {
                let t0 = std::time::Instant::now();
                let res = handshake_fn().await;
                let elapsed_ms = t0.elapsed().as_millis();
                match &res {
                    Ok(()) => {
                        {
                            let mut st = states_ref.write().await;
                            st.insert(key_owned.clone(), DcAuthState::Authed);
                        }
                        {
                            let mut set = authed_ref.write().await;
                            set.insert((tid_owned.clone(), account_idx, dc_id, false));
                            set.insert((tid_owned.clone(), account_idx, dc_id, true));
                        }
                        tracing::info!(
                            "DC {dc_id} auth cached in {elapsed_ms}ms (tenant={tid_owned}, account={account_idx})"
                        );
                    }
                    Err(err) => {
                        let backoff = if let Some(fw_secs) = Self::parse_flood_wait_secs(err) {
                            std::time::Duration::from_secs(fw_secs.max(1))
                        } else {
                            let next_f = prev_failures.saturating_add(1);
                            let secs = (1u64 << next_f.saturating_sub(1).min(5)).min(30);
                            std::time::Duration::from_secs(secs)
                        };
                        let next_failures = prev_failures.saturating_add(1);
                        {
                            let mut st = states_ref.write().await;
                            st.insert(
                                key_owned,
                                DcAuthState::Failed {
                                    reason: err.clone(),
                                    backoff_until: std::time::Instant::now() + backoff,
                                    failures: next_failures,
                                },
                            );
                        }
                        tracing::warn!(
                            "DC {dc_id} auth failed (reason={err}, backoff={}s, tenant={tid_owned}, account={account_idx})",
                            backoff.as_secs()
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

    pub async fn mark_dc_authed(&self, tenant_id: &str, account_idx: usize, dc_id: i32) {
        {
            let mut st = self.dc_auth_states.write().await;
            st.insert(
                (tenant_id.to_string(), account_idx, dc_id),
                DcAuthState::Authed,
            );
        }
        let mut set = self.authed_dcs.write().await;
        set.insert((tenant_id.to_string(), account_idx, dc_id, false));
        set.insert((tenant_id.to_string(), account_idx, dc_id, true));
    }

    pub async fn clear_authed_dcs(&self, tenant_id: Option<&str>, account_idx: Option<usize>) {
        {
            let mut st = self.dc_auth_states.write().await;
            match (tenant_id, account_idx) {
                (Some(t), Some(idx)) => st.retain(|(tid, acc, _), _| !(tid == t && *acc == idx)),
                (Some(t), None) => st.retain(|(tid, _, _), _| tid != t),
                (None, Some(idx)) => st.retain(|(_, acc, _), _| *acc != idx),
                (None, None) => st.clear(),
            }
        }
        let mut set = self.authed_dcs.write().await;
        match (tenant_id, account_idx) {
            (Some(t), Some(idx)) => set.retain(|(tid, acc, _, _)| !(tid == t && *acc == idx)),
            (Some(t), None) => set.retain(|(tid, _, _, _)| tid != t),
            (None, Some(idx)) => set.retain(|(_, acc, _, _)| *acc != idx),
            (None, None) => set.clear(),
        }
    }

    pub async fn should_disconnect_dc(
        &self,
        tenant_id: &str,
        account_idx: usize,
        dc_id: i32,
        is_express: bool,
        cooldown: std::time::Duration,
    ) -> bool {
        let key = (tenant_id.to_string(), account_idx, dc_id, is_express);
        let now = std::time::Instant::now();
        let mut map = self.dc_disconnect_cooldowns.write().await;
        if map.len() > 256 {
            map.retain(|_, ts| now.duration_since(*ts) < cooldown.saturating_mul(4));
        }
        if let Some(last) = map.get(&key) {
            if now.duration_since(*last) < cooldown {
                return false;
            }
        }
        map.insert(key, now);
        true
    }

    #[allow(clippy::too_many_arguments)]
    async fn fetch_single_subchunk(
        &self,
        client: &Client,
        pool_handle: Option<&SenderPoolHandle>,
        tenant_id: &str,
        dc_id: i32,
        doc_id: i64,
        access_hash: i64,
        file_reference: &[u8],
        offset: i64,
        limit: i32,
        priority: StreamPriority,
        account_idx: usize,
    ) -> Result<Bytes, String> {
        if offset < 0
            || limit <= 0
            || limit > MAX_CHUNK_SIZE_BYTES
            || offset.checked_add(limit as i64).is_none()
        {
            return Err(format!(
                "INVALID_CHUNK_BOUNDS: offset={offset}, limit={limit}"
            ));
        }

        let is_express = priority == StreamPriority::High;
        self.pacer
            .wait_for_slot_scoped(tenant_id, account_idx, limit as usize, is_express)
            .await;

        let _account_permit = self
            .get_account_semaphore(tenant_id, account_idx, priority)
            .await
            .acquire_owned()
            .await
            .map_err(|e| e.to_string())?;

        let _permit = if priority == StreamPriority::Bulk {
            Some(
                self.bulk_semaphore
                    .acquire()
                    .await
                    .map_err(|e| e.to_string())?,
            )
        } else {
            None
        };

        let req = tl::functions::upload::GetFile {
            precise: true,
            cdn_supported: false,
            location: tl::enums::InputFileLocation::InputDocumentFileLocation(
                tl::types::InputDocumentFileLocation {
                    id: doc_id,
                    access_hash,
                    file_reference: file_reference.to_vec(),
                    thumb_size: String::new(),
                },
            ),
            offset,
            limit,
        };

        let was_authed = self.is_dc_authed(tenant_id, account_idx, dc_id).await;
        if !was_authed {
            self.ensure_dc_authed(client, tenant_id, account_idx, dc_id)
                .await?;
        }

        let rpc_timeout_secs = if is_express { 10 } else { 20 };
        let t_get_file = std::time::Instant::now();
        let invoke_fut = client.invoke_in_dc(dc_id, &req);
        let invoke_res = match tokio::time::timeout(
            std::time::Duration::from_secs(rpc_timeout_secs),
            invoke_fut,
        )
        .await
        {
            Ok(r) => r,
            Err(_) => {
                tracing::warn!(
                        "DC {dc_id} GetFile timed out after {rpc_timeout_secs}s (tenant={tenant_id}, account={account_idx}, express={is_express})"
                    );
                if let Some(h) = pool_handle {
                    if self
                        .should_disconnect_dc(
                            tenant_id,
                            account_idx,
                            dc_id,
                            is_express,
                            DC_DISCONNECT_COOLDOWN,
                        )
                        .await
                    {
                        let sent = h.disconnect_from_dc(dc_id);
                        tracing::warn!(
                                "DC {dc_id} stale connection evicted after timeout (sent={sent}, tenant={tenant_id}, account={account_idx}, express={is_express})"
                            );
                    }
                }
                return Err(format!(
                    "MTProto GetFile timed out after {rpc_timeout_secs}s"
                ));
            }
        };

        let result = match invoke_res {
            Ok(file) => {
                if !was_authed {
                    tracing::info!(
                        "DC {dc_id} first GetFile ok in {}ms (tenant={tenant_id}, account={account_idx})",
                        t_get_file.elapsed().as_millis()
                    );
                }
                file
            }
            Err(e) => {
                let err_str = format!("{e:?}");
                if err_str.contains("AUTH_KEY_UNREGISTERED") {
                    self.clear_authed_dcs(Some(tenant_id), Some(account_idx))
                        .await;
                    if let Some(h) = pool_handle {
                        let _ = h.disconnect_from_dc(dc_id);
                    }
                    self.ensure_dc_authed(client, tenant_id, account_idx, dc_id)
                        .await?;
                    match tokio::time::timeout(
                        std::time::Duration::from_secs(rpc_timeout_secs),
                        client.invoke_in_dc(dc_id, &req),
                    )
                    .await
                    {
                        Ok(Ok(f)) => f,
                        Ok(Err(e2)) => {
                            return Err(format!("MTProto GetFile retry error: {e2:?}"));
                        }
                        Err(_) => {
                            if let Some(h) = pool_handle {
                                if self
                                    .should_disconnect_dc(
                                        tenant_id,
                                        account_idx,
                                        dc_id,
                                        is_express,
                                        DC_DISCONNECT_COOLDOWN,
                                    )
                                    .await
                                {
                                    let _ = h.disconnect_from_dc(dc_id);
                                }
                            }
                            return Err(format!(
                                "MTProto GetFile retry timed out after {rpc_timeout_secs}s"
                            ));
                        }
                    }
                } else if err_str.contains("FLOOD_WAIT") || err_str.contains("FLOOD_PREMIUM_WAIT") {
                    let wait_secs = Self::parse_flood_wait_secs(&err_str).unwrap_or(2);
                    self.pacer
                        .report_flood_wait_scoped(tenant_id, account_idx, wait_secs)
                        .await;
                    return Err(format!("FLOOD_WAIT_{wait_secs}: {err_str}"));
                } else if is_runner_dropped_error(&err_str) {
                    tracing::warn!(
                        "DC {dc_id} SenderPoolRunner dropped during GetFile (tenant={tenant_id}, account={account_idx}, express={is_express}): {err_str}"
                    );
                    return Err(format!("MTProto GetFile error: {err_str}"));
                } else {
                    return Err(format!("MTProto GetFile error: {e:?}"));
                }
            }
        };

        match result {
            tl::enums::upload::File::File(file) => Ok(Bytes::from(file.bytes)),
            tl::enums::upload::File::CdnRedirect(_) => {
                Err("CDN redirects not supported for this media".to_string())
            }
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub async fn fetch_chunk(
        &self,
        client: &Client,
        tenant_id: &str,
        dc_id: i32,
        doc_id: i64,
        access_hash: i64,
        file_reference: Vec<u8>,
        offset: i64,
        limit: i32,
        priority: StreamPriority,
        account_idx: usize,
    ) -> Result<Bytes, String> {
        self.fetch_chunk_with_handle(
            client,
            None,
            tenant_id,
            dc_id,
            doc_id,
            access_hash,
            file_reference,
            offset,
            limit,
            priority,
            account_idx,
        )
        .await
    }

    #[allow(clippy::too_many_arguments)]
    pub async fn fetch_chunk_with_handle(
        &self,
        client: &Client,
        pool_handle: Option<&SenderPoolHandle>,
        tenant_id: &str,
        dc_id: i32,
        doc_id: i64,
        access_hash: i64,
        file_reference: Vec<u8>,
        offset: i64,
        limit: i32,
        priority: StreamPriority,
        account_idx: usize,
    ) -> Result<Bytes, String> {
        if offset < 0
            || limit <= 0
            || limit > MAX_CHUNK_SIZE_BYTES
            || offset.checked_add(limit as i64).is_none()
        {
            return Err(format!(
                "INVALID_CHUNK_BOUNDS: offset={offset}, limit={limit}"
            ));
        }

        let key = ChunkKey {
            tenant_id: tenant_id.to_string(),
            dc_id,
            doc_id,
            offset,
            limit,
        };

        if let Some(cached) = self.cache.get(&key).await {
            return Ok(cached);
        }

        // scope singleflight dedup per lane so urgent seeks never inherit a bulk timeout
        let lane_tag = if matches!(priority, StreamPriority::High) {
            1usize
        } else {
            0usize
        };
        let sf_key: InFlightKey = (key.clone(), Some(lane_tag));

        let mut leader_guard: Option<InFlightGuard> = None;
        for _attempt in 0..3 {
            if let Some(cached) = self.cache.get(&key).await {
                return Ok(cached);
            }
            let maybe_rx = {
                let mut map = self.in_flight.lock().await;
                if let Some(existing) = map
                    .get(&sf_key)
                    .filter(|e| e.active.load(Ordering::Acquire))
                {
                    Some(existing.tx.subscribe())
                } else {
                    let (tx, _) = tokio::sync::broadcast::channel(1);
                    let active = Arc::new(AtomicBool::new(true));
                    map.insert(
                        sf_key.clone(),
                        InFlightEntry {
                            tx: tx.clone(),
                            active: Arc::clone(&active),
                        },
                    );
                    leader_guard = Some(InFlightGuard {
                        in_flight: Arc::clone(&self.in_flight),
                        key: sf_key.clone(),
                        tx,
                        active,
                        completed: false,
                    });
                    None
                }
            };

            if let Some(mut rx) = maybe_rx {
                match rx.recv().await {
                    Ok(Ok(bytes)) => return Ok(bytes),
                    Ok(Err(e)) if e == "INFLIGHT_CANCELLED" => continue,
                    Ok(Err(e)) => return Err(e),
                    Err(_) => continue,
                }
            } else {
                break;
            }
        }

        let mut guard = match leader_guard {
            Some(g) => g,
            None => return Err("INFLIGHT_DEDUP_CONTENTION: retries exhausted".to_string()),
        };

        // cap at 512 KiB because grammers-mtproto 0.11 panics on 1 MiB MessageContainer frames
        let max_sub_chunk = 512 * 1024;
        let fetch_res: Result<Bytes, String> = async {
            let result = if limit <= max_sub_chunk {
                self.fetch_single_subchunk(
                    client,
                    pool_handle,
                    tenant_id,
                    dc_id,
                    doc_id,
                    access_hash,
                    &file_reference,
                    offset,
                    limit,
                    priority,
                    account_idx,
                )
                .await?
            } else {
                let mut sub_tasks = Vec::new();
                let mut sub_limits = Vec::new();
                let mut cur_offset = offset;
                let mut remaining = limit;
                while remaining > 0 {
                    let cur_limit = remaining.min(max_sub_chunk);
                    sub_limits.push(cur_limit);
                    sub_tasks.push(self.fetch_single_subchunk(
                        client,
                        pool_handle,
                        tenant_id,
                        dc_id,
                        doc_id,
                        access_hash,
                        &file_reference,
                        cur_offset,
                        cur_limit,
                        priority,
                        account_idx,
                    ));
                    cur_offset += cur_limit as i64;
                    remaining -= cur_limit;
                }
                let sub_results = futures::future::try_join_all(sub_tasks).await?;
                let total_parts = sub_results.len();
                let mut combined = bytes::BytesMut::with_capacity(limit as usize);
                for (idx, sub) in sub_results.into_iter().enumerate() {
                    if idx + 1 < total_parts && sub.len() < sub_limits[idx] as usize {
                        return Err(format!(
                            "INCOMPLETE_SUBCHUNK: expected {} bytes at part {}, got {}",
                            sub_limits[idx],
                            idx,
                            sub.len()
                        ));
                    }
                    combined.extend_from_slice(&sub);
                }
                combined.freeze()
            };

            if result.is_empty() {
                return Err("EMPTY_CHUNK_READ: MTProto returned 0 bytes".to_string());
            }

            self.pacer
                .report_success_scoped(tenant_id, account_idx, result.len())
                .await;
            self.cache.insert(key, result.clone()).await;
            Ok(result)
        }
        .await;

        {
            let mut map = self.in_flight.lock().await;
            if let Some(cur) = map.get(&sf_key) {
                if Arc::ptr_eq(&cur.active, &guard.active) {
                    map.remove(&sf_key);
                }
            }
        }
        guard.active.store(false, Ordering::Release);
        guard.completed = true;
        let _ = guard.tx.send(fetch_res.clone());
        fetch_res
    }

    #[allow(clippy::too_many_arguments)]
    pub async fn prewarm_header_and_tail(
        &self,
        client: &Client,
        tenant_id: &str,
        dc_id: i32,
        doc_id: i64,
        access_hash: i64,
        file_reference: Vec<u8>,
        file_size: i64,
        account_idx: usize,
        priority: StreamPriority,
    ) {
        if file_size <= 0 {
            return;
        }
        let chunk_size = 512 * 1024;
        let c1 = client.clone();
        let ref1 = file_reference.clone();
        let t1 = tenant_id.to_string();
        let s = self.clone_ref();

        tokio::spawn(async move {
            let _ = s
                .fetch_chunk(
                    &c1,
                    &t1,
                    dc_id,
                    doc_id,
                    access_hash,
                    ref1,
                    0,
                    chunk_size,
                    priority,
                    account_idx,
                )
                .await;
        });

        if file_size > chunk_size as i64 {
            let raw_tail = (file_size - chunk_size as i64).max(0);
            let tail_offset = raw_tail - (raw_tail % 4096);
            let c2 = client.clone();
            let ref2 = file_reference;
            let t2 = tenant_id.to_string();
            let s2 = self.clone_ref();

            tokio::spawn(async move {
                let _ = s2
                    .fetch_chunk(
                        &c2,
                        &t2,
                        dc_id,
                        doc_id,
                        access_hash,
                        ref2,
                        tail_offset,
                        chunk_size,
                        priority,
                        account_idx,
                    )
                    .await;
            });
        }
    }

    pub async fn register_session_generation(
        &self,
        tenant_id: &str,
        session_id: &str,
        generation: u64,
    ) -> Option<Arc<tokio::sync::Notify>> {
        let key = (tenant_id.to_string(), session_id.to_string());
        {
            let map = self.session_generations.read().await;
            if let Some((cur_gen, notify)) = map.get(&key) {
                if generation < *cur_gen {
                    return None;
                }
                if generation == *cur_gen {
                    return Some(Arc::clone(notify));
                }
            }
        }
        let mut map = self.session_generations.write().await;
        if map.len() > 512 && !map.contains_key(&key) {
            map.retain(|_, (_, n)| Arc::strong_count(n) > 1);
        }
        if let Some((cur_gen, old_notify)) = map.get(&key) {
            if generation < *cur_gen {
                return None;
            }
            if generation == *cur_gen {
                return Some(Arc::clone(old_notify));
            }
            old_notify.notify_waiters();
        }
        let fresh_notify = Arc::new(tokio::sync::Notify::new());
        map.insert(key, (generation, Arc::clone(&fresh_notify)));
        Some(fresh_notify)
    }

    pub async fn cancel_session_before(
        &self,
        tenant_id: &str,
        session_id: &str,
        min_generation: u64,
    ) {
        let key = (tenant_id.to_string(), session_id.to_string());
        let mut map = self.session_generations.write().await;
        if let Some((cur_gen, old_notify)) = map.get(&key) {
            if min_generation <= *cur_gen {
                return;
            }
            old_notify.notify_waiters();
        }
        map.insert(key, (min_generation, Arc::new(tokio::sync::Notify::new())));
    }

    pub async fn is_session_generation_obsolete(
        &self,
        tenant_id: &str,
        session_id: &str,
        generation: u64,
    ) -> bool {
        let key = (tenant_id.to_string(), session_id.to_string());
        let map = self.session_generations.read().await;
        matches!(map.get(&key), Some((cur_gen, _)) if generation < *cur_gen)
    }

    fn clone_ref(&self) -> Self {
        Self {
            cache: Arc::clone(&self.cache),
            bulk_semaphore: Arc::clone(&self.bulk_semaphore),
            per_account_limit: self.per_account_limit,
            account_semaphores: Arc::clone(&self.account_semaphores),
            express_semaphores: Arc::clone(&self.express_semaphores),
            pacer: Arc::clone(&self.pacer),
            authed_dcs: Arc::clone(&self.authed_dcs),
            dc_auth_states: Arc::clone(&self.dc_auth_states),
            dc_disconnect_cooldowns: Arc::clone(&self.dc_disconnect_cooldowns),
            in_flight: Arc::clone(&self.in_flight),
            session_generations: Arc::clone(&self.session_generations),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn test_chunk_ring_cache_512kb_paging_and_subslice() {
        let cache = ChunkRingCache::new(16);
        let one_mb = 1024 * 1024usize;
        let half_mb = 512 * 1024usize;
        let mut payload = vec![0u8; one_mb];
        for (idx, b) in payload.iter_mut().enumerate() {
            *b = (idx / half_mb) as u8 + 1;
        }
        let full_key = ChunkKey {
            tenant_id: "default".to_string(),
            dc_id: 5,
            doc_id: 42,
            offset: 0,
            limit: one_mb as i32,
        };
        cache.insert(full_key.clone(), Bytes::from(payload)).await;

        let reassembled = cache
            .get(&full_key)
            .await
            .expect("1MB should reassemble from two 512KB pages");
        assert_eq!(reassembled.len(), one_mb);
        assert_eq!(reassembled[0], 1);
        assert_eq!(reassembled[half_mb], 2);

        let sub_key = ChunkKey {
            tenant_id: "default".to_string(),
            dc_id: 5,
            doc_id: 42,
            offset: half_mb as i64 + 4096,
            limit: 65536,
        };
        let sub = cache
            .get(&sub_key)
            .await
            .expect("64KB probe inside page 1 must hit cache");
        assert_eq!(sub.len(), 65536);
        assert!(sub.iter().all(|&b| b == 2));
    }

    #[tokio::test]
    async fn test_session_generation_cancellation_notifies_and_rejects_stale() {
        let pacer = Arc::new(AntiBanPacer::new(10.0, 20.0));
        let engine = StreamEngine::new(pacer, 8);
        let notify_gen1 = engine
            .register_session_generation("default", "sess_a", 1)
            .await
            .expect("gen 1 must register");
        let notified = notify_gen1.notified();
        tokio::pin!(notified);

        let _notify_gen2 = engine
            .register_session_generation("default", "sess_a", 2)
            .await
            .expect("gen 2 must register");
        notified.await;
        assert!(
            engine
                .is_session_generation_obsolete("default", "sess_a", 1)
                .await
        );
        assert!(engine
            .register_session_generation("default", "sess_a", 1)
            .await
            .is_none());

        engine.cancel_session_before("default", "sess_a", 3).await;
        assert!(
            engine
                .is_session_generation_obsolete("default", "sess_a", 2)
                .await
        );
    }

    #[tokio::test]
    async fn test_dc_auth_singleflight_10_concurrent_cancel_first() {
        use std::sync::atomic::AtomicUsize;
        let pacer = Arc::new(AntiBanPacer::new(10.0, 20.0));
        let engine = Arc::new(StreamEngine::new(pacer, 8));
        let handshakes = Arc::new(AtomicUsize::new(0));

        let mut handles = Vec::new();
        for i in 0..10 {
            let eng = Arc::clone(&engine);
            let hs = Arc::clone(&handshakes);
            handles.push(tokio::spawn(async move {
                let fut = eng.ensure_dc_authed_with("default", 0, 1, move || {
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
        assert!(engine.is_dc_authed("default", 0, 1).await);
    }

    #[tokio::test]
    async fn test_dc_auth_cancel_mid_handshake_reuses_completed_auth() {
        use std::sync::atomic::AtomicUsize;
        let pacer = Arc::new(AntiBanPacer::new(10.0, 20.0));
        let engine = Arc::new(StreamEngine::new(pacer, 8));
        let handshakes = Arc::new(AtomicUsize::new(0));

        let hs1 = Arc::clone(&handshakes);
        let first = tokio::time::timeout(
            std::time::Duration::from_millis(40),
            engine.ensure_dc_authed_with("default", 0, 1, move || async move {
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
        assert!(engine.is_dc_authed("default", 0, 1).await);

        let hs2 = Arc::clone(&handshakes);
        engine
            .ensure_dc_authed_with("default", 0, 1, move || async move {
                hs2.fetch_add(1, Ordering::SeqCst);
                Ok(())
            })
            .await
            .expect("second request must succeed using cached auth");
        assert_eq!(handshakes.load(Ordering::SeqCst), 1);
    }

    #[tokio::test]
    async fn test_dc_auth_failure_backoff_and_flood_wait() {
        let pacer = Arc::new(AntiBanPacer::new(10.0, 20.0));
        let engine = StreamEngine::new(pacer, 8);

        let r1 = engine
            .ensure_dc_authed_with("default", 0, 1, || async {
                Err("FLOOD_WAIT_5: FloodWait(Some(5))".to_string())
            })
            .await;
        assert!(r1.is_err());
        assert!(!engine.is_dc_authed("default", 0, 1).await);

        let r2 = engine
            .ensure_dc_authed_with("default", 0, 1, || async {
                panic!("handshake must not run during backoff");
            })
            .await;
        assert!(r2.unwrap_err().contains("auth in backoff"));
    }

    #[tokio::test]
    async fn test_dc_disconnect_cooldown_debounces_burst_timeouts() {
        let pacer = Arc::new(AntiBanPacer::new(10.0, 20.0));
        let engine = StreamEngine::new(pacer, 8);
        let cd = std::time::Duration::from_millis(120);

        assert!(engine.should_disconnect_dc("default", 0, 1, true, cd).await);
        assert!(!engine.should_disconnect_dc("default", 0, 1, true, cd).await);
        assert!(
            engine
                .should_disconnect_dc("default", 0, 1, false, cd)
                .await
        );
        assert!(engine.should_disconnect_dc("default", 0, 4, true, cd).await);

        tokio::time::sleep(std::time::Duration::from_millis(140)).await;
        assert!(engine.should_disconnect_dc("default", 0, 1, true, cd).await);
    }

    #[test]
    fn test_is_runner_dropped_error_matches_grammers_variants() {
        assert!(is_runner_dropped_error(
            r#"Dropped("SenderPoolRunner was dropped during retry at send")"#
        ));
        assert!(is_runner_dropped_error(
            r#"Dropped("SenderPoolRunner was dropped at send")"#
        ));
        // matches upstream grammers-mtsender typo ("SenderPooLRunner")
        assert!(is_runner_dropped_error(
            r#"Dropped("SenderPooLRunner was dropped during retry during receive")"#
        ));
        assert!(!is_runner_dropped_error(
            "MTProto GetFile timed out after 10s"
        ));
    }
}
