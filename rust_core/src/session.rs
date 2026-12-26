use base64::engine::general_purpose::URL_SAFE;
use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use base64::Engine;
use grammers_client::Client;
use grammers_mtsender::{SenderPool, SenderPoolHandle};
use grammers_session::storages::SqliteSession;
use grammers_session::types::DcOption;
use grammers_session::Session;
use std::collections::HashMap;
use std::net::{Ipv4Addr, Ipv6Addr, SocketAddrV4, SocketAddrV6};
use std::sync::Arc;
use tokio::task::AbortHandle;

#[derive(Clone, Debug)]
pub struct TelethonSessionInfo {
    pub dc_id: i32,
    pub ipv4: SocketAddrV4,
    pub ipv6: Option<SocketAddrV6>,
    pub auth_key: [u8; 256],
}

pub fn decode_telethon_string_session(raw: &str) -> Result<TelethonSessionInfo, String> {
    // supports both ipv4 (263b) and ipv6 (275b) telethon v1 string sessions
    let clean = raw.trim().trim_matches('"').trim_matches('\'').trim();
    if clean.is_empty() {
        return Err("Empty session string".to_string());
    }
    if !clean.starts_with('1') {
        return Err("Unsupported session version; expected 1".to_string());
    }
    let encoded = &clean[1..];
    let bytes = URL_SAFE_NO_PAD
        .decode(encoded)
        .or_else(|_| URL_SAFE.decode(encoded))
        .map_err(|e| format!("Base64 decode error: {e}"))?;

    if bytes.len() == 263 {
        let dc_id = bytes[0] as i32;
        let ip = Ipv4Addr::new(bytes[1], bytes[2], bytes[3], bytes[4]);
        let port = u16::from_be_bytes([bytes[5], bytes[6]]);
        let mut auth_key = [0u8; 256];
        auth_key.copy_from_slice(&bytes[7..263]);

        Ok(TelethonSessionInfo {
            dc_id,
            ipv4: SocketAddrV4::new(ip, port),
            ipv6: None,
            auth_key,
        })
    } else if bytes.len() == 275 {
        let dc_id = bytes[0] as i32;
        let mut ip6_bytes = [0u8; 16];
        ip6_bytes.copy_from_slice(&bytes[1..17]);
        let ip6 = Ipv6Addr::from(ip6_bytes);
        let port = u16::from_be_bytes([bytes[17], bytes[18]]);
        let mut auth_key = [0u8; 256];
        auth_key.copy_from_slice(&bytes[19..275]);

        let fallback_ip = match dc_id {
            1 => Ipv4Addr::new(149, 154, 175, 53),
            2 => Ipv4Addr::new(149, 154, 167, 51),
            3 => Ipv4Addr::new(149, 154, 175, 100),
            4 => Ipv4Addr::new(149, 154, 167, 91),
            _ => Ipv4Addr::new(91, 108, 56, 130),
        };

        Ok(TelethonSessionInfo {
            dc_id,
            ipv4: SocketAddrV4::new(fallback_ip, port),
            ipv6: Some(SocketAddrV6::new(ip6, port, 0, 0)),
            auth_key,
        })
    } else {
        Err(format!(
            "Unexpected session byte length: {} (expected 263 or 275)",
            bytes.len()
        ))
    }
}

fn fnv1a_32(input: &str) -> u32 {
    let mut hash: u32 = 0x811c_9dc5;
    for b in input.as_bytes() {
        hash ^= u32::from(*b);
        hash = hash.wrapping_mul(0x0100_0193);
    }
    hash
}

pub fn sanitize_tenant_component(raw: &str) -> String {
    // hash unsanitized names so distinct tenants with special chars can't collide on disk
    let trimmed = raw.trim();
    if trimmed.is_empty() || trimmed == "default" || trimmed == "None" {
        return "default".to_string();
    }
    let is_pure_safe = trimmed
        .chars()
        .all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-');
    if is_pure_safe {
        return trimmed.to_string();
    }
    let prefix: String = trimmed
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || c == '_' || c == '-' {
                c
            } else {
                '_'
            }
        })
        .take(32)
        .collect();
    let digest = fnv1a_32(trimmed);
    if prefix.is_empty() {
        format!("t_{digest:08x}")
    } else {
        format!("{prefix}_{digest:08x}")
    }
}

#[allow(dead_code)]
pub async fn create_client_from_string(
    session_str: &str,
    api_id: i32,
    account_idx: usize,
) -> Result<Client, String> {
    create_client_from_string_scoped(session_str, api_id, account_idx, "default").await
}

pub async fn create_client_from_string_scoped(
    session_str: &str,
    api_id: i32,
    account_idx: usize,
    tenant_id: &str,
) -> Result<Client, String> {
    let (client, _handle) =
        create_client_with_runner_scoped(session_str, api_id, account_idx, tenant_id).await?;
    Ok(client)
}

#[cfg(unix)]
fn enforce_private_session_permissions(db_path: &std::path::Path) -> Result<(), String> {
    use std::os::unix::fs::{OpenOptionsExt, PermissionsExt};
    if !db_path.exists() {
        std::fs::OpenOptions::new()
            .create(true)
            .write(true)
            .truncate(false)
            .mode(0o600)
            .open(db_path)
            .map_err(|e| format!("Failed to create private session file {db_path:?}: {e}"))?;
    }
    let perms = std::fs::Permissions::from_mode(0o600);
    std::fs::set_permissions(db_path, perms.clone())
        .map_err(|e| format!("Failed to set 0600 permissions on {db_path:?}: {e}"))?;
    let base = db_path.to_string_lossy();
    for suffix in ["-wal", "-shm", "-journal"] {
        let sidecar = std::path::PathBuf::from(format!("{base}{suffix}"));
        if sidecar.exists() {
            std::fs::set_permissions(&sidecar, perms.clone())
                .map_err(|e| format!("Failed to set 0600 permissions on {sidecar:?}: {e}"))?;
        }
    }
    Ok(())
}

#[cfg(not(unix))]
fn enforce_private_session_permissions(_db_path: &std::path::Path) -> Result<(), String> {
    Ok(())
}

async fn open_seeded_scoped_session(
    session_str: &str,
    account_idx: usize,
    tenant_id: &str,
) -> Result<(Arc<SqliteSession>, i32), String> {
    let info = decode_telethon_string_session(session_str)?;
    let safe_tenant = sanitize_tenant_component(tenant_id);
    let db_filename = if safe_tenant == "default" {
        format!("rust_session_{account_idx}.db")
    } else {
        format!("rust_session_{safe_tenant}_{account_idx}.db")
    };
    let env_data_dir = std::env::var("TG_DATA_DIR").or_else(|_| std::env::var("DATA_DIR"));
    let db_dir = env_data_dir
        .as_ref()
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|_| {
            let p = std::path::Path::new("backend/data");
            if p.exists() {
                p.to_path_buf()
            } else {
                std::path::PathBuf::from("data")
            }
        });
    if let Err(e) = std::fs::create_dir_all(&db_dir) {
        let is_test = cfg!(test) || std::env::var("TG_TEST_MODE").is_ok();
        if !is_test {
            return Err(format!(
                "Failed to create Rust session directory {db_dir:?}: {e}"
            ));
        }
    }
    let db_path = if db_dir.exists() {
        db_dir.join(&db_filename)
    } else if cfg!(test) || std::env::var("TG_TEST_MODE").is_ok() {
        std::env::temp_dir().join(&db_filename)
    } else {
        return Err(format!(
            "Rust session directory {db_dir:?} is unavailable; set TG_DATA_DIR"
        ));
    };
    enforce_private_session_permissions(&db_path)?;
    let session = Arc::new(
        SqliteSession::open(&db_path)
            .await
            .map_err(|e| format!("SqliteSession error on {db_path:?}: {e:?}"))?,
    );

    let _ = session.set_home_dc_id(info.dc_id).await;
    let default_dcs = [
        (1, Ipv4Addr::new(149, 154, 175, 53), 443),
        (2, Ipv4Addr::new(149, 154, 167, 51), 443),
        (3, Ipv4Addr::new(149, 154, 175, 100), 443),
        (4, Ipv4Addr::new(149, 154, 167, 91), 443),
        (5, Ipv4Addr::new(91, 108, 56, 130), 443),
    ];
    let home_auth = session
        .dc_option(info.dc_id)
        .ok()
        .flatten()
        .and_then(|opt| opt.auth_key);
    let session_reauthenticated = home_auth.map(|k| k != info.auth_key).unwrap_or(false);

    for (id, ip, port) in default_dcs {
        let existing_auth = session
            .dc_option(id)
            .ok()
            .flatten()
            .and_then(|opt| opt.auth_key);
        let auth_key = if id == info.dc_id {
            Some(info.auth_key)
        } else if session_reauthenticated {
            None
        } else {
            existing_auth
        };
        let ipv4 = if id == info.dc_id {
            info.ipv4
        } else {
            SocketAddrV4::new(ip, port)
        };
        let ipv6 = if id == info.dc_id {
            info.ipv6
                .unwrap_or_else(|| SocketAddrV6::new(Ipv6Addr::UNSPECIFIED, port, 0, 0))
        } else {
            SocketAddrV6::new(Ipv6Addr::UNSPECIFIED, port, 0, 0)
        };
        let dc_opt = DcOption {
            id,
            ipv4,
            ipv6,
            auth_key,
        };
        let _ = session.set_dc_option(&dc_opt).await;
    }
    enforce_private_session_permissions(&db_path)?;

    Ok((session, info.dc_id))
}

#[allow(dead_code)]
pub async fn create_client_with_runner_scoped(
    session_str: &str,
    api_id: i32,
    account_idx: usize,
    tenant_id: &str,
) -> Result<(Client, AbortHandle), String> {
    let (session, _) = open_seeded_scoped_session(session_str, account_idx, tenant_id).await?;
    let pool = SenderPool::new(session, api_id);
    let handle = pool.handle;
    let join_handle = tokio::spawn(pool.runner.run());
    Ok((Client::new(handle), join_handle.abort_handle()))
}

/// Spawns isolated Bulk and Express SenderPools sharing the same SqliteSession auth keys
/// so cancelled/abandoned bulk lookahead frames never HoL-block urgent Express seek RPCs.
pub async fn create_dual_lane_clients_with_runner_scoped(
    session_str: &str,
    api_id: i32,
    account_idx: usize,
    tenant_id: &str,
) -> Result<
    (
        Client,
        SenderPoolHandle,
        AbortHandle,
        Client,
        SenderPoolHandle,
        AbortHandle,
    ),
    String,
> {
    let (session, _) = open_seeded_scoped_session(session_str, account_idx, tenant_id).await?;
    let bulk_pool = SenderPool::new(Arc::clone(&session), api_id);
    let bulk_handle = bulk_pool.handle;
    let bulk_thin = bulk_handle.thin.clone();
    let bulk_join = tokio::spawn(bulk_pool.runner.run());

    let express_pool = SenderPool::new(session, api_id);
    let express_handle = express_pool.handle;
    let express_thin = express_handle.thin.clone();
    let express_join = tokio::spawn(express_pool.runner.run());

    Ok((
        Client::new(bulk_handle),
        bulk_thin,
        bulk_join.abort_handle(),
        Client::new(express_handle),
        express_thin,
        express_join.abort_handle(),
    ))
}

struct ScopedClientEntry {
    client: Client,
    pool_handle: Option<SenderPoolHandle>,
    runner_abort: Option<AbortHandle>,
    express_client: Option<Client>,
    express_pool_handle: Option<SenderPoolHandle>,
    express_runner_abort: Option<AbortHandle>,
}

const RUNNER_REPLACE_GRACE_MS: u64 = 2000;

fn schedule_graceful_runner_abort(abort_h: AbortHandle) {
    // give in-flight rpcs a short grace window before aborting the replaced runner
    if abort_h.is_finished() {
        return;
    }
    tokio::spawn(async move {
        tokio::time::sleep(std::time::Duration::from_millis(RUNNER_REPLACE_GRACE_MS)).await;
        abort_h.abort();
    });
}

#[derive(Default, Clone)]
pub struct MultiAccountSessionPool {
    clients: Arc<tokio::sync::RwLock<HashMap<(String, usize), ScopedClientEntry>>>,
}

impl MultiAccountSessionPool {
    pub fn new() -> Self {
        Self {
            clients: Arc::new(tokio::sync::RwLock::new(HashMap::new())),
        }
    }

    pub async fn next_available_index(&self, tenant_id: &str) -> usize {
        let map = self.clients.read().await;
        let t = sanitize_tenant_component(tenant_id);
        let mut next_idx = 0usize;
        while map.contains_key(&(t.clone(), next_idx)) {
            next_idx += 1;
        }
        next_idx
    }

    #[allow(dead_code)]
    pub async fn set_scoped_client_with_runner(
        &self,
        tenant_id: &str,
        index: usize,
        client: Client,
        runner_abort: AbortHandle,
    ) -> usize {
        let mut map = self.clients.write().await;
        let t = sanitize_tenant_component(tenant_id);
        if let Some(old) = map.insert(
            (t.clone(), index),
            ScopedClientEntry {
                client,
                pool_handle: None,
                runner_abort: Some(runner_abort),
                express_client: None,
                express_pool_handle: None,
                express_runner_abort: None,
            },
        ) {
            if let Some(abort_h) = old.runner_abort {
                schedule_graceful_runner_abort(abort_h);
            }
            if let Some(abort_h) = old.express_runner_abort {
                schedule_graceful_runner_abort(abort_h);
            }
        }
        map.keys().filter(|(k, _)| k == &t).count()
    }

    #[allow(clippy::too_many_arguments)]
    pub async fn set_scoped_dual_clients_with_runner(
        &self,
        tenant_id: &str,
        index: usize,
        bulk_client: Client,
        bulk_handle: SenderPoolHandle,
        bulk_abort: AbortHandle,
        express_client: Client,
        express_handle: SenderPoolHandle,
        express_abort: AbortHandle,
    ) -> usize {
        let mut map = self.clients.write().await;
        let t = sanitize_tenant_component(tenant_id);
        if let Some(old) = map.insert(
            (t.clone(), index),
            ScopedClientEntry {
                client: bulk_client,
                pool_handle: Some(bulk_handle),
                runner_abort: Some(bulk_abort),
                express_client: Some(express_client),
                express_pool_handle: Some(express_handle),
                express_runner_abort: Some(express_abort),
            },
        ) {
            if let Some(abort_h) = old.runner_abort {
                schedule_graceful_runner_abort(abort_h);
            }
            if let Some(abort_h) = old.express_runner_abort {
                schedule_graceful_runner_abort(abort_h);
            }
        }
        map.keys().filter(|(k, _)| k == &t).count()
    }

    pub async fn remove_scoped_client(&self, tenant_id: &str, account_idx: Option<usize>) -> usize {
        let mut map = self.clients.write().await;
        let t = sanitize_tenant_component(tenant_id);
        let removed_keys: Vec<(String, usize)> = map
            .keys()
            .filter(|(k, idx)| k == &t && account_idx.map(|a| a == *idx).unwrap_or(true))
            .cloned()
            .collect();
        let count = removed_keys.len();
        for key in removed_keys {
            if let Some(entry) = map.remove(&key) {
                if let Some(abort_h) = entry.runner_abort {
                    abort_h.abort();
                }
                if let Some(abort_h) = entry.express_runner_abort {
                    abort_h.abort();
                }
            }
        }
        count
    }

    pub async fn add_scoped_client(&self, tenant_id: &str, client: Client) -> usize {
        let mut map = self.clients.write().await;
        let t = sanitize_tenant_component(tenant_id);
        let mut next_idx = 0usize;
        while map.contains_key(&(t.clone(), next_idx)) {
            next_idx += 1;
        }
        map.insert(
            (t.clone(), next_idx),
            ScopedClientEntry {
                client,
                pool_handle: None,
                runner_abort: None,
                express_client: None,
                express_pool_handle: None,
                express_runner_abort: None,
            },
        );
        map.keys().filter(|(k, _)| k == &t).count()
    }

    pub async fn set_scoped_client(&self, tenant_id: &str, index: usize, client: Client) -> usize {
        let mut map = self.clients.write().await;
        let t = sanitize_tenant_component(tenant_id);
        if let Some(old) = map.insert(
            (t.clone(), index),
            ScopedClientEntry {
                client,
                pool_handle: None,
                runner_abort: None,
                express_client: None,
                express_pool_handle: None,
                express_runner_abort: None,
            },
        ) {
            if let Some(abort_h) = old.runner_abort {
                schedule_graceful_runner_abort(abort_h);
            }
            if let Some(abort_h) = old.express_runner_abort {
                schedule_graceful_runner_abort(abort_h);
            }
        }
        map.keys().filter(|(k, _)| k == &t).count()
    }

    pub async fn get_scoped_client(&self, tenant_id: &str, index: usize) -> Option<Client> {
        let map = self.clients.read().await;
        let t = sanitize_tenant_component(tenant_id);
        map.get(&(t, index)).map(|e| e.client.clone())
    }

    pub async fn get_scoped_lane_client(
        &self,
        tenant_id: &str,
        index: usize,
        is_express: bool,
    ) -> Option<Client> {
        self.get_scoped_lane_client_and_handle(tenant_id, index, is_express)
            .await
            .map(|(c, _)| c)
    }

    pub async fn get_scoped_lane_client_and_handle(
        &self,
        tenant_id: &str,
        index: usize,
        is_express: bool,
    ) -> Option<(Client, Option<SenderPoolHandle>)> {
        let map = self.clients.read().await;
        let t = sanitize_tenant_component(tenant_id);
        map.get(&(t, index)).map(|e| {
            if is_express {
                if let Some(ref ec) = e.express_client {
                    (ec.clone(), e.express_pool_handle.clone())
                } else {
                    (e.client.clone(), e.pool_handle.clone())
                }
            } else {
                (e.client.clone(), e.pool_handle.clone())
            }
        })
    }

    pub async fn is_runner_alive(&self, tenant_id: &str, index: usize, is_express: bool) -> bool {
        let map = self.clients.read().await;
        let t = sanitize_tenant_component(tenant_id);
        let Some(entry) = map.get(&(t, index)) else {
            return false;
        };
        let abort_opt = if is_express && entry.express_client.is_some() {
            entry.express_runner_abort.as_ref()
        } else {
            entry.runner_abort.as_ref()
        };
        match abort_opt {
            Some(abort_h) => !abort_h.is_finished(),
            None => true,
        }
    }

    #[allow(dead_code)]
    pub async fn disconnect_dc_scoped(
        &self,
        tenant_id: &str,
        index: usize,
        dc_id: i32,
        is_express: bool,
    ) -> bool {
        let map = self.clients.read().await;
        let t = sanitize_tenant_component(tenant_id);
        let Some(entry) = map.get(&(t, index)) else {
            return false;
        };
        let handle_opt = if is_express && entry.express_pool_handle.is_some() {
            entry.express_pool_handle.as_ref()
        } else {
            entry.pool_handle.as_ref()
        };
        match handle_opt {
            Some(h) => h.disconnect_from_dc(dc_id),
            None => false,
        }
    }

    pub async fn scoped_count(&self, tenant_id: &str) -> usize {
        let map = self.clients.read().await;
        let t = sanitize_tenant_component(tenant_id);
        map.keys().filter(|(k, _)| k == &t).count()
    }

    pub async fn scoped_indices(&self, tenant_id: &str) -> Vec<usize> {
        let map = self.clients.read().await;
        let t = sanitize_tenant_component(tenant_id);
        let mut indices: Vec<usize> = map
            .keys()
            .filter_map(|(k, idx)| if k == &t { Some(*idx) } else { None })
            .collect();
        indices.sort_unstable();
        indices
    }

    #[allow(dead_code)]
    pub async fn add_client(&self, client: Client) -> usize {
        self.add_scoped_client("default", client).await
    }

    #[allow(dead_code)]
    pub async fn set_client(&self, index: usize, client: Client) -> usize {
        self.set_scoped_client("default", index, client).await
    }

    #[allow(dead_code)]
    pub async fn get_client(&self, index: usize) -> Option<Client> {
        self.get_scoped_client("default", index).await
    }

    pub async fn count(&self) -> usize {
        let map = self.clients.read().await;
        map.len()
    }

    #[allow(dead_code)]
    pub async fn get_round_robin(&self, counter: usize) -> Option<Client> {
        let indices = self.scoped_indices("default").await;
        if indices.is_empty() {
            return None;
        }
        let target_idx = indices[counter % indices.len()];
        self.get_scoped_client("default", target_idx).await
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_telethon_string_session_decode() {
        let fake_ip = [149, 154, 167, 51];
        let fake_port = 443u16;
        let fake_key = [7u8; 256];
        let mut raw_bytes = Vec::with_capacity(263);
        raw_bytes.push(5u8);
        raw_bytes.extend_from_slice(&fake_ip);
        raw_bytes.extend_from_slice(&fake_port.to_be_bytes());
        raw_bytes.extend_from_slice(&fake_key);

        let encoded = format!("1{}", URL_SAFE_NO_PAD.encode(&raw_bytes));
        let info = decode_telethon_string_session(&encoded).expect("Should decode successfully");
        assert_eq!(info.dc_id, 5);
        assert_eq!(info.ipv4.port(), 443);
        assert_eq!(info.auth_key[0], 7);
        assert_eq!(info.auth_key[255], 7);
    }

    #[tokio::test]
    async fn test_scoped_pool_and_tenant_component_sanitization() {
        let bad_sanitized = sanitize_tenant_component("../bad/tenant");
        assert!(bad_sanitized.starts_with("___bad_tenant_"));
        assert_ne!(
            sanitize_tenant_component("user.a"),
            sanitize_tenant_component("user@a")
        );
        assert_eq!(sanitize_tenant_component("tenant_a"), "tenant_a");
        assert_eq!(sanitize_tenant_component("   "), "default");

        let pool = MultiAccountSessionPool::new();
        assert!(pool.get_scoped_client("tenant_a", 0).await.is_none());
        assert_eq!(pool.scoped_count("tenant_a").await, 0);
    }

    #[cfg(unix)]
    #[test]
    fn test_rust_session_file_permissions_0600() {
        use std::os::unix::fs::PermissionsExt;
        let tmp_dir =
            std::env::temp_dir().join(format!("tg_sess_perm_test_{}", std::process::id()));
        std::fs::create_dir_all(&tmp_dir).unwrap();
        let db_path = tmp_dir.join("rust_session_test_0.db");
        let wal_path = tmp_dir.join("rust_session_test_0.db-wal");
        std::fs::write(&db_path, b"dummy").unwrap();
        std::fs::write(&wal_path, b"wal").unwrap();
        std::fs::set_permissions(&db_path, std::fs::Permissions::from_mode(0o644)).unwrap();
        std::fs::set_permissions(&wal_path, std::fs::Permissions::from_mode(0o644)).unwrap();

        enforce_private_session_permissions(&db_path).unwrap();
        assert_eq!(
            std::fs::metadata(&db_path).unwrap().permissions().mode() & 0o777,
            0o600
        );
        assert_eq!(
            std::fs::metadata(&wal_path).unwrap().permissions().mode() & 0o777,
            0o600
        );
        let _ = std::fs::remove_dir_all(&tmp_dir);
    }
}
