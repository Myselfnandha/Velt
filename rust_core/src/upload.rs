use crate::safety::AntiBanPacer;
use grammers_client::Client;
use grammers_tl_types as tl;
use std::sync::Arc;
use tokio::sync::Semaphore;

pub struct UploadEngine {
    pacer: Arc<AntiBanPacer>,
    upload_semaphore: Arc<Semaphore>,
}

impl UploadEngine {
    pub fn new(pacer: Arc<AntiBanPacer>, max_concurrent_parts: usize) -> Self {
        Self {
            pacer,
            upload_semaphore: Arc::new(Semaphore::new(max_concurrent_parts)),
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub async fn upload_part(
        &self,
        client: &Client,
        tenant_id: &str,
        file_id: i64,
        file_part: i32,
        file_total_parts: i32,
        bytes: Vec<u8>,
        account_idx: usize,
        is_big: bool,
    ) -> Result<bool, String> {
        let bytes_len = bytes.len();
        if bytes_len == 0 || bytes_len > 512 * 1024 {
            return Err(format!(
                "INVALID_PART_SIZE: part size {bytes_len} must be within 1..=524288 bytes"
            ));
        }
        if self
            .pacer
            .is_account_cooling_scoped(tenant_id, account_idx)
            .await
        {
            return Err(format!(
                "FLOOD_WAIT_COOLDOWN: Account {account_idx} is cooling down"
            ));
        }

        // wait on the per-account pacer before holding a global upload permit
        self.pacer
            .wait_for_slot_scoped(tenant_id, account_idx, bytes_len, false)
            .await;

        let _permit = self
            .upload_semaphore
            .acquire()
            .await
            .map_err(|e| e.to_string())?;

        let invoke_res = if is_big {
            let req = tl::functions::upload::SaveBigFilePart {
                file_id,
                file_part,
                file_total_parts,
                bytes,
            };
            tokio::time::timeout(std::time::Duration::from_secs(25), client.invoke(&req)).await
        } else {
            let req = tl::functions::upload::SaveFilePart {
                file_id,
                file_part,
                bytes,
            };
            tokio::time::timeout(std::time::Duration::from_secs(25), client.invoke(&req)).await
        };

        let res = match invoke_res {
            Ok(Ok(ok)) => ok,
            Ok(Err(e)) => {
                let err_str = format!("{e:?}");
                if err_str.contains("FLOOD_WAIT") || err_str.contains("FLOOD_PREMIUM_WAIT") {
                    let wait_secs = extract_upload_flood_wait_secs(&err_str).unwrap_or(2);
                    self.pacer
                        .report_flood_wait_scoped(tenant_id, account_idx, wait_secs)
                        .await;
                    return Err(format!("FLOOD_WAIT_{wait_secs}: {err_str}"));
                }
                return Err(format!("MTProto SaveFilePart error: {err_str}"));
            }
            Err(_) => return Err("MTProto SaveFilePart timed out after 25s".to_string()),
        };

        self.pacer
            .report_success_scoped(tenant_id, account_idx, bytes_len)
            .await;
        Ok(res)
    }
}

fn extract_upload_flood_wait_secs(err_str: &str) -> Option<u64> {
    // share the anchored parser with streaming so random error digits aren't misread
    tg_core_common::extract_flood_wait_secs(err_str)
}
