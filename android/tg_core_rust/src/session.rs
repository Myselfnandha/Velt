use aes_gcm::aead::{Aead, KeyInit, Payload};
use aes_gcm::{Aes256Gcm, Nonce};
use grammers_client::client::{LoginToken, PasswordToken};
use grammers_client::Client;
use grammers_mtsender::{ConnectionParams, NoRetries, SenderPool, SenderPoolHandle};
use grammers_session::types::{
    ChannelState, DcOption, PeerId, PeerInfo, PeerRef, UpdateState, UpdatesState,
};
use grammers_session::{BoxFuture, Session};
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};
use std::fmt;
use std::net::{Ipv4Addr, Ipv6Addr, SocketAddrV4, SocketAddrV6};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use tokio::sync::RwLock;
use tokio::task::AbortHandle;

use crate::safety::{APP_VERSION, DEVICE_MODEL, LANG_CODE, SYSTEM_VERSION};

pub const MAX_SLOTS: usize = 4;
pub const BULK_LANES_PER_SLOT: usize = 3;
pub const RUNNER_RECOVERY_BASE_BACKOFF: std::time::Duration = std::time::Duration::from_secs(1);
pub const RUNNER_RECOVERY_MAX_BACKOFF: std::time::Duration = std::time::Duration::from_secs(30);
pub const RUNNER_RECOVERY_MAX_RESTARTS: u32 = 5;
pub const RUNNER_RECOVERY_WINDOW: std::time::Duration = std::time::Duration::from_secs(300);
const SESSION_DIALOG_SCAN_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(20);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RecoveryDecision {
    Proceed,
    AlreadyInFlight,
    Backoff,
    StormCapped,
}

#[derive(Debug, Default)]
pub struct LaneRecoveryState {
    pub consecutive_failures: u32,
    pub window_started_at: Option<std::time::Instant>,
    pub next_retry_at: Option<std::time::Instant>,
    pub in_flight: bool,
}

pub fn compute_recovery_backoff(attempt: u32, jitter_frac: f64) -> std::time::Duration {
    let shift = attempt.min(5);
    let base_secs = (RUNNER_RECOVERY_BASE_BACKOFF.as_secs_f64() * (1u64 << shift) as f64)
        .min(RUNNER_RECOVERY_MAX_BACKOFF.as_secs_f64());
    let clamped_jitter = jitter_frac.clamp(0.0, 1.0);
    let jitter_secs = base_secs * 0.25 * clamped_jitter;
    let total_secs = (base_secs + jitter_secs).min(RUNNER_RECOVERY_MAX_BACKOFF.as_secs_f64());
    std::time::Duration::from_secs_f64(total_secs)
}

fn random_jitter_frac() -> f64 {
    let mut buf = [0u8; 4];
    if getrandom::fill(&mut buf).is_ok() {
        (u32::from_le_bytes(buf) as f64) / (u32::MAX as f64)
    } else {
        0.5
    }
}

impl LaneRecoveryState {
    pub fn try_begin(&mut self, now: std::time::Instant) -> RecoveryDecision {
        if let Some(started) = self.window_started_at {
            if now.duration_since(started) >= RUNNER_RECOVERY_WINDOW {
                self.consecutive_failures = 0;
                self.window_started_at = None;
                self.next_retry_at = None;
            }
        }
        if self.in_flight {
            return RecoveryDecision::AlreadyInFlight;
        }
        if self.consecutive_failures >= RUNNER_RECOVERY_MAX_RESTARTS {
            return RecoveryDecision::StormCapped;
        }
        if self.next_retry_at.is_some_and(|t| now < t) {
            return RecoveryDecision::Backoff;
        }
        self.in_flight = true;
        if self.window_started_at.is_none() {
            self.window_started_at = Some(now);
        }
        RecoveryDecision::Proceed
    }

    pub fn finish(&mut self, now: std::time::Instant, jitter_frac: f64) {
        self.in_flight = false;
        self.consecutive_failures = self.consecutive_failures.saturating_add(1);
        let backoff =
            compute_recovery_backoff(self.consecutive_failures.saturating_sub(1), jitter_frac);
        self.next_retry_at = Some(now + backoff);
    }
}

const DEFAULT_DC: i32 = 2;
const SESSION_MAGIC: &[u8; 4] = b"TGS1";
const SESSION_NONCE_LEN: usize = 12;
const SESSION_TAG_LEN: usize = 16;
const SESSION_AAD: &[u8] = b"tg-core-session-v1";

/// Overwrites sensitive byte slices in place to resist dead-store elimination.
pub(crate) fn zeroize_bytes(buf: &mut [u8]) {
    for byte in buf.iter_mut() {
        unsafe {
            std::ptr::write_volatile(byte, 0);
        }
    }
    std::sync::atomic::compiler_fence(Ordering::SeqCst);
}

/// Overwrites a UTF-8 string's buffer with zeroes before clearing it.
pub(crate) fn zeroize_string(s: &mut String) {
    unsafe {
        zeroize_bytes(s.as_bytes_mut());
    }
    s.clear();
}

/// 256-bit AES-GCM key for encrypting Telegram session files at rest.
pub struct SessionKey {
    bytes: [u8; 32],
}

impl SessionKey {
    /// Stores a 256-bit key and wipes the caller's stack copy.
    pub fn new(mut bytes: [u8; 32]) -> Self {
        let key = Self { bytes };
        zeroize_bytes(&mut bytes);
        key
    }

    fn cipher(&self) -> Result<Aes256Gcm, String> {
        Aes256Gcm::new_from_slice(&self.bytes).map_err(|e| format!("invalid AES-256-GCM key: {e}"))
    }
}

impl Drop for SessionKey {
    fn drop(&mut self) {
        zeroize_bytes(&mut self.bytes);
    }
}

const fn ipv4(a: u8, b: u8, c: u8, d: u8) -> SocketAddrV4 {
    SocketAddrV4::new(Ipv4Addr::new(a, b, c, d), 443)
}

#[allow(clippy::too_many_arguments)]
const fn ipv6(a: u16, b: u16, c: u16, d: u16, e: u16, f: u16, g: u16, h: u16) -> SocketAddrV6 {
    SocketAddrV6::new(Ipv6Addr::new(a, b, c, d, e, f, g, h), 443, 0, 0)
}

fn known_dc_options() -> [DcOption; 5] {
    [
        DcOption {
            id: 1,
            ipv4: ipv4(149, 154, 175, 53),
            ipv6: ipv6(0x2001, 0xb28, 0xf23d, 0xf001, 0, 0, 0, 0xa),
            auth_key: None,
        },
        DcOption {
            id: 2,
            ipv4: ipv4(149, 154, 167, 41),
            ipv6: ipv6(0x2001, 0x67c, 0x4e8, 0xf002, 0, 0, 0, 0xa),
            auth_key: None,
        },
        DcOption {
            id: 3,
            ipv4: ipv4(149, 154, 175, 100),
            ipv6: ipv6(0x2001, 0xb28, 0xf23d, 0xf003, 0, 0, 0, 0xa),
            auth_key: None,
        },
        DcOption {
            id: 4,
            ipv4: ipv4(149, 154, 167, 92),
            ipv6: ipv6(0x2001, 0x67c, 0x4e8, 0xf004, 0, 0, 0, 0xa),
            auth_key: None,
        },
        DcOption {
            id: 5,
            ipv4: ipv4(91, 108, 56, 104),
            ipv6: ipv6(0x2001, 0xb28, 0xf23f, 0xf005, 0, 0, 0, 0xa),
            auth_key: None,
        },
    ]
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SerializedSession {
    pub version: u32,
    pub home_dc: i32,
    pub dc_options: Vec<DcOption>,
    pub peer_infos: Vec<PeerInfo>,
    pub updates_state: UpdatesState,
}

impl Default for SerializedSession {
    fn default() -> Self {
        Self {
            version: 1,
            home_dc: DEFAULT_DC,
            dc_options: known_dc_options().to_vec(),
            peer_infos: Vec::new(),
            updates_state: UpdatesState::default(),
        }
    }
}

#[derive(Clone)]
struct SessionState {
    home_dc: i32,
    dc_options: HashMap<i32, DcOption>,
    peer_infos: HashMap<PeerId, PeerInfo>,
    updates_state: UpdatesState,
}

impl SessionState {
    fn from_serialized(s: SerializedSession) -> Self {
        let mut dc_options: HashMap<i32, DcOption> = known_dc_options()
            .into_iter()
            .map(|dc| (dc.id, dc))
            .collect();
        for dc in s.dc_options {
            dc_options.insert(dc.id, dc);
        }
        let mut peer_infos = HashMap::new();
        for peer in s.peer_infos {
            peer_infos.insert(peer.id(), peer);
        }
        Self {
            home_dc: if s.home_dc > 0 { s.home_dc } else { DEFAULT_DC },
            dc_options,
            peer_infos,
            updates_state: s.updates_state,
        }
    }

    fn to_serialized(&self) -> SerializedSession {
        let mut dc_options: Vec<DcOption> = self.dc_options.values().cloned().collect();
        dc_options.sort_by_key(|dc| dc.id);
        let peer_infos: Vec<PeerInfo> = self.peer_infos.values().cloned().collect();
        SerializedSession {
            version: 1,
            home_dc: self.home_dc,
            dc_options,
            peer_infos,
            updates_state: self.updates_state.clone(),
        }
    }
}

#[derive(Debug)]
pub enum FileSessionError {
    Poisoned,
    Io(String),
}

impl std::error::Error for FileSessionError {}

impl fmt::Display for FileSessionError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            FileSessionError::Poisoned => write!(f, "session lock poisoned"),
            FileSessionError::Io(e) => write!(f, "session persistence error: {e}"),
        }
    }
}

static TMP_SEQ: AtomicU64 = AtomicU64::new(1);

pub struct FileSession {
    path: Option<PathBuf>,
    key: Option<Arc<SessionKey>>,
    persist_enabled: std::sync::atomic::AtomicBool,
    state: Mutex<SessionState>,
    persist_lock: tokio::sync::Mutex<()>,
}

impl FileSession {
    pub fn open_or_create(path: PathBuf, key: Arc<SessionKey>) -> Result<Self, FileSessionError> {
        let state = if path.exists() {
            let mut raw = std::fs::read(&path)
                .map_err(|e| FileSessionError::Io(format!("read {path:?}: {e}")))?;

            let parsed = if raw.starts_with(SESSION_MAGIC) {
                let mut plaintext = decrypt_session_bytes(&raw, &key).map_err(|e| {
                    zeroize_bytes(&mut raw);
                    FileSessionError::Io(format!("decrypt {path:?}: {e}"))
                })?;
                zeroize_bytes(&mut raw);
                let decoded = serde_json::from_slice::<SerializedSession>(&plaintext);
                zeroize_bytes(&mut plaintext);
                decoded
                    .map_err(|e| FileSessionError::Io(format!("decode decrypted {path:?}: {e}")))?
            } else if raw.starts_with(b"{") {
                let decoded = serde_json::from_slice::<SerializedSession>(&raw);
                zeroize_bytes(&mut raw);
                let legacy = decoded
                    .map_err(|e| FileSessionError::Io(format!("decode legacy {path:?}: {e}")))?;
                write_encrypted_session_atomic(&path, &legacy, &key)
                    .map_err(|e| FileSessionError::Io(format!("migrate legacy {path:?}: {e}")))?;
                legacy
            } else {
                zeroize_bytes(&mut raw);
                return Err(FileSessionError::Io(format!(
                    "unrecognized session format in {path:?}"
                )));
            };

            SessionState::from_serialized(parsed)
        } else {
            SessionState::from_serialized(SerializedSession::default())
        };

        Ok(Self {
            path: Some(path),
            key: Some(key),
            persist_enabled: std::sync::atomic::AtomicBool::new(true),
            state: Mutex::new(state),
            persist_lock: tokio::sync::Mutex::new(()),
        })
    }

    pub fn new_staged(target_path: PathBuf, key: Arc<SessionKey>) -> Self {
        Self {
            path: Some(target_path),
            key: Some(key),
            persist_enabled: std::sync::atomic::AtomicBool::new(false),
            state: Mutex::new(SessionState::from_serialized(SerializedSession::default())),
            persist_lock: tokio::sync::Mutex::new(()),
        }
    }

    pub fn enable_and_save(&self) -> Result<(), FileSessionError> {
        self.persist_enabled.store(true, Ordering::Release);
        self.save_to_disk()
    }

    pub async fn enable_and_save_async(&self) -> Result<(), FileSessionError> {
        self.persist_enabled.store(true, Ordering::Release);
        self.save_to_disk_async().await
    }

    pub fn has_home_auth_key(&self) -> bool {
        let Ok(guard) = self.state.lock() else {
            return false;
        };
        guard
            .dc_options
            .get(&guard.home_dc)
            .and_then(|d| d.auth_key)
            .is_some()
    }

    pub fn save_to_disk(&self) -> Result<(), FileSessionError> {
        if !self.persist_enabled.load(Ordering::Acquire) {
            return Ok(());
        }
        let Some(ref path) = self.path else {
            return Ok(());
        };
        let Some(ref key) = self.key else {
            return Err(FileSessionError::Io(
                "missing session encryption key".to_string(),
            ));
        };
        let _persist_guard = self.persist_lock.blocking_lock();
        let snapshot = {
            let guard = self.state.lock().map_err(|_| FileSessionError::Poisoned)?;
            guard.to_serialized()
        };
        write_encrypted_session_atomic(path, &snapshot, key).map_err(FileSessionError::Io)
    }

    pub async fn save_to_disk_async(&self) -> Result<(), FileSessionError> {
        if !self.persist_enabled.load(Ordering::Acquire) {
            return Ok(());
        }
        let Some(path) = self.path.clone() else {
            return Ok(());
        };
        let Some(key) = self.key.clone() else {
            return Err(FileSessionError::Io(
                "missing session encryption key".to_string(),
            ));
        };
        let _persist_guard = self.persist_lock.lock().await;
        let snapshot = {
            let guard = self.state.lock().map_err(|_| FileSessionError::Poisoned)?;
            guard.to_serialized()
        };
        tokio::task::spawn_blocking(move || write_encrypted_session_atomic(&path, &snapshot, &key))
            .await
            .map_err(|e| FileSessionError::Io(format!("session save task failed: {e}")))?
            .map_err(FileSessionError::Io)
    }

    pub fn encode_json(&self) -> Result<Vec<u8>, FileSessionError> {
        let guard = self.state.lock().map_err(|_| FileSessionError::Poisoned)?;
        serde_json::to_vec(&guard.to_serialized())
            .map_err(|e| FileSessionError::Io(format!("serialize session: {e}")))
    }

    pub fn decode_json(bytes: &[u8], path: Option<PathBuf>) -> Result<Self, FileSessionError> {
        let parsed: SerializedSession = serde_json::from_slice(bytes)
            .map_err(|e| FileSessionError::Io(format!("decode session: {e}")))?;
        Ok(Self {
            path,
            key: None,
            persist_enabled: std::sync::atomic::AtomicBool::new(false),
            state: Mutex::new(SessionState::from_serialized(parsed)),
            persist_lock: tokio::sync::Mutex::new(()),
        })
    }
}

fn encrypt_session_bytes(plaintext: &[u8], key: &SessionKey) -> Result<Vec<u8>, String> {
    let mut nonce_bytes = [0u8; SESSION_NONCE_LEN];
    getrandom::fill(&mut nonce_bytes).map_err(|e| format!("generate session nonce: {e}"))?;
    let cipher = key.cipher()?;
    let nonce = Nonce::from_slice(&nonce_bytes);
    let ciphertext = cipher
        .encrypt(
            nonce,
            Payload {
                msg: plaintext,
                aad: SESSION_AAD,
            },
        )
        .map_err(|_| "encrypt session payload failed".to_string())?;

    let mut out = Vec::with_capacity(SESSION_MAGIC.len() + SESSION_NONCE_LEN + ciphertext.len());
    out.extend_from_slice(SESSION_MAGIC);
    out.extend_from_slice(&nonce_bytes);
    out.extend_from_slice(&ciphertext);
    Ok(out)
}

fn decrypt_session_bytes(envelope: &[u8], key: &SessionKey) -> Result<Vec<u8>, String> {
    let min_len = SESSION_MAGIC.len() + SESSION_NONCE_LEN + SESSION_TAG_LEN;
    if envelope.len() < min_len || !envelope.starts_with(SESSION_MAGIC) {
        return Err("malformed TGS1 session envelope".to_string());
    }
    let nonce_start = SESSION_MAGIC.len();
    let ct_start = nonce_start + SESSION_NONCE_LEN;
    let nonce = Nonce::from_slice(&envelope[nonce_start..ct_start]);
    let ciphertext = &envelope[ct_start..];
    let cipher = key.cipher()?;
    cipher
        .decrypt(
            nonce,
            Payload {
                msg: ciphertext,
                aad: SESSION_AAD,
            },
        )
        .map_err(|_| "session decryption/authentication failed".to_string())
}

fn write_encrypted_session_atomic(
    path: &Path,
    snapshot: &SerializedSession,
    key: &SessionKey,
) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent)
            .map_err(|e| format!("create session dir {parent:?}: {e}"))?;
    }
    let mut json = serde_json::to_vec(snapshot).map_err(|e| format!("serialize session: {e}"))?;
    let enc_res = encrypt_session_bytes(&json, key);
    zeroize_bytes(&mut json);
    let envelope = enc_res?;

    let seq = TMP_SEQ.fetch_add(1, Ordering::Relaxed);
    let tmp_name = format!(
        "{}.tmp.{seq}",
        path.file_name()
            .and_then(|n| n.to_str())
            .unwrap_or("session.json")
    );
    let tmp_path = path.with_file_name(tmp_name);

    let write_res = (|| -> Result<(), std::io::Error> {
        use std::io::Write;
        #[cfg(unix)]
        let mut file = {
            use std::os::unix::fs::OpenOptionsExt;
            std::fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .mode(0o600)
                .open(&tmp_path)?
        };
        #[cfg(not(unix))]
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&tmp_path)?;
        file.write_all(&envelope)?;
        file.sync_all()?;
        Ok(())
    })();

    if let Err(e) = write_res {
        let _ = std::fs::remove_file(&tmp_path);
        return Err(format!("write temp session {tmp_path:?}: {e}"));
    }

    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if let Err(e) = std::fs::set_permissions(&tmp_path, std::fs::Permissions::from_mode(0o600))
        {
            let _ = std::fs::remove_file(&tmp_path);
            return Err(format!("chmod temp session {tmp_path:?}: {e}"));
        }
    }

    std::fs::rename(&tmp_path, path).map_err(|e| {
        let _ = std::fs::remove_file(&tmp_path);
        format!("rename temp session to {path:?}: {e}")
    })?;
    Ok(())
}

impl Session for FileSession {
    type Error = FileSessionError;

    fn home_dc_id(&self) -> Result<i32, FileSessionError> {
        Ok(self
            .state
            .lock()
            .map_err(|_| FileSessionError::Poisoned)?
            .home_dc)
    }

    fn set_home_dc_id(&self, dc_id: i32) -> BoxFuture<'_, Result<(), FileSessionError>> {
        Box::pin(async move {
            {
                let mut guard = self.state.lock().map_err(|_| FileSessionError::Poisoned)?;
                guard.home_dc = dc_id;
            }
            self.save_to_disk_async().await
        })
    }

    fn dc_option(&self, dc_id: i32) -> Result<Option<DcOption>, FileSessionError> {
        let guard = self.state.lock().map_err(|_| FileSessionError::Poisoned)?;
        Ok(guard
            .dc_options
            .get(&dc_id)
            .cloned()
            .or_else(|| known_dc_options().into_iter().find(|opt| opt.id == dc_id)))
    }

    fn set_dc_option(&self, dc_option: &DcOption) -> BoxFuture<'_, Result<(), FileSessionError>> {
        let dc_option = dc_option.clone();
        Box::pin(async move {
            {
                let mut guard = self.state.lock().map_err(|_| FileSessionError::Poisoned)?;
                guard.dc_options.insert(dc_option.id, dc_option);
            }
            self.save_to_disk_async().await
        })
    }

    fn peer(&self, peer: PeerId) -> BoxFuture<'_, Result<Option<PeerInfo>, FileSessionError>> {
        Box::pin(async move {
            let guard = self.state.lock().map_err(|_| FileSessionError::Poisoned)?;
            if peer.bot_api_dialog_id().is_none() {
                return Ok(guard
                    .peer_infos
                    .values()
                    .find(|p| {
                        matches!(
                            p,
                            PeerInfo::User {
                                is_self: Some(true),
                                ..
                            }
                        )
                    })
                    .cloned());
            }
            Ok(guard.peer_infos.get(&peer).cloned())
        })
    }

    fn cache_peer(&self, peer: PeerInfo) -> BoxFuture<'_, Result<(), FileSessionError>> {
        Box::pin(async move {
            let changed = {
                let mut guard = self.state.lock().map_err(|_| FileSessionError::Poisoned)?;
                let id = peer.id();
                match guard.peer_infos.get_mut(&id) {
                    Some(existing) => {
                        let before = serde_json::to_vec(existing).ok();
                        existing.extend_info(&peer);
                        let after = serde_json::to_vec(existing).ok();
                        before != after
                    }
                    None => {
                        guard.peer_infos.insert(id, peer);
                        true
                    }
                }
            };
            if changed {
                self.save_to_disk_async().await?;
            }
            Ok(())
        })
    }

    fn cache_peers(&self, peers: Vec<PeerInfo>) -> BoxFuture<'_, Result<(), FileSessionError>> {
        Box::pin(async move {
            if peers.is_empty() {
                return Ok(());
            }
            let changed = {
                let mut guard = self.state.lock().map_err(|_| FileSessionError::Poisoned)?;
                let mut any_changed = false;
                for peer in peers {
                    let id = peer.id();
                    match guard.peer_infos.get_mut(&id) {
                        Some(existing) => {
                            let before = serde_json::to_vec(existing).ok();
                            existing.extend_info(&peer);
                            let after = serde_json::to_vec(existing).ok();
                            if before != after {
                                any_changed = true;
                            }
                        }
                        None => {
                            guard.peer_infos.insert(id, peer);
                            any_changed = true;
                        }
                    }
                }
                any_changed
            };
            if changed {
                self.save_to_disk_async().await?;
            }
            Ok(())
        })
    }

    fn updates_state(&self) -> BoxFuture<'_, Result<UpdatesState, FileSessionError>> {
        Box::pin(async move {
            let guard = self.state.lock().map_err(|_| FileSessionError::Poisoned)?;
            Ok(guard.updates_state.clone())
        })
    }

    fn set_update_state(&self, update: UpdateState) -> BoxFuture<'_, Result<(), FileSessionError>> {
        Box::pin(async move {
            let changed = {
                let mut guard = self.state.lock().map_err(|_| FileSessionError::Poisoned)?;
                match update {
                    UpdateState::All(updates_state) => {
                        let c = guard.updates_state != updates_state;
                        guard.updates_state = updates_state;
                        c
                    }
                    UpdateState::Primary { pts, date, seq } => {
                        let c = guard.updates_state.pts != pts
                            || guard.updates_state.date != date
                            || guard.updates_state.seq != seq;
                        guard.updates_state.pts = pts;
                        guard.updates_state.date = date;
                        guard.updates_state.seq = seq;
                        c
                    }
                    UpdateState::Secondary { qts } => {
                        let c = guard.updates_state.qts != qts;
                        guard.updates_state.qts = qts;
                        c
                    }
                    UpdateState::Channel { id, pts } => {
                        let already_same = guard
                            .updates_state
                            .channels
                            .iter()
                            .any(|c| c.id == id && c.pts == pts);
                        if !already_same {
                            guard.updates_state.channels.retain(|c| c.id != id);
                            guard.updates_state.channels.push(ChannelState { id, pts });
                        }
                        !already_same
                    }
                }
            };
            if changed {
                self.save_to_disk_async().await?;
            }
            Ok(())
        })
    }
}

pub fn session_file_path(files_dir: &Path, slot: usize) -> PathBuf {
    files_dir.join("sessions").join(format!("slot_{slot}.json"))
}

pub fn cleanup_stale_session_tmp_files(files_dir: &Path) -> usize {
    let sessions_dir = files_dir.join("sessions");
    let Ok(entries) = std::fs::read_dir(&sessions_dir) else {
        return 0;
    };
    let mut removed = 0usize;
    for entry in entries.flatten() {
        let path = entry.path();
        if !path.is_file() {
            continue;
        }
        let Some(name) = path.file_name().and_then(|n| n.to_str()) else {
            continue;
        };
        if name.starts_with("slot_")
            && name.contains(".json.tmp.")
            && std::fs::remove_file(&path).is_ok()
        {
            removed += 1;
        }
    }
    removed
}

pub fn has_saved_session_file(files_dir: &Path, slot: usize, key: &Arc<SessionKey>) -> bool {
    let p = session_file_path(files_dir, slot);
    if !p.exists() {
        return false;
    }
    FileSession::open_or_create(p, Arc::clone(key))
        .map(|s| s.has_home_auth_key())
        .unwrap_or(false)
}

pub fn make_connection_params() -> ConnectionParams {
    ConnectionParams {
        device_model: DEVICE_MODEL.to_string(),
        system_version: SYSTEM_VERSION.to_string(),
        app_version: APP_VERSION.to_string(),
        lang_code: LANG_CODE.to_string(),
        system_lang_code: LANG_CODE.to_string(),
        retry_policy: Box::new(NoRetries),
        ..Default::default()
    }
}

#[derive(Clone, Debug, Serialize)]
pub struct AccountProfile {
    pub user_id: i64,
    pub name: String,
    pub username: Option<String>,
    pub phone: Option<String>,
    pub is_premium: bool,
}

#[derive(Clone, Debug, Serialize)]
pub struct AccountSlotSummary {
    pub slot: usize,
    pub connected: bool,
    pub authorized: bool,
    pub user_id: Option<i64>,
    pub name: Option<String>,
    pub username: Option<String>,
    pub phone: Option<String>,
    pub is_premium: bool,
    pub has_saved_session: bool,
}

pub struct SlotEntry {
    pub session: Arc<FileSession>,
    pub api_id: i32,
    pub bulk_clients: Vec<Client>,
    pub bulk_handles: Vec<SenderPoolHandle>,
    pub express_client: Client,
    pub express_handle: SenderPoolHandle,
    pub runner_aborts: Vec<AbortHandle>,
    bulk_lanes: std::sync::RwLock<Vec<(Client, SenderPoolHandle, AbortHandle)>>,
    express_lane: std::sync::RwLock<(Client, SenderPoolHandle, AbortHandle)>,
    lane_recovery: Mutex<Vec<LaneRecoveryState>>,
    shutting_down: std::sync::atomic::AtomicBool,
    pub next_lane: AtomicUsize,
    pub profile: RwLock<Option<AccountProfile>>,
    pub authorized: std::sync::atomic::AtomicBool,
    pub inaccessible_chats: RwLock<HashSet<i64>>,
}

impl SlotEntry {
    pub fn shutdown(&self) {
        self.shutting_down.store(true, Ordering::Release);
        {
            let (exp_client, _, exp_abort) = self
                .express_lane
                .read()
                .unwrap_or_else(|e| e.into_inner())
                .clone();
            exp_client.disconnect();
            exp_abort.abort();
        }
        let bulk_snapshot = self
            .bulk_lanes
            .read()
            .unwrap_or_else(|e| e.into_inner())
            .clone();
        for (c, _, h) in bulk_snapshot {
            c.disconnect();
            h.abort();
        }
        self.express_client.disconnect();
        for c in &self.bulk_clients {
            c.disconnect();
        }
        for h in &self.runner_aborts {
            h.abort();
        }
    }

    pub fn shutdown_graceful(&self) {
        self.shutting_down.store(true, Ordering::Release);
        let mut aborts = self.runner_aborts.clone();
        {
            let (_, _, exp_abort) = self
                .express_lane
                .read()
                .unwrap_or_else(|e| e.into_inner())
                .clone();
            aborts.push(exp_abort);
        }
        let bulk_snapshot = self
            .bulk_lanes
            .read()
            .unwrap_or_else(|e| e.into_inner())
            .clone();
        for (_, _, h) in bulk_snapshot {
            aborts.push(h);
        }
        if let Ok(handle) = tokio::runtime::Handle::try_current() {
            handle.spawn(async move {
                tokio::time::sleep(std::time::Duration::from_secs(2)).await;
                for h in aborts {
                    h.abort();
                }
            });
        } else {
            self.shutdown();
        }
    }

    pub fn express_client_and_handle(&self) -> (Client, SenderPoolHandle) {
        let (c, h, _) = self
            .express_lane
            .read()
            .unwrap_or_else(|e| e.into_inner())
            .clone();
        (c, h)
    }

    pub fn next_bulk_client(&self) -> Client {
        let (c, _) = self.next_bulk_client_and_handle();
        c
    }

    pub fn next_bulk_client_and_handle(&self) -> (Client, SenderPoolHandle) {
        let lanes = self.bulk_lanes.read().unwrap_or_else(|e| e.into_inner());
        if lanes.is_empty() {
            return self.express_client_and_handle();
        }
        let start = self.next_lane.fetch_add(1, Ordering::Relaxed) % lanes.len();
        for offset in 0..lanes.len() {
            let (ref c, ref h, ref abort) = lanes[(start + offset) % lanes.len()];
            if !abort.is_finished() {
                return (c.clone(), h.clone());
            }
        }
        let (ref c, ref h, _) = lanes[start];
        (c.clone(), h.clone())
    }

    pub fn is_runner_alive(&self, is_express: bool) -> bool {
        if self.shutting_down.load(Ordering::Acquire) {
            return false;
        }
        if is_express {
            let (_, _, ref abort) = *self.express_lane.read().unwrap_or_else(|e| e.into_inner());
            !abort.is_finished()
        } else {
            let lanes = self.bulk_lanes.read().unwrap_or_else(|e| e.into_inner());
            if lanes.is_empty() {
                let (_, _, ref abort) =
                    *self.express_lane.read().unwrap_or_else(|e| e.into_inner());
                return !abort.is_finished();
            }
            lanes.iter().any(|(_, _, abort)| !abort.is_finished())
        }
    }

    pub fn runner_health_counts(&self) -> (usize, usize) {
        let bulk_lanes = self.bulk_lanes.read().unwrap_or_else(|e| e.into_inner());
        let exp_alive = {
            let (_, _, ref abort) = *self.express_lane.read().unwrap_or_else(|e| e.into_inner());
            usize::from(!abort.is_finished())
        };
        let bulk_alive = bulk_lanes
            .iter()
            .filter(|(_, _, abort)| !abort.is_finished())
            .count();
        (bulk_alive + exp_alive, bulk_lanes.len() + 1)
    }

    /// Recreate dead runner(s) for the requested lane class while preserving
    /// healthy lanes and enforcing single-flight + exponential backoff + storm cap.
    /// Returns the number of lanes successfully respawned.
    pub fn recover_dead_lanes(&self, is_express: bool, force: bool) -> usize {
        if self.shutting_down.load(Ordering::Acquire) {
            return 0;
        }
        let Ok(rt) = tokio::runtime::Handle::try_current() else {
            return 0;
        };
        let bulk_len = self
            .bulk_lanes
            .read()
            .unwrap_or_else(|e| e.into_inner())
            .len();
        let candidate_indices: Vec<usize> = if is_express {
            vec![bulk_len]
        } else {
            (0..bulk_len).collect()
        };

        let mut recovered = 0usize;
        for lane_idx in candidate_indices {
            let is_dead = if lane_idx == bulk_len {
                let (_, _, ref abort) =
                    *self.express_lane.read().unwrap_or_else(|e| e.into_inner());
                abort.is_finished()
            } else {
                let lanes = self.bulk_lanes.read().unwrap_or_else(|e| e.into_inner());
                lanes
                    .get(lane_idx)
                    .map(|(_, _, abort)| abort.is_finished())
                    .unwrap_or(false)
            };
            if !is_dead && !force {
                continue;
            }

            let decision = {
                let mut states = self.lane_recovery.lock().unwrap_or_else(|e| e.into_inner());
                if let Some(st) = states.get_mut(lane_idx) {
                    st.try_begin(std::time::Instant::now())
                } else {
                    RecoveryDecision::StormCapped
                }
            };
            if decision != RecoveryDecision::Proceed {
                continue;
            }

            // re-check shutdown right before spawning so teardown never races a reconnect
            if self.shutting_down.load(Ordering::Acquire) {
                let mut states = self.lane_recovery.lock().unwrap_or_else(|e| e.into_inner());
                if let Some(st) = states.get_mut(lane_idx) {
                    st.in_flight = false;
                }
                return recovered;
            }

            let pool = SenderPool::with_configuration(
                Arc::clone(&self.session),
                self.api_id,
                make_connection_params(),
            );
            let handle = pool.handle;
            let thin = handle.thin.clone();
            let join = rt.spawn(pool.runner.run());
            let new_tuple = (Client::new(handle), thin, join.abort_handle());

            if lane_idx == bulk_len {
                let mut exp = self.express_lane.write().unwrap_or_else(|e| e.into_inner());
                exp.0.disconnect();
                exp.2.abort();
                *exp = new_tuple;
            } else {
                let mut lanes = self.bulk_lanes.write().unwrap_or_else(|e| e.into_inner());
                if let Some(slot_lane) = lanes.get_mut(lane_idx) {
                    slot_lane.0.disconnect();
                    slot_lane.2.abort();
                    *slot_lane = new_tuple;
                } else {
                    new_tuple.0.disconnect();
                    new_tuple.2.abort();
                }
            }

            {
                let mut states = self.lane_recovery.lock().unwrap_or_else(|e| e.into_inner());
                if let Some(st) = states.get_mut(lane_idx) {
                    st.finish(std::time::Instant::now(), random_jitter_frac());
                }
            }
            recovered += 1;
        }
        recovered
    }

    pub async fn self_user_id(&self) -> Option<i64> {
        if let Some(id) = self.profile.read().await.as_ref().map(|p| p.user_id) {
            return Some(id);
        }
        self.session
            .peer(PeerId::self_user())
            .await
            .ok()
            .flatten()
            .and_then(|p| p.id().bare_id())
    }

    pub async fn resolve_cached_peer_ref(&self, chat_id: i64) -> Result<Option<PeerRef>, String> {
        resolve_session_peer_ref(&self.session, chat_id).await
    }

    pub async fn resolve_peer_ref_with_dialogs(&self, chat_id: i64) -> Result<PeerRef, String> {
        let peer_id = PeerId::from_bot_api_dialog_id(chat_id)
            .ok_or_else(|| format!("Invalid chat_id: {chat_id}"))?;
        if let Some(r) = self.resolve_cached_peer_ref(chat_id).await? {
            return Ok(r);
        }

        let (client, _) = self.express_client_and_handle();
        let mut iter = client.iter_dialogs();
        let found = tokio::time::timeout(SESSION_DIALOG_SCAN_TIMEOUT, async {
            while let Some(d) = iter
                .next()
                .await
                .map_err(|e| format!("Failed to iterate dialogs: {e}"))?
            {
                if d.peer_id() == peer_id {
                    return Ok(Some(d.peer_ref()));
                }
            }
            Ok::<Option<PeerRef>, String>(None)
        })
        .await
        .map_err(|_| "Dialog scan timeout while resolving peer".to_string())??;
        if let Some(r) = found {
            return Ok(r);
        }

        if let Ok(Some(r)) = self.session.peer_ref(peer_id).await {
            return Ok(r);
        }
        if self.self_user_id().await == Some(chat_id) {
            if let Ok(Some(r)) = self.session.peer_ref(PeerId::self_user()).await {
                return Ok(r);
            }
            return Ok(PeerId::self_user().to_ambient_ref());
        }
        Ok(peer_id.to_ambient_ref())
    }
}

pub(crate) fn normalize_peer_ref_for_messages(chat_id: i64, peer_ref: PeerRef) -> PeerRef {
    if peer_ref.id == PeerId::self_user() {
        if let Some(peer_id) = PeerId::from_bot_api_dialog_id(chat_id) {
            return peer_id.to_ambient_ref();
        }
    }
    peer_ref
}

pub async fn resolve_session_peer_ref(
    session: &FileSession,
    chat_id: i64,
) -> Result<Option<PeerRef>, String> {
    let peer_id = PeerId::from_bot_api_dialog_id(chat_id)
        .ok_or_else(|| format!("Invalid chat_id: {chat_id}"))?;
    session.peer_ref(peer_id).await.map_err(|e| e.to_string())
}

pub struct PendingLogin {
    pub slot: usize,
    pub session: Arc<FileSession>,
    pub client: Client,
    pub runner_abort: AbortHandle,
    pub login_token: Option<LoginToken>,
    pub password_token: Option<PasswordToken>,
}

impl PendingLogin {
    pub fn abort(self) {
        self.client.disconnect();
        self.runner_abort.abort();
    }
}

pub struct MultiAccountPool {
    session_key: Arc<SessionKey>,
    slots: RwLock<[Option<Arc<SlotEntry>>; MAX_SLOTS]>,
    pending_logins: RwLock<HashMap<String, PendingLogin>>,
}

impl MultiAccountPool {
    pub fn new(session_key: [u8; 32]) -> Self {
        Self {
            session_key: Arc::new(SessionKey::new(session_key)),
            slots: RwLock::new([None, None, None, None]),
            pending_logins: RwLock::new(HashMap::new()),
        }
    }

    pub fn session_key(&self) -> Arc<SessionKey> {
        Arc::clone(&self.session_key)
    }

    pub fn open_slot_session(
        &self,
        files_dir: &Path,
        slot: usize,
    ) -> Result<FileSession, FileSessionError> {
        if slot >= MAX_SLOTS {
            return Err(FileSessionError::Io(format!("invalid slot {slot}")));
        }
        FileSession::open_or_create(session_file_path(files_dir, slot), self.session_key())
    }

    pub fn new_staged_slot_session(
        &self,
        files_dir: &Path,
        slot: usize,
    ) -> Result<FileSession, FileSessionError> {
        if slot >= MAX_SLOTS {
            return Err(FileSessionError::Io(format!("invalid slot {slot}")));
        }
        Ok(FileSession::new_staged(
            session_file_path(files_dir, slot),
            self.session_key(),
        ))
    }

    pub async fn spawn_multi_lane_slot(
        &self,
        slot: usize,
        session: Arc<FileSession>,
        api_id: i32,
        profile: Option<AccountProfile>,
        authorized: bool,
    ) -> Arc<SlotEntry> {
        let mut bulk_clients = Vec::with_capacity(BULK_LANES_PER_SLOT);
        let mut bulk_handles = Vec::with_capacity(BULK_LANES_PER_SLOT);
        let mut bulk_lanes = Vec::with_capacity(BULK_LANES_PER_SLOT);
        let mut runner_aborts = Vec::with_capacity(BULK_LANES_PER_SLOT + 1);

        for _ in 0..BULK_LANES_PER_SLOT {
            let pool = SenderPool::with_configuration(
                Arc::clone(&session),
                api_id,
                make_connection_params(),
            );
            let handle = pool.handle;
            let thin = handle.thin.clone();
            let join = tokio::spawn(pool.runner.run());
            let client = Client::new(handle);
            let abort = join.abort_handle();
            bulk_handles.push(thin.clone());
            bulk_clients.push(client.clone());
            bulk_lanes.push((client, thin, abort.clone()));
            runner_aborts.push(abort);
        }

        let express_pool =
            SenderPool::with_configuration(Arc::clone(&session), api_id, make_connection_params());
        let express_handle = express_pool.handle;
        let express_thin = express_handle.thin.clone();
        let express_join = tokio::spawn(express_pool.runner.run());
        let express_client = Client::new(express_handle);
        let express_abort = express_join.abort_handle();
        runner_aborts.push(express_abort.clone());

        let lane_recovery_states = (0..=BULK_LANES_PER_SLOT)
            .map(|_| LaneRecoveryState::default())
            .collect();

        let entry = Arc::new(SlotEntry {
            session,
            api_id,
            bulk_clients,
            bulk_handles,
            express_client: express_client.clone(),
            express_handle: express_thin.clone(),
            runner_aborts,
            bulk_lanes: std::sync::RwLock::new(bulk_lanes),
            express_lane: std::sync::RwLock::new((express_client, express_thin, express_abort)),
            lane_recovery: Mutex::new(lane_recovery_states),
            shutting_down: std::sync::atomic::AtomicBool::new(false),
            next_lane: AtomicUsize::new(0),
            profile: RwLock::new(profile),
            authorized: std::sync::atomic::AtomicBool::new(authorized),
            inaccessible_chats: RwLock::new(HashSet::new()),
        });

        let old = {
            let mut guard = self.slots.write().await;
            guard[slot].replace(Arc::clone(&entry))
        };
        if let Some(prev) = old {
            prev.shutdown_graceful();
        }
        entry
    }

    pub async fn get_slot(&self, slot: usize) -> Option<Arc<SlotEntry>> {
        if slot >= MAX_SLOTS {
            return None;
        }
        let guard = self.slots.read().await;
        guard[slot].clone()
    }

    pub async fn primary_client(&self) -> Option<Client> {
        let entry = self.get_slot(0).await?;
        if entry.authorized.load(Ordering::Acquire) {
            Some(entry.express_client.clone())
        } else {
            None
        }
    }

    pub async fn primary_slot(&self) -> Option<Arc<SlotEntry>> {
        let entry = self.get_slot(0).await?;
        if entry.authorized.load(Ordering::Acquire) {
            Some(entry)
        } else {
            None
        }
    }

    pub async fn authorized_slot_indices(&self) -> Vec<usize> {
        let guard = self.slots.read().await;
        let mut out = Vec::with_capacity(MAX_SLOTS);
        for (idx, item) in guard.iter().enumerate() {
            if let Some(entry) = item {
                if entry.authorized.load(Ordering::Acquire) {
                    out.push(idx);
                }
            }
        }
        out
    }

    pub async fn active_account_count(&self) -> usize {
        self.authorized_slot_indices().await.len()
    }

    pub async fn runner_health_counts(&self) -> (usize, usize) {
        let guard = self.slots.read().await;
        let mut alive = 0usize;
        let mut total = 0usize;
        for entry in guard.iter().flatten() {
            let (a, t) = entry.runner_health_counts();
            alive += a;
            total += t;
        }
        (alive, total)
    }

    pub async fn list_summaries(&self, files_dir: &Path) -> Vec<AccountSlotSummary> {
        let entries: [Option<Arc<SlotEntry>>; MAX_SLOTS] = {
            let guard = self.slots.read().await;
            guard.clone()
        };
        let mut out = Vec::with_capacity(MAX_SLOTS);
        for (slot, maybe_entry) in entries.into_iter().enumerate() {
            let has_saved = has_saved_session_file(files_dir, slot, &self.session_key);
            if let Some(entry) = maybe_entry {
                let auth = entry.authorized.load(Ordering::Acquire);
                let prof = entry.profile.read().await.clone();
                out.push(AccountSlotSummary {
                    slot,
                    connected: true,
                    authorized: auth,
                    user_id: prof.as_ref().map(|p| p.user_id),
                    name: prof.as_ref().map(|p| p.name.clone()),
                    username: prof.as_ref().and_then(|p| p.username.clone()),
                    phone: prof.as_ref().and_then(|p| p.phone.clone()),
                    is_premium: prof.as_ref().map(|p| p.is_premium).unwrap_or(false),
                    has_saved_session: has_saved,
                });
            } else {
                out.push(AccountSlotSummary {
                    slot,
                    connected: false,
                    authorized: false,
                    user_id: None,
                    name: None,
                    username: None,
                    phone: None,
                    is_premium: false,
                    has_saved_session: has_saved,
                });
            }
        }
        out
    }

    pub async fn remove_slot(&self, slot: usize) -> Option<Arc<SlotEntry>> {
        if slot >= MAX_SLOTS {
            return None;
        }
        let prev = {
            let mut guard = self.slots.write().await;
            guard[slot].take()
        };
        if let Some(ref e) = prev {
            e.shutdown();
        }
        prev
    }

    pub async fn mark_chat_inaccessible(&self, slot: usize, chat_id: i64) {
        if let Some(entry) = self.get_slot(slot).await {
            entry.inaccessible_chats.write().await.insert(chat_id);
        }
    }

    pub async fn is_chat_inaccessible(&self, slot: usize, chat_id: i64) -> bool {
        if let Some(entry) = self.get_slot(slot).await {
            entry.inaccessible_chats.read().await.contains(&chat_id)
        } else {
            true
        }
    }

    pub async fn insert_pending_login(&self, token_id: String, login: PendingLogin) {
        let slot = login.slot;
        let mut map = self.pending_logins.write().await;
        let old_for_slot: Vec<String> = map
            .iter()
            .filter(|(_, v)| v.slot == slot)
            .map(|(k, _)| k.clone())
            .collect();
        for k in old_for_slot {
            if let Some(old) = map.remove(&k) {
                old.abort();
            }
        }
        map.insert(token_id, login);
    }

    pub async fn take_pending_login(&self, token_id: &str) -> Option<PendingLogin> {
        self.pending_logins.write().await.remove(token_id)
    }

    pub async fn restore_pending_login(&self, token_id: String, login: PendingLogin) {
        self.pending_logins.write().await.insert(token_id, login);
    }

    pub async fn shutdown_all(&self) {
        let mut entries = {
            let mut guard = self.slots.write().await;
            std::mem::take(&mut *guard)
        };
        for item in entries.iter_mut() {
            if let Some(e) = item.take() {
                e.shutdown();
            }
        }
        let pending: Vec<PendingLogin> = {
            let mut map = self.pending_logins.write().await;
            map.drain().map(|(_, v)| v).collect()
        };
        for p in pending {
            p.abort();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use grammers_session::types::PeerAuth;

    fn temp_session_path(name: &str) -> PathBuf {
        let dir =
            std::env::temp_dir().join(format!("tg_core_sess_{}_{}", name, std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir.join("slot_0.json")
    }

    #[tokio::test]
    async fn test_file_session_encoding_and_persistence() {
        let path = temp_session_path("persist");
        let session_key = Arc::new(SessionKey::new([0x42u8; 32]));
        let sess = FileSession::new_staged(path.clone(), Arc::clone(&session_key));
        sess.set_home_dc_id(5).await.unwrap();
        assert!(!path.exists());

        let mut key = [0u8; 256];
        key[0] = 0xAA;
        key[255] = 0x55;
        let dc_opt = DcOption {
            id: 5,
            ipv4: SocketAddrV4::new(Ipv4Addr::new(91, 108, 56, 104), 443),
            ipv6: SocketAddrV6::new(Ipv6Addr::UNSPECIFIED, 443, 0, 0),
            auth_key: Some(key),
        };
        sess.set_dc_option(&dc_opt).await.unwrap();
        sess.cache_peers(vec![
            PeerInfo::User {
                id: 777,
                auth: Some(grammers_session::types::PeerAuth::from_hash(9999)),
                bot: Some(false),
                is_self: Some(true),
            },
            PeerInfo::Channel {
                id: 1001,
                auth: Some(grammers_session::types::PeerAuth::from_hash(8888)),
                kind: Some(grammers_session::types::ChannelKind::Broadcast),
            },
        ])
        .await
        .unwrap();
        sess.set_update_state(UpdateState::Primary {
            pts: 42,
            date: 1700000000,
            seq: 7,
        })
        .await
        .unwrap();

        assert!(!path.exists());
        sess.enable_and_save_async().await.unwrap();
        assert!(path.exists());

        let disk_bytes = std::fs::read(&path).unwrap();
        assert!(disk_bytes.starts_with(b"TGS1"));
        assert!(!disk_bytes.starts_with(b"{"));
        assert!(disk_bytes.len() >= SESSION_MAGIC.len() + SESSION_NONCE_LEN + SESSION_TAG_LEN);
        assert!(!disk_bytes.windows(key.len()).any(|w| w == key));
        assert!(!disk_bytes.windows(7).any(|w| w == b"home_dc"));
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let mode = std::fs::metadata(&path).unwrap().permissions().mode() & 0o777;
            assert_eq!(mode, 0o600);
        }

        let encoded = sess.encode_json().unwrap();
        let decoded = FileSession::decode_json(&encoded, None).unwrap();
        assert_eq!(decoded.home_dc_id().unwrap(), 5);
        assert_eq!(decoded.dc_option(5).unwrap().unwrap().auth_key, Some(key));
        let self_peer = decoded.peer(PeerId::self_user()).await.unwrap().unwrap();
        assert_eq!(self_peer.id().bare_id(), Some(777));

        let reopened = FileSession::open_or_create(path.clone(), Arc::clone(&session_key)).unwrap();
        assert_eq!(reopened.home_dc_id().unwrap(), 5);
        assert!(reopened.has_home_auth_key());
        assert_eq!(reopened.dc_option(5).unwrap().unwrap().auth_key, Some(key));
        let chan_id = PeerId::channel(1001).unwrap();
        let chan_ref = reopened.peer_ref(chan_id).await.unwrap().unwrap();
        assert_eq!(chan_ref.auth.hash(), 8888);
        let upd = reopened.updates_state().await.unwrap();
        assert_eq!(upd.pts, 42);
        assert_eq!(upd.seq, 7);

        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }

    #[tokio::test]
    async fn test_wrong_key_fails_decryption() {
        let path = temp_session_path("wrong_key");
        let key_a = Arc::new(SessionKey::new([0x11u8; 32]));
        let key_b = Arc::new(SessionKey::new([0x22u8; 32]));

        let sess = FileSession::new_staged(path.clone(), Arc::clone(&key_a));
        sess.set_home_dc_id(2).await.unwrap();
        let dc_opt = DcOption {
            id: 2,
            ipv4: SocketAddrV4::new(Ipv4Addr::new(149, 154, 167, 41), 443),
            ipv6: SocketAddrV6::new(Ipv6Addr::UNSPECIFIED, 443, 0, 0),
            auth_key: Some([0x77u8; 256]),
        };
        sess.set_dc_option(&dc_opt).await.unwrap();
        sess.enable_and_save_async().await.unwrap();

        let err = FileSession::open_or_create(path.clone(), key_b)
            .err()
            .unwrap();
        assert!(matches!(err, FileSessionError::Io(_)));

        let valid = FileSession::open_or_create(path.clone(), key_a).unwrap();
        assert!(valid.has_home_auth_key());
        assert_eq!(
            valid.dc_option(2).unwrap().unwrap().auth_key,
            Some([0x77u8; 256])
        );

        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }

    #[tokio::test]
    async fn test_tampered_ciphertext_and_tag_fail_decryption() {
        let path = temp_session_path("tamper");
        let key = Arc::new(SessionKey::new([0x33u8; 32]));

        let sess = FileSession::new_staged(path.clone(), Arc::clone(&key));
        let dc_opt = DcOption {
            id: 2,
            ipv4: SocketAddrV4::new(Ipv4Addr::new(149, 154, 167, 41), 443),
            ipv6: SocketAddrV6::new(Ipv6Addr::UNSPECIFIED, 443, 0, 0),
            auth_key: Some([0x88u8; 256]),
        };
        sess.set_dc_option(&dc_opt).await.unwrap();
        sess.enable_and_save_async().await.unwrap();

        let original = std::fs::read(&path).unwrap();

        let mut bad_tag = original.clone();
        *bad_tag.last_mut().unwrap() ^= 0x01;
        std::fs::write(&path, &bad_tag).unwrap();
        assert!(matches!(
            FileSession::open_or_create(path.clone(), Arc::clone(&key)),
            Err(FileSessionError::Io(_))
        ));

        let mut bad_ct = original.clone();
        bad_ct[SESSION_MAGIC.len() + SESSION_NONCE_LEN + 1] ^= 0xFF;
        std::fs::write(&path, &bad_ct).unwrap();
        assert!(matches!(
            FileSession::open_or_create(path.clone(), Arc::clone(&key)),
            Err(FileSessionError::Io(_))
        ));

        std::fs::write(&path, &original[..20]).unwrap();
        assert!(matches!(
            FileSession::open_or_create(path.clone(), Arc::clone(&key)),
            Err(FileSessionError::Io(_))
        ));

        let mut bad_magic = original;
        bad_magic[0] = b'X';
        std::fs::write(&path, &bad_magic).unwrap();
        assert!(matches!(
            FileSession::open_or_create(path.clone(), key),
            Err(FileSessionError::Io(_))
        ));

        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }

    #[test]
    fn test_legacy_plaintext_migrates_to_tgs1_on_open() {
        let path = temp_session_path("migrate");
        let key = Arc::new(SessionKey::new([0x55u8; 32]));
        let auth = [0xABu8; 256];

        let mut legacy = SerializedSession {
            home_dc: 4,
            ..Default::default()
        };
        for dc in &mut legacy.dc_options {
            if dc.id == 4 {
                dc.auth_key = Some(auth);
            }
        }
        let legacy_json = serde_json::to_vec(&legacy).unwrap();
        assert!(legacy_json.starts_with(b"{"));
        std::fs::write(&path, &legacy_json).unwrap();

        let opened = FileSession::open_or_create(path.clone(), Arc::clone(&key)).unwrap();
        assert_eq!(opened.home_dc_id().unwrap(), 4);
        assert!(opened.has_home_auth_key());
        assert_eq!(opened.dc_option(4).unwrap().unwrap().auth_key, Some(auth));

        let on_disk = std::fs::read(&path).unwrap();
        assert!(on_disk.starts_with(b"TGS1"));
        assert!(!on_disk.starts_with(b"{"));
        assert!(!on_disk.windows(auth.len()).any(|w| w == auth));

        let reopened = FileSession::open_or_create(path.clone(), key).unwrap();
        assert_eq!(reopened.dc_option(4).unwrap().unwrap().auth_key, Some(auth));

        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }

    #[test]
    fn test_zeroize_helpers() {
        let mut buf = [0xA5u8; 32];
        zeroize_bytes(&mut buf);
        assert_eq!(buf, [0u8; 32]);

        let mut secret = "0123456789abcdef".to_string();
        zeroize_string(&mut secret);
        assert!(secret.is_empty());
    }

    #[tokio::test]
    async fn test_resolve_session_peer_ref_for_self_user() {
        let path = temp_session_path("self_user_ref");
        let key = Arc::new(SessionKey::new([0x66u8; 32]));
        let self_id = 6_161_427_514_i64;
        let auth = PeerAuth::from_hash(99_999);

        let sess = FileSession::new_staged(path.clone(), key);
        sess.cache_peer(PeerInfo::User {
            id: self_id,
            auth: Some(auth),
            bot: Some(false),
            is_self: Some(true),
        })
        .await
        .unwrap();

        let resolved = resolve_session_peer_ref(&sess, self_id)
            .await
            .unwrap()
            .expect("self user peer ref should be cached");
        assert_eq!(resolved.id, PeerId::user(self_id).unwrap());
        assert_ne!(resolved.id, PeerId::self_user());
        assert_eq!(resolved.auth, auth);

        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }

    #[tokio::test]
    async fn test_resolve_session_peer_ref_and_normalize_variants() {
        let path = temp_session_path("peer_ref_variants");
        let key = Arc::new(SessionKey::new([0x77u8; 32]));
        let sess = FileSession::new_staged(path.clone(), Arc::clone(&key));

        let chan_auth = PeerAuth::from_hash(55_555);
        sess.cache_peer(PeerInfo::Channel {
            id: 2002,
            auth: Some(chan_auth),
            kind: Some(grammers_session::types::ChannelKind::Megagroup),
        })
        .await
        .unwrap();

        let chan_dialog_id = PeerId::channel(2002).unwrap().bot_api_dialog_id().unwrap();
        let chan_ref = resolve_session_peer_ref(&sess, chan_dialog_id)
            .await
            .unwrap();
        let resolved_chan = chan_ref.expect("cached channel should resolve");
        assert_eq!(resolved_chan.id, PeerId::channel(2002).unwrap());
        assert_eq!(resolved_chan.auth, chan_auth);

        assert!(resolve_session_peer_ref(&sess, 999_888_777)
            .await
            .unwrap()
            .is_none());

        let err = resolve_session_peer_ref(&sess, 0).await.unwrap_err();
        assert!(err.contains("Invalid chat_id"));

        let self_id = 5_551_234_i64;
        let normalized =
            normalize_peer_ref_for_messages(self_id, PeerId::self_user().to_ambient_ref());
        assert_eq!(normalized.id, PeerId::user(self_id).unwrap());

        let preserved = normalize_peer_ref_for_messages(chan_dialog_id, resolved_chan);
        assert_eq!(preserved.id, resolved_chan.id);
        assert_eq!(preserved.auth, chan_auth);

        sess.set_home_dc_id(2).await.unwrap();
        sess.enable_and_save_async().await.unwrap();
        let reloaded = FileSession::open_or_create(path.clone(), key).unwrap();
        let reloaded_chan = resolve_session_peer_ref(&reloaded, chan_dialog_id)
            .await
            .unwrap()
            .expect("channel must survive TGS1 save/load roundtrip");
        assert_eq!(reloaded_chan.auth, chan_auth);

        let _ = std::fs::remove_dir_all(path.parent().unwrap());
    }

    #[test]
    fn test_cleanup_stale_session_tmp_files() {
        let base = std::env::temp_dir().join(format!(
            "tg_core_cleanup_tmp_{}_{}",
            std::process::id(),
            TMP_SEQ.fetch_add(1, Ordering::Relaxed)
        ));
        let sessions_dir = base.join("sessions");
        let _ = std::fs::remove_dir_all(&base);
        std::fs::create_dir_all(&sessions_dir).unwrap();

        let keep_slot = sessions_dir.join("slot_0.json");
        let keep_other = sessions_dir.join("other.tmp.1");
        let stale_1 = sessions_dir.join("slot_0.json.tmp.42");
        let stale_2 = sessions_dir.join("slot_2.json.tmp.99");

        std::fs::write(&keep_slot, b"ok").unwrap();
        std::fs::write(&keep_other, b"ok").unwrap();
        std::fs::write(&stale_1, b"stale").unwrap();
        std::fs::write(&stale_2, b"stale").unwrap();

        let removed = cleanup_stale_session_tmp_files(&base);
        assert_eq!(removed, 2);
        assert!(keep_slot.exists());
        assert!(keep_other.exists());
        assert!(!stale_1.exists());
        assert!(!stale_2.exists());

        let _ = std::fs::remove_dir_all(&base);
    }

    #[test]
    fn test_lane_recovery_backoff_singleflight_and_storm_cap() {
        assert_eq!(
            compute_recovery_backoff(0, 0.0),
            std::time::Duration::from_secs(1)
        );
        assert_eq!(
            compute_recovery_backoff(1, 0.0),
            std::time::Duration::from_secs(2)
        );
        assert_eq!(
            compute_recovery_backoff(5, 1.0),
            RUNNER_RECOVERY_MAX_BACKOFF
        );
        let with_jitter = compute_recovery_backoff(1, 0.5);
        assert!(with_jitter > std::time::Duration::from_secs(2));
        assert!(with_jitter <= std::time::Duration::from_millis(2500));

        let mut st = LaneRecoveryState::default();
        let t0 = std::time::Instant::now();

        assert_eq!(st.try_begin(t0), RecoveryDecision::Proceed);
        assert_eq!(st.try_begin(t0), RecoveryDecision::AlreadyInFlight);
        st.finish(t0, 0.0);

        assert_eq!(st.try_begin(t0), RecoveryDecision::Backoff);
        let mut cursor = t0 + std::time::Duration::from_secs(1);

        for expected_attempt in 1..RUNNER_RECOVERY_MAX_RESTARTS {
            assert_eq!(st.try_begin(cursor), RecoveryDecision::Proceed);
            st.finish(cursor, 0.0);
            cursor += compute_recovery_backoff(expected_attempt, 0.0);
        }

        assert_eq!(st.try_begin(cursor), RecoveryDecision::StormCapped);

        let after_window = t0 + RUNNER_RECOVERY_WINDOW + std::time::Duration::from_secs(1);
        assert_eq!(st.try_begin(after_window), RecoveryDecision::Proceed);
    }
}
