pub mod cache;
pub mod range;
pub mod safety;
pub mod server;
pub mod session;
pub mod stream;
pub mod telemetry;
pub mod upload;

use jni::objects::{JClass, JString};
use jni::sys::{jint, jlong, jstring};
use jni::JNIEnv;
use std::path::PathBuf;
use std::sync::atomic::Ordering;
use std::sync::{Arc, Mutex};
use tokio::sync::oneshot;

use crate::server::{build_app_state, build_router, AppState};

struct RunningServer {
    state: Arc<AppState>,
    shutdown_tx: Option<oneshot::Sender<()>>,
    runtime: tokio::runtime::Runtime,
}

static SERVER_INSTANCE: Mutex<Option<RunningServer>> = Mutex::new(None);
static LAST_ERROR: Mutex<String> = Mutex::new(String::new());

fn set_last_error(msg: impl Into<String>) {
    let mut guard = LAST_ERROR.lock().unwrap_or_else(|e| e.into_inner());
    *guard = msg.into();
}

fn clear_last_error() {
    let mut guard = LAST_ERROR.lock().unwrap_or_else(|e| e.into_inner());
    guard.clear();
}

fn get_jstring(env: &mut JNIEnv<'_>, s: JString<'_>, field: &str) -> Result<String, String> {
    env.get_string(&s)
        .map(|js| js.into())
        .map_err(|e| format!("Invalid JNI string for {field}: {e}"))
}

fn hex_nibble(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

pub fn decode_session_key_hex(hex: &str) -> Result<[u8; 32], String> {
    let bytes = hex.as_bytes();
    if bytes.is_empty() {
        return Err("sessionKeyHex cannot be empty".to_string());
    }
    if bytes.len() != 64 {
        return Err(format!(
            "sessionKeyHex must be exactly 64 hex chars (got {})",
            bytes.len()
        ));
    }
    let mut out = [0u8; 32];
    for (i, slot) in out.iter_mut().enumerate() {
        let Some(hi) = hex_nibble(bytes[2 * i]) else {
            crate::session::zeroize_bytes(&mut out);
            return Err("sessionKeyHex contains invalid hex character".to_string());
        };
        let Some(lo) = hex_nibble(bytes[2 * i + 1]) else {
            crate::session::zeroize_bytes(&mut out);
            return Err("sessionKeyHex contains invalid hex character".to_string());
        };
        *slot = (hi << 4) | lo;
    }
    Ok(out)
}

pub fn stop_server_internal() {
    let running = {
        let mut guard = SERVER_INSTANCE.lock().unwrap_or_else(|e| e.into_inner());
        guard.take()
    };
    if let Some(mut srv) = running {
        if let Some(tx) = srv.shutdown_tx.take() {
            let _ = tx.send(());
        }
        srv.runtime.block_on(async {
            srv.state.pool.shutdown_all().await;
        });
        srv.runtime
            .shutdown_timeout(std::time::Duration::from_secs(2));
    }
}

pub fn start_server_internal(
    files_dir: PathBuf,
    cache_dir: PathBuf,
    cache_max_mb: u64,
    auth_token: String,
    mut session_key: [u8; 32],
) -> Result<u16, String> {
    if auth_token.trim().is_empty() {
        crate::session::zeroize_bytes(&mut session_key);
        return Err("authToken cannot be empty".to_string());
    }

    stop_server_internal();

    let runtime = match tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .worker_threads(4)
        .thread_name("tg-core")
        .build()
    {
        Ok(rt) => rt,
        Err(e) => {
            crate::session::zeroize_bytes(&mut session_key);
            return Err(format!("Failed to create Tokio runtime: {e}"));
        }
    };

    let state_res = build_app_state(files_dir, cache_dir, cache_max_mb, auth_token, session_key);
    crate::session::zeroize_bytes(&mut session_key);
    let state = state_res?;
    let router = build_router(Arc::clone(&state));

    let listener = runtime
        .block_on(tokio::net::TcpListener::bind("127.0.0.1:0"))
        .map_err(|e| format!("Failed to bind 127.0.0.1:0: {e}"))?;
    let port = listener
        .local_addr()
        .map_err(|e| format!("Failed to query bound port: {e}"))?
        .port();
    state.bound_port.store(port, Ordering::Release);

    let (shutdown_tx, shutdown_rx) = oneshot::channel::<()>();
    runtime.spawn(async move {
        let _ = axum::serve(listener, router)
            .with_graceful_shutdown(async move {
                let _ = shutdown_rx.await;
            })
            .await;
    });

    let mut guard = SERVER_INSTANCE.lock().unwrap_or_else(|e| e.into_inner());
    *guard = Some(RunningServer {
        state,
        shutdown_tx: Some(shutdown_tx),
        runtime,
    });
    clear_last_error();
    Ok(port)
}

#[no_mangle]
pub extern "system" fn Java_com_tgpowersuite_app_core_RustCoreBridge_nativeStartServer(
    mut env: JNIEnv<'_>,
    _class: JClass<'_>,
    files_dir: JString<'_>,
    cache_dir: JString<'_>,
    cache_max_mb: jint,
    auth_token: JString<'_>,
    session_key_hex: JString<'_>,
) -> jint {
    let res = (|| -> Result<u16, String> {
        let f_dir = get_jstring(&mut env, files_dir, "filesDir")?;
        let c_dir = get_jstring(&mut env, cache_dir, "cacheDir")?;
        let token = get_jstring(&mut env, auth_token, "authToken")?;
        let mut key_hex = get_jstring(&mut env, session_key_hex, "sessionKeyHex")?;
        let decoded_res = decode_session_key_hex(&key_hex);
        crate::session::zeroize_string(&mut key_hex);
        let mut session_key = decoded_res?;
        let max_mb = if cache_max_mb < 0 {
            crate::cache::DEFAULT_DISK_CACHE_MAX_MB
        } else {
            cache_max_mb as u64
        };
        let port_res = start_server_internal(
            PathBuf::from(f_dir),
            PathBuf::from(c_dir),
            max_mb,
            token,
            session_key,
        );
        crate::session::zeroize_bytes(&mut session_key);
        port_res
    })();

    match res {
        Ok(port) => port as jint,
        Err(e) => {
            set_last_error(e);
            -1
        }
    }
}

#[no_mangle]
pub extern "system" fn Java_com_tgpowersuite_app_core_RustCoreBridge_nativeStopServer(
    _env: JNIEnv<'_>,
    _class: JClass<'_>,
) {
    stop_server_internal();
    clear_last_error();
}

#[no_mangle]
pub extern "system" fn Java_com_tgpowersuite_app_core_RustCoreBridge_nativeSetCacheMaxMb(
    _env: JNIEnv<'_>,
    _class: JClass<'_>,
    cache_max_mb: jint,
) {
    let max_mb = if cache_max_mb < 0 {
        crate::cache::DEFAULT_DISK_CACHE_MAX_MB
    } else {
        cache_max_mb as u64
    };
    let disk_cache = {
        let guard = SERVER_INSTANCE.lock().unwrap_or_else(|e| e.into_inner());
        guard.as_ref().map(|srv| Arc::clone(&srv.state.disk_cache))
    };
    if let Some(disk_cache) = disk_cache {
        disk_cache.set_max_mb(max_mb);
    }
}

#[no_mangle]
pub extern "system" fn Java_com_tgpowersuite_app_core_RustCoreBridge_nativeClearCache(
    _env: JNIEnv<'_>,
    _class: JClass<'_>,
) -> jlong {
    let caches = {
        let guard = SERVER_INSTANCE.lock().unwrap_or_else(|e| e.into_inner());
        guard.as_ref().map(|srv| {
            (
                Arc::clone(&srv.state.ram_cache),
                Arc::clone(&srv.state.disk_cache),
            )
        })
    };
    if let Some((ram_cache, disk_cache)) = caches {
        let ram = ram_cache.clear();
        let disk = disk_cache.clear();
        ram.saturating_add(disk) as jlong
    } else {
        0
    }
}

#[no_mangle]
pub extern "system" fn Java_com_tgpowersuite_app_core_RustCoreBridge_nativeMintStreamToken(
    env: JNIEnv<'_>,
    _class: JClass<'_>,
    chat_id: jlong,
    message_id: jlong,
) -> jstring {
    let token = (|| -> Result<String, String> {
        let msg_id = i32::try_from(message_id)
            .map_err(|_| format!("message_id out of i32 range: {message_id}"))?;
        let state = {
            let guard = SERVER_INSTANCE.lock().unwrap_or_else(|e| e.into_inner());
            guard.as_ref().map(|srv| Arc::clone(&srv.state))
        }
        .ok_or_else(|| "Server is not running".to_string())?;
        state.mint_ephemeral_stream_token(chat_id, msg_id)
    })();

    let out = match token {
        Ok(tok) => tok,
        Err(e) => {
            set_last_error(e);
            String::new()
        }
    };
    match env.new_string(&out) {
        Ok(s) => s.into_raw(),
        Err(_) => std::ptr::null_mut(),
    }
}

#[no_mangle]
pub extern "system" fn Java_com_tgpowersuite_app_core_RustCoreBridge_nativeGetLastError(
    env: JNIEnv<'_>,
    _class: JClass<'_>,
) -> jstring {
    let msg = LAST_ERROR.lock().unwrap_or_else(|e| e.into_inner()).clone();
    match env.new_string(&msg) {
        Ok(s) => s.into_raw(),
        Err(_) => std::ptr::null_mut(),
    }
}

#[cfg(test)]
mod tests {
    use super::decode_session_key_hex;

    #[test]
    fn test_decode_session_key_hex() {
        let valid_lower = "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f";
        let decoded = decode_session_key_hex(valid_lower).unwrap();
        for (i, b) in decoded.iter().enumerate() {
            assert_eq!(*b, i as u8);
        }

        let valid_upper = "AABBCCDDEEFF00112233445566778899AABBCCDDEEFF00112233445566778899";
        let decoded_upper = decode_session_key_hex(valid_upper).unwrap();
        assert_eq!(decoded_upper[0], 0xAA);
        assert_eq!(decoded_upper[5], 0xFF);
        assert_eq!(decoded_upper[31], 0x99);

        assert!(decode_session_key_hex("").is_err());
        assert!(decode_session_key_hex("0123").is_err());
        assert!(decode_session_key_hex(&"0".repeat(63)).is_err());
        assert!(decode_session_key_hex(&"0".repeat(65)).is_err());
        assert!(decode_session_key_hex(&format!("{}zz", "0".repeat(62))).is_err());
        assert!(decode_session_key_hex(&format!("{} ", "0".repeat(63))).is_err());
    }
}
