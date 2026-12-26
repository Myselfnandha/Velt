mod safety;
mod session;
mod stream;
mod upload;

use axum::extract::{Json, Request, State};
use axum::http::StatusCode;
use axum::middleware::{self, Next};
use axum::response::{IntoResponse, Response};
use axum::routing::{get, post};
use axum::Router;
use base64::engine::general_purpose::STANDARD as BASE64_STD;
use base64::Engine;
use serde::{Deserialize, Serialize};
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::Arc;

use crate::safety::AntiBanPacer;
use crate::session::{sanitize_tenant_component, MultiAccountSessionPool};
use crate::stream::{is_runner_dropped_error, StreamEngine, StreamPriority, MAX_CHUNK_SIZE_BYTES};
use crate::upload::UploadEngine;

pub struct AppState {
    pub pool: MultiAccountSessionPool,
    pub pacer: Arc<AntiBanPacer>,
    pub stream_engine: Arc<StreamEngine>,
    pub upload_engine: Arc<UploadEngine>,
    pub request_counter: AtomicUsize,
    pub auth_token: String,
    pub chunks_requested: AtomicU64,
    pub chunks_in_flight: AtomicU64,
    pub chunks_completed: AtomicU64,
    pub chunks_cancelled: AtomicU64,
    pub chunks_timed_out: AtomicU64,
    pub chunks_failed: AtomicU64,
    pub bytes_delivered: AtomicU64,
    pub total_latency_ms: AtomicU64,
}

#[derive(Serialize)]
struct HealthResponse {
    status: &'static str,
    engine: &'static str,
    active_accounts: usize,
    rate_limit_mbs: f64,
    aimd_pacer_rate_mbs: f64,
    chunks_requested: u64,
    chunks_in_flight: u64,
    chunks_completed: u64,
    chunks_cancelled: u64,
    chunks_timed_out: u64,
    chunks_failed: u64,
    bytes_delivered: u64,
    avg_chunk_latency_ms: f64,
}

fn normalize_tenant_id(raw: Option<&str>) -> String {
    match raw {
        Some(s) => {
            let trimmed = s.trim();
            if trimmed.is_empty() || trimmed == "None" || trimmed == "default" {
                "default".to_string()
            } else {
                sanitize_tenant_component(trimmed)
            }
        }
        None => "default".to_string(),
    }
}

#[derive(Deserialize)]
struct RegisterSessionRequest {
    session_string: String,
    api_id: i32,
    account_idx: Option<usize>,
    tenant_id: Option<String>,
    max_rate_mbs: Option<f64>,
}

#[derive(Deserialize)]
struct UnregisterSessionRequest {
    account_idx: Option<usize>,
    tenant_id: Option<String>,
}

#[derive(Serialize)]
struct RegisterSessionResponse {
    success: bool,
    active_accounts: usize,
    account_idx: usize,
}

#[derive(Deserialize)]
struct FetchChunkRequest {
    dc_id: i32,
    doc_id: i64,
    access_hash: i64,
    file_reference_b64: String,
    offset: i64,
    limit: i32,
    priority: Option<String>,
    account_idx: Option<usize>,
    tenant_id: Option<String>,
    #[serde(default)]
    session_id: Option<String>,
    #[serde(default)]
    generation: Option<u64>,
}

#[derive(Deserialize)]
struct CancelStreamRequest {
    session_id: String,
    min_generation: u64,
    tenant_id: Option<String>,
}

#[derive(Deserialize)]
struct PrewarmRequest {
    dc_id: i32,
    doc_id: i64,
    access_hash: i64,
    file_reference_b64: String,
    file_size: i64,
    account_idx: Option<usize>,
    tenant_id: Option<String>,
}

fn default_true() -> bool {
    true
}

#[derive(Deserialize)]
struct UploadPartRequest {
    file_id: i64,
    file_part: i32,
    file_total_parts: i32,
    bytes_b64: String,
    account_idx: Option<usize>,
    tenant_id: Option<String>,
    #[serde(default = "default_true")]
    is_big: bool,
}

#[derive(Deserialize)]
struct EnsureDcAuthedRequest {
    dc_id: i32,
    account_idx: Option<usize>,
    tenant_id: Option<String>,
}

fn deserialize_seconds_u64<'de, D>(deserializer: D) -> Result<u64, D::Error>
where
    D: serde::Deserializer<'de>,
{
    let val = serde_json::Value::deserialize(deserializer)?;
    match val {
        serde_json::Value::Number(n) => {
            if let Some(u) = n.as_u64() {
                Ok(u)
            } else if let Some(i) = n.as_i64() {
                Ok(i.max(0) as u64)
            } else if let Some(f) = n.as_f64() {
                if !f.is_finite() {
                    return Err(serde::de::Error::custom("seconds must be finite"));
                }
                Ok(f.max(0.0).ceil() as u64)
            } else {
                Err(serde::de::Error::custom("invalid numeric seconds"))
            }
        }
        _ => Err(serde::de::Error::custom("seconds must be a number")),
    }
}

#[derive(Deserialize)]
struct ReportFloodRequest {
    account_idx: usize,
    #[serde(deserialize_with = "deserialize_seconds_u64")]
    seconds: u64,
    tenant_id: Option<String>,
}

async fn health_handler(State(state): State<Arc<AppState>>) -> Json<HealthResponse> {
    let active = state.pool.count().await;
    let rate = state.pacer.get_throughput_rate();
    let reqs = state.chunks_requested.load(Ordering::Relaxed);
    let inflight = state.chunks_in_flight.load(Ordering::Relaxed);
    let completed = state.chunks_completed.load(Ordering::Relaxed);
    let cancelled = state.chunks_cancelled.load(Ordering::Relaxed);
    let timed_out = state.chunks_timed_out.load(Ordering::Relaxed);
    let failed = state.chunks_failed.load(Ordering::Relaxed);
    let bytes = state.bytes_delivered.load(Ordering::Relaxed);
    let total_lat = state.total_latency_ms.load(Ordering::Relaxed);
    let avg_lat = if completed > 0 {
        total_lat as f64 / completed as f64
    } else {
        0.0
    };

    Json(HealthResponse {
        status: "ok",
        engine: "Rust MTProto (grammers)",
        active_accounts: active,
        rate_limit_mbs: rate,
        aimd_pacer_rate_mbs: rate,
        chunks_requested: reqs,
        chunks_in_flight: inflight,
        chunks_completed: completed,
        chunks_cancelled: cancelled,
        chunks_timed_out: timed_out,
        chunks_failed: failed,
        bytes_delivered: bytes,
        avg_chunk_latency_ms: (avg_lat * 10.0).round() / 10.0,
    })
}

async fn auth_status_handler(State(state): State<Arc<AppState>>) -> Json<HealthResponse> {
    health_handler(State(state)).await
}

struct InFlightGuard<'a> {
    state: &'a AppState,
    finished: bool,
}

impl<'a> Drop for InFlightGuard<'a> {
    fn drop(&mut self) {
        self.state.chunks_in_flight.fetch_sub(1, Ordering::Relaxed);
        if !self.finished {
            self.state.chunks_cancelled.fetch_add(1, Ordering::Relaxed);
        }
    }
}

async fn register_session_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<RegisterSessionRequest>,
) -> Result<Json<RegisterSessionResponse>, (StatusCode, String)> {
    let tenant_id = normalize_tenant_id(payload.tenant_id.as_deref());
    let acc_idx = match payload.account_idx {
        Some(idx) => idx,
        None => state.pool.next_available_index(&tenant_id).await,
    };
    if payload.api_id <= 0 {
        return Err((
            StatusCode::BAD_REQUEST,
            format!("Invalid api_id: {}", payload.api_id),
        ));
    }
    let info = session::decode_telethon_string_session(&payload.session_string).map_err(|e| {
        tracing::error!("register_session_handler: failed to decode session string: {e}");
        (StatusCode::BAD_REQUEST, e)
    })?;
    let home_dc = info.dc_id;
    if !(1..=5).contains(&home_dc) {
        return Err((
            StatusCode::BAD_REQUEST,
            format!("Invalid Telegram DC ID: {home_dc}"),
        ));
    }

    struct AbortOnDrop(
        Option<tokio::task::AbortHandle>,
        Option<tokio::task::AbortHandle>,
    );
    impl Drop for AbortOnDrop {
        fn drop(&mut self) {
            if let Some(h) = self.0.take() {
                h.abort();
            }
            if let Some(h) = self.1.take() {
                h.abort();
            }
        }
    }

    let (bulk_client, bulk_handle, bulk_abort, express_client, express_handle, express_abort) =
        session::create_dual_lane_clients_with_runner_scoped(
            &payload.session_string,
            payload.api_id,
            acc_idx,
            &tenant_id,
        )
        .await
        .map_err(|e| {
            tracing::error!("register_session_handler: failed to create dual-lane clients: {e}");
            (StatusCode::BAD_REQUEST, e)
        })?;

    let mut runner_guard = AbortOnDrop(Some(bulk_abort.clone()), Some(express_abort.clone()));
    let total = state
        .pool
        .set_scoped_dual_clients_with_runner(
            &tenant_id,
            acc_idx,
            bulk_client,
            bulk_handle,
            bulk_abort,
            express_client,
            express_handle,
            express_abort,
        )
        .await;
    runner_guard.0 = None;
    runner_guard.1 = None;
    state
        .stream_engine
        .clear_authed_dcs(Some(&tenant_id), Some(acc_idx))
        .await;
    state
        .stream_engine
        .mark_dc_authed(&tenant_id, acc_idx, home_dc)
        .await;
    if let Some(cap) = payload.max_rate_mbs {
        state
            .pacer
            .set_account_cap_scoped(&tenant_id, acc_idx, cap)
            .await;
    }
    tracing::info!("register_session_handler: successfully registered tenant={tenant_id} account={acc_idx} (home DC {home_dc})");
    Ok(Json(RegisterSessionResponse {
        success: true,
        active_accounts: total,
        account_idx: acc_idx,
    }))
}

async fn unregister_session_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<UnregisterSessionRequest>,
) -> Json<serde_json::Value> {
    let tenant_id = normalize_tenant_id(payload.tenant_id.as_deref());
    let removed = state
        .pool
        .remove_scoped_client(&tenant_id, payload.account_idx)
        .await;
    state
        .stream_engine
        .clear_authed_dcs(Some(&tenant_id), payload.account_idx)
        .await;
    state
        .stream_engine
        .cleanup_account_semaphores(&tenant_id, payload.account_idx)
        .await;
    let remaining = state.pool.scoped_count(&tenant_id).await;
    Json(serde_json::json!({
        "success": true,
        "removed": removed,
        "active_accounts": remaining,
    }))
}

async fn fetch_chunk_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<FetchChunkRequest>,
) -> Result<Response, (StatusCode, String)> {
    if payload.offset < 0
        || payload.limit <= 0
        || payload.limit > MAX_CHUNK_SIZE_BYTES
        || payload.offset.checked_add(payload.limit as i64).is_none()
    {
        return Err((
            StatusCode::BAD_REQUEST,
            format!(
                "Invalid chunk range: offset={} limit={} (allowed 1..={MAX_CHUNK_SIZE_BYTES})",
                payload.offset, payload.limit
            ),
        ));
    }

    let tenant_id = normalize_tenant_id(payload.tenant_id.as_deref());
    let file_ref = BASE64_STD
        .decode(&payload.file_reference_b64)
        .map_err(|e| (StatusCode::BAD_REQUEST, format!("Invalid base64: {e}")))?;

    let indices = state.pool.scoped_indices(&tenant_id).await;
    if indices.is_empty() {
        return Err((
            StatusCode::SERVICE_UNAVAILABLE,
            "No Telegram sessions registered".to_string(),
        ));
    }

    let effective_prio = match payload.priority.as_deref() {
        Some("high") | Some("player") => StreamPriority::High,
        _ => StreamPriority::Bulk,
    };
    let is_express = effective_prio == StreamPriority::High;

    let selected_idx = if let Some(idx) = payload.account_idx {
        if !indices.contains(&idx) {
            return Err((
                StatusCode::BAD_REQUEST,
                format!("Requested account index {idx} is not registered for tenant {tenant_id}"),
            ));
        }
        idx
    } else {
        let req_idx = state.request_counter.fetch_add(1, Ordering::Relaxed);
        let mut chosen = indices[req_idx % indices.len()];
        let chosen_unhealthy = state
            .pacer
            .is_account_cooling_scoped(&tenant_id, chosen)
            .await
            || !state
                .pool
                .is_runner_alive(&tenant_id, chosen, is_express)
                .await;
        if chosen_unhealthy && indices.len() > 1 {
            for step in 1..indices.len() {
                let alt = indices[(req_idx + step) % indices.len()];
                if !state.pacer.is_account_cooling_scoped(&tenant_id, alt).await
                    && state
                        .pool
                        .is_runner_alive(&tenant_id, alt, is_express)
                        .await
                {
                    chosen = alt;
                    break;
                }
            }
        }
        chosen
    };

    if state
        .pacer
        .is_account_cooling_scoped(&tenant_id, selected_idx)
        .await
    {
        return Err((
            StatusCode::TOO_MANY_REQUESTS,
            format!("Account {selected_idx} is cooling down"),
        ));
    }

    if !state
        .pool
        .is_runner_alive(&tenant_id, selected_idx, is_express)
        .await
    {
        return Err((
            StatusCode::SERVICE_UNAVAILABLE,
            format!(
                "SenderPoolRunner exited for account {selected_idx} (express={is_express}); re-register session"
            ),
        ));
    }

    let (client, pool_handle) = state
        .pool
        .get_scoped_lane_client_and_handle(&tenant_id, selected_idx, is_express)
        .await
        .ok_or((
            StatusCode::BAD_REQUEST,
            format!("Client unavailable for account index {selected_idx}"),
        ))?;

    let cancel_notify =
        if let (Some(ref sess_id), Some(req_gen)) = (&payload.session_id, payload.generation) {
            match state
                .stream_engine
                .register_session_generation(&tenant_id, sess_id, req_gen)
                .await
            {
                Some(notify) => Some((sess_id.clone(), req_gen, notify)),
                None => {
                    state.chunks_cancelled.fetch_add(1, Ordering::Relaxed);
                    return Err((
                        StatusCode::CONFLICT,
                        format!("Stream request superseded (session={sess_id}, gen={req_gen})"),
                    ));
                }
            }
        } else {
            None
        };

    state.chunks_requested.fetch_add(1, Ordering::Relaxed);
    state.chunks_in_flight.fetch_add(1, Ordering::Relaxed);
    let mut guard = InFlightGuard {
        state: &state,
        finished: false,
    };

    let t0 = std::time::Instant::now();
    let fetch_fut = state.stream_engine.fetch_chunk_with_handle(
        &client,
        pool_handle.as_ref(),
        &tenant_id,
        payload.dc_id,
        payload.doc_id,
        payload.access_hash,
        file_ref.clone(),
        payload.offset,
        payload.limit,
        effective_prio,
        selected_idx,
    );
    let mut res = if let Some((ref sess_id, req_gen, ref notify)) = cancel_notify {
        tokio::pin!(fetch_fut);
        loop {
            tokio::select! {
                r = &mut fetch_fut => break r,
                _ = notify.notified() => {
                    if state.stream_engine.is_session_generation_obsolete(&tenant_id, sess_id, req_gen).await {
                        state.chunks_cancelled.fetch_add(1, Ordering::Relaxed);
                        guard.finished = true;
                        return Err((StatusCode::CONFLICT, "Stream request cancelled by newer seek".to_string()));
                    }
                }
            }
        }
    } else {
        fetch_fut.await
    };

    // retry once if a concurrent re-register swapped the sender runner mid-flight
    if let Err(ref e) = res {
        if is_runner_dropped_error(e)
            && state
                .pool
                .is_runner_alive(&tenant_id, selected_idx, is_express)
                .await
        {
            if let Some((fresh_client, fresh_handle)) = state
                .pool
                .get_scoped_lane_client_and_handle(&tenant_id, selected_idx, is_express)
                .await
            {
                let retry_fut = state.stream_engine.fetch_chunk_with_handle(
                    &fresh_client,
                    fresh_handle.as_ref(),
                    &tenant_id,
                    payload.dc_id,
                    payload.doc_id,
                    payload.access_hash,
                    file_ref,
                    payload.offset,
                    payload.limit,
                    effective_prio,
                    selected_idx,
                );
                res = if let Some((ref sess_id, req_gen, ref notify)) = cancel_notify {
                    tokio::pin!(retry_fut);
                    loop {
                        tokio::select! {
                            r = &mut retry_fut => break r,
                            _ = notify.notified() => {
                                if state.stream_engine.is_session_generation_obsolete(&tenant_id, sess_id, req_gen).await {
                                    state.chunks_cancelled.fetch_add(1, Ordering::Relaxed);
                                    guard.finished = true;
                                    return Err((StatusCode::CONFLICT, "Stream request cancelled by newer seek".to_string()));
                                }
                            }
                        }
                    }
                } else {
                    retry_fut.await
                };
            }
        }
    }
    guard.finished = true;

    let bytes = match res {
        Ok(b) => {
            let elapsed_ms = t0.elapsed().as_millis() as u64;
            state.chunks_completed.fetch_add(1, Ordering::Relaxed);
            state
                .bytes_delivered
                .fetch_add(b.len() as u64, Ordering::Relaxed);
            state
                .total_latency_ms
                .fetch_add(elapsed_ms, Ordering::Relaxed);
            b
        }
        Err(e) => {
            let is_timeout = e.contains("timed out") || e.contains("Timeout");
            if is_timeout {
                state.chunks_timed_out.fetch_add(1, Ordering::Relaxed);
            } else {
                state.chunks_failed.fetch_add(1, Ordering::Relaxed);
            }
            let status = if e.contains("FLOOD_WAIT")
                || e.contains("FLOOD_PREMIUM_WAIT")
                || e.contains("code: 420")
            {
                StatusCode::TOO_MANY_REQUESTS
            } else if e.contains("FILE_REFERENCE_EXPIRED") || e.contains("INVALID_CHUNK_BOUNDS") {
                StatusCode::BAD_REQUEST
            } else if is_runner_dropped_error(&e) {
                StatusCode::SERVICE_UNAVAILABLE
            } else {
                StatusCode::BAD_GATEWAY
            };
            return Err((status, e));
        }
    };

    let resp = Response::builder()
        .status(StatusCode::OK)
        .header("Content-Type", "application/octet-stream")
        .header("Content-Length", bytes.len().to_string())
        .body(axum::body::Body::from(bytes))
        .map_err(|e| (StatusCode::INTERNAL_SERVER_ERROR, e.to_string()))?;

    Ok(resp)
}

async fn cancel_stream_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<CancelStreamRequest>,
) -> impl IntoResponse {
    let tenant_id = normalize_tenant_id(payload.tenant_id.as_deref());
    state
        .stream_engine
        .cancel_session_before(&tenant_id, &payload.session_id, payload.min_generation)
        .await;
    Json(serde_json::json!({ "success": true }))
}

async fn prewarm_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<PrewarmRequest>,
) -> impl IntoResponse {
    if payload.file_size <= 0 {
        return StatusCode::BAD_REQUEST;
    }
    let tenant_id = normalize_tenant_id(payload.tenant_id.as_deref());
    let file_ref = match BASE64_STD.decode(&payload.file_reference_b64) {
        Ok(r) => r,
        Err(_) => return StatusCode::BAD_REQUEST,
    };

    let indices = state.pool.scoped_indices(&tenant_id).await;
    if indices.is_empty() {
        return StatusCode::SERVICE_UNAVAILABLE;
    }

    let selected_idx = if let Some(idx) = payload.account_idx {
        if !indices.contains(&idx) {
            return StatusCode::BAD_REQUEST;
        }
        idx
    } else {
        indices[0]
    };

    if state
        .pacer
        .is_account_cooling_scoped(&tenant_id, selected_idx)
        .await
    {
        return StatusCode::TOO_MANY_REQUESTS;
    }

    let prewarm_prio = StreamPriority::High;

    if let Some(client) = state
        .pool
        .get_scoped_lane_client(
            &tenant_id,
            selected_idx,
            prewarm_prio == StreamPriority::High,
        )
        .await
    {
        state
            .stream_engine
            .prewarm_header_and_tail(
                &client,
                &tenant_id,
                payload.dc_id,
                payload.doc_id,
                payload.access_hash,
                file_ref,
                payload.file_size,
                selected_idx,
                prewarm_prio,
            )
            .await;
        StatusCode::ACCEPTED
    } else {
        StatusCode::INTERNAL_SERVER_ERROR
    }
}

async fn ensure_dc_authed_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<EnsureDcAuthedRequest>,
) -> Result<impl IntoResponse, (StatusCode, String)> {
    let tenant_id = normalize_tenant_id(payload.tenant_id.as_deref());
    let indices = state.pool.scoped_indices(&tenant_id).await;
    if indices.is_empty() {
        return Err((
            StatusCode::SERVICE_UNAVAILABLE,
            "No Telegram sessions registered".to_string(),
        ));
    }
    let selected_idx = if let Some(idx) = payload.account_idx {
        if !indices.contains(&idx) {
            return Err((
                StatusCode::BAD_REQUEST,
                format!("Requested account index {idx} is not registered for tenant {tenant_id}"),
            ));
        }
        idx
    } else {
        indices[0]
    };
    if state
        .pacer
        .is_account_cooling_scoped(&tenant_id, selected_idx)
        .await
    {
        return Err((
            StatusCode::TOO_MANY_REQUESTS,
            format!("Account {selected_idx} is cooling down"),
        ));
    }
    let client = state
        .pool
        .get_scoped_lane_client(&tenant_id, selected_idx, false)
        .await
        .ok_or((
            StatusCode::BAD_REQUEST,
            format!("Client unavailable for account index {selected_idx}"),
        ))?;

    match state
        .stream_engine
        .ensure_dc_authed(&client, &tenant_id, selected_idx, payload.dc_id)
        .await
    {
        Ok(()) => Ok(Json(serde_json::json!({
            "status": "authed",
            "dc_id": payload.dc_id,
            "account_idx": selected_idx
        }))),
        Err(e) => {
            let status = if e.contains("FLOOD_WAIT") || e.contains("FLOOD_PREMIUM_WAIT") {
                StatusCode::TOO_MANY_REQUESTS
            } else {
                StatusCode::BAD_GATEWAY
            };
            Err((status, e))
        }
    }
}

async fn upload_part_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<UploadPartRequest>,
) -> Result<StatusCode, (StatusCode, String)> {
    let tenant_id = normalize_tenant_id(payload.tenant_id.as_deref());
    let raw_bytes = BASE64_STD
        .decode(&payload.bytes_b64)
        .map_err(|e| (StatusCode::BAD_REQUEST, format!("Invalid base64: {e}")))?;

    if raw_bytes.is_empty() || raw_bytes.len() > 512 * 1024 {
        return Err((
            StatusCode::BAD_REQUEST,
            format!(
                "INVALID_PART_SIZE: payload {} bytes exceeds 512 KB cap",
                raw_bytes.len()
            ),
        ));
    }

    if payload.file_part < 0 || payload.file_total_parts <= 0 {
        return Err((
            StatusCode::BAD_REQUEST,
            format!(
                "INVALID_PART_METADATA: file_part={} file_total_parts={}",
                payload.file_part, payload.file_total_parts
            ),
        ));
    }

    let indices = state.pool.scoped_indices(&tenant_id).await;
    if indices.is_empty() {
        return Err((
            StatusCode::SERVICE_UNAVAILABLE,
            "No Telegram sessions registered".to_string(),
        ));
    }

    let selected_idx = if let Some(idx) = payload.account_idx {
        if !indices.contains(&idx) {
            return Err((
                StatusCode::BAD_REQUEST,
                format!(
                    "Requested upload account index {idx} is not registered for tenant {tenant_id}"
                ),
            ));
        }
        idx
    } else {
        indices[0]
    };

    if state
        .pacer
        .is_account_cooling_scoped(&tenant_id, selected_idx)
        .await
    {
        return Err((
            StatusCode::TOO_MANY_REQUESTS,
            format!("Account {selected_idx} is cooling down"),
        ));
    }

    let client = state
        .pool
        .get_scoped_client(&tenant_id, selected_idx)
        .await
        .ok_or((
            StatusCode::BAD_REQUEST,
            format!("Client unavailable for account index {selected_idx}"),
        ))?;

    state
        .upload_engine
        .upload_part(
            &client,
            &tenant_id,
            payload.file_id,
            payload.file_part,
            payload.file_total_parts,
            raw_bytes,
            selected_idx,
            payload.is_big,
        )
        .await
        .map_err(|e| {
            let status = if e.contains("FLOOD_WAIT")
                || e.contains("FLOOD_PREMIUM_WAIT")
                || e.contains("code: 420")
            {
                StatusCode::TOO_MANY_REQUESTS
            } else if e.contains("INVALID_PART_SIZE") {
                StatusCode::BAD_REQUEST
            } else {
                StatusCode::BAD_GATEWAY
            };
            (status, e)
        })?;

    Ok(StatusCode::OK)
}

async fn report_flood_handler(
    State(state): State<Arc<AppState>>,
    Json(payload): Json<ReportFloodRequest>,
) -> StatusCode {
    let tenant_id = normalize_tenant_id(payload.tenant_id.as_deref());
    let indices = state.pool.scoped_indices(&tenant_id).await;
    if !indices.contains(&payload.account_idx) {
        return StatusCode::BAD_REQUEST;
    }
    state
        .pacer
        .report_flood_wait_scoped(&tenant_id, payload.account_idx, payload.seconds)
        .await;
    StatusCode::OK
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    // compare tokens in constant time so bearer auth doesn't leak length/prefix timing
    let len_diff = a.len() ^ b.len();
    let max_len = a.len().max(b.len());
    let mut diff = 0u8;
    for i in 0..max_len {
        let x = if i < a.len() { a[i] } else { 0 };
        let y = if i < b.len() { b[i] } else { 0 };
        diff |= x ^ y;
    }
    len_diff == 0 && diff == 0
}

async fn auth_middleware(
    State(state): State<Arc<AppState>>,
    req: Request,
    next: Next,
) -> Result<Response, StatusCode> {
    let auth_header = req
        .headers()
        .get("Authorization")
        .and_then(|h| h.to_str().ok())
        .unwrap_or("");
    let expected_bearer = format!("Bearer {}", state.auth_token);
    if !constant_time_eq(auth_header.as_bytes(), expected_bearer.as_bytes()) {
        return Err(StatusCode::UNAUTHORIZED);
    }
    Ok(next.run(req).await)
}

pub fn build_app_state(auth_token: String) -> Arc<AppState> {
    // dial back cache and concurrency limits on render's small free-tier memory ceiling
    let is_render_free = std::env::var("DEPLOYMENT_PROFILE")
        .map(|v| v.trim().eq_ignore_ascii_case("render_free"))
        .unwrap_or(false);

    let (pacer, stream_engine, upload_engine) = if is_render_free {
        let p = Arc::new(AntiBanPacer::with_capacity(12.0, 24.0, 16.0));
        let s = Arc::new(StreamEngine::with_limits(Arc::clone(&p), 12, 48, 6));
        let u = Arc::new(UploadEngine::new(Arc::clone(&p), 6));
        (p, s, u)
    } else {
        let p = Arc::new(AntiBanPacer::with_capacity(24.0, 48.0, 32.0));
        let s = Arc::new(StreamEngine::with_limits(Arc::clone(&p), 32, 256, 12));
        let u = Arc::new(UploadEngine::new(Arc::clone(&p), 16));
        (p, s, u)
    };

    Arc::new(AppState {
        pool: MultiAccountSessionPool::new(),
        pacer,
        stream_engine,
        upload_engine,
        request_counter: AtomicUsize::new(0),
        auth_token,
        chunks_requested: AtomicU64::new(0),
        chunks_in_flight: AtomicU64::new(0),
        chunks_completed: AtomicU64::new(0),
        chunks_cancelled: AtomicU64::new(0),
        chunks_timed_out: AtomicU64::new(0),
        chunks_failed: AtomicU64::new(0),
        bytes_delivered: AtomicU64::new(0),
        total_latency_ms: AtomicU64::new(0),
    })
}

pub fn build_router(app_state: Arc<AppState>) -> Router {
    let api_routes = Router::new()
        .route("/status", get(auth_status_handler))
        .route("/session/register", post(register_session_handler))
        .route("/session/unregister", post(unregister_session_handler))
        .route("/stream/chunk", post(fetch_chunk_handler))
        .route("/stream/cancel", post(cancel_stream_handler))
        .route("/stream/prewarm", post(prewarm_handler))
        .route("/stream/ensure_dc_authed", post(ensure_dc_authed_handler))
        .route("/upload/part", post(upload_part_handler))
        .route("/safety/report_flood", post(report_flood_handler))
        .route_layer(middleware::from_fn_with_state(
            Arc::clone(&app_state),
            auth_middleware,
        ));

    Router::new()
        .route("/health", get(health_handler))
        .nest("/api", api_routes)
        .with_state(app_state)
}

#[tokio::main]
async fn main() {
    tracing_subscriber::fmt::init();

    let auth_token_raw = std::env::var("TG_RUST_CORE_AUTH_TOKEN")
        .expect("FATAL: TG_RUST_CORE_AUTH_TOKEN environment variable must be set");
    let auth_token = auth_token_raw.trim().to_string();
    if auth_token.is_empty() {
        panic!("FATAL: TG_RUST_CORE_AUTH_TOKEN cannot be empty");
    }

    let app_state = build_app_state(auth_token);
    let app = build_router(app_state);

    let port = std::env::var("TG_RUST_CORE_PORT")
        .ok()
        .and_then(|v| v.trim().parse::<u16>().ok())
        .unwrap_or(8099);
    let addr = format!("127.0.0.1:{port}");
    let listener = tokio::net::TcpListener::bind(&addr)
        .await
        .expect("Failed to bind tg-rust-core listener");
    println!("tg-rust-core running on http://{addr}");
    axum::serve(listener, app)
        .with_graceful_shutdown(shutdown_signal())
        .await
        .expect("Server failure");
}

async fn shutdown_signal() {
    let ctrl_c = async {
        let _ = tokio::signal::ctrl_c().await;
    };
    #[cfg(unix)]
    let terminate = async {
        if let Ok(mut sig) =
            tokio::signal::unix::signal(tokio::signal::unix::SignalKind::terminate())
        {
            sig.recv().await;
        }
    };
    #[cfg(not(unix))]
    let terminate = std::future::pending::<()>();
    tokio::select! {
        _ = ctrl_c => {}
        _ = terminate => {}
    }
    tracing::info!("tg-rust-core shutting down gracefully");
}

#[cfg(test)]
mod tests {
    use super::*;
    use axum::http::Method;

    #[tokio::test]
    async fn test_constant_time_token_auth_and_routes() {
        let state = build_app_state("secret_test_token".to_string());
        assert!(constant_time_eq(
            b"Bearer secret_test_token",
            b"Bearer secret_test_token"
        ));
        assert!(!constant_time_eq(
            b"Bearer secret_test_token",
            b"Bearer wrong_token_12345"
        ));

        let bad_chunk = fetch_chunk_handler(
            State(Arc::clone(&state)),
            Json(FetchChunkRequest {
                dc_id: 2,
                doc_id: 1,
                access_hash: 2,
                file_reference_b64: BASE64_STD.encode(b"ref"),
                offset: 0,
                limit: -1024,
                priority: None,
                account_idx: None,
                tenant_id: Some("tenant_1".to_string()),
                session_id: None,
                generation: None,
            }),
        )
        .await;
        assert_eq!(bad_chunk.unwrap_err().0, StatusCode::BAD_REQUEST);

        let oversized_chunk = fetch_chunk_handler(
            State(Arc::clone(&state)),
            Json(FetchChunkRequest {
                dc_id: 2,
                doc_id: 1,
                access_hash: 2,
                file_reference_b64: BASE64_STD.encode(b"ref"),
                offset: 0,
                limit: MAX_CHUNK_SIZE_BYTES + 1,
                priority: None,
                account_idx: None,
                tenant_id: Some("tenant_1".to_string()),
                session_id: None,
                generation: None,
            }),
        )
        .await;
        assert_eq!(oversized_chunk.unwrap_err().0, StatusCode::BAD_REQUEST);

        let oversized_upload = upload_part_handler(
            State(Arc::clone(&state)),
            Json(UploadPartRequest {
                file_id: 1,
                file_part: 0,
                file_total_parts: 2,
                bytes_b64: BASE64_STD.encode(vec![1u8; 512 * 1024 + 1]),
                account_idx: None,
                tenant_id: None,
                is_big: true,
            }),
        )
        .await;
        assert_eq!(oversized_upload.unwrap_err().0, StatusCode::BAD_REQUEST);

        let unreg = unregister_session_handler(
            State(Arc::clone(&state)),
            Json(UnregisterSessionRequest {
                account_idx: Some(0),
                tenant_id: Some("tenant_1".to_string()),
            }),
        )
        .await;
        assert_eq!(unreg.0["success"], true);
        let _router = build_router(state);
        assert_eq!(Method::POST.as_str(), "POST");
    }

    #[test]
    fn test_report_flood_request_accepts_int_and_float_seconds() {
        let req_int: ReportFloodRequest =
            serde_json::from_str(r#"{"account_idx":0,"seconds":708}"#).unwrap();
        assert_eq!(req_int.seconds, 708);

        let req_float: ReportFloodRequest =
            serde_json::from_str(r#"{"account_idx":0,"seconds":708.0}"#).unwrap();
        assert_eq!(req_float.seconds, 708);

        let req_frac: ReportFloodRequest =
            serde_json::from_str(r#"{"account_idx":0,"seconds":12.2}"#).unwrap();
        assert_eq!(req_frac.seconds, 13);

        let req_neg: ReportFloodRequest =
            serde_json::from_str(r#"{"account_idx":0,"seconds":-5.0}"#).unwrap();
        assert_eq!(req_neg.seconds, 0);
    }
}
