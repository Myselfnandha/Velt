#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RangeOutcome {
    Full { start: u64, end: u64, status: u16 },
    Partial { start: u64, end: u64, status: u16 },
    Unsatisfiable { content_range: String },
}

/// Parses an HTTP `Range` header according to RFC 9110 Sections 14.1 and 14.2.
pub fn parse_http_range(range_header: Option<&str>, file_size: u64) -> RangeOutcome {
    let raw = match range_header {
        Some(h) if !h.trim().is_empty() => h.trim(),
        _ => {
            let end = file_size.saturating_sub(1);
            return RangeOutcome::Full {
                start: 0,
                end,
                status: 200,
            };
        }
    };

    if file_size == 0 {
        return RangeOutcome::Unsatisfiable {
            content_range: "bytes */0".to_string(),
        };
    }

    if !raw.to_ascii_lowercase().starts_with("bytes=") {
        return RangeOutcome::Unsatisfiable {
            content_range: format!("bytes */{file_size}"),
        };
    }

    let spec = raw[6..].trim();
    if spec.is_empty() {
        return RangeOutcome::Unsatisfiable {
            content_range: format!("bytes */{file_size}"),
        };
    }

    if spec.contains(',') {
        let parts: Vec<&str> = spec
            .split(',')
            .map(|s| s.trim())
            .filter(|s| !s.is_empty())
            .collect();
        if parts.is_empty() {
            return RangeOutcome::Unsatisfiable {
                content_range: format!("bytes */{file_size}"),
            };
        }
        let has_satisfiable = parts
            .iter()
            .any(|part| parse_single_range_spec(part, file_size).is_some());
        if has_satisfiable {
            return RangeOutcome::Full {
                start: 0,
                end: file_size - 1,
                status: 200,
            };
        }
        return RangeOutcome::Unsatisfiable {
            content_range: format!("bytes */{file_size}"),
        };
    }

    match parse_single_range_spec(spec, file_size) {
        Some((start, end)) => RangeOutcome::Partial {
            start,
            end,
            status: 206,
        },
        None => RangeOutcome::Unsatisfiable {
            content_range: format!("bytes */{file_size}"),
        },
    }
}

fn parse_single_range_spec(spec: &str, file_size: u64) -> Option<(u64, u64)> {
    if file_size == 0 {
        return None;
    }
    let dash = spec.find('-')?;
    let left = spec[..dash].trim();
    let right = spec[dash + 1..].trim();

    if left.is_empty() {
        // suffix range (-N) asks for the last N bytes
        if right.is_empty() || !right.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        let suffix_len: u64 = right.parse().ok()?;
        if suffix_len == 0 {
            return None;
        }
        let start = file_size.saturating_sub(suffix_len);
        let end = file_size - 1;
        return Some((start, end));
    }

    if !left.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    let start: u64 = left.parse().ok()?;
    if start >= file_size {
        return None;
    }

    if right.is_empty() {
        return Some((start, file_size - 1));
    }

    if !right.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    let req_end: u64 = right.parse().ok()?;
    if req_end < start {
        return None;
    }
    let end = req_end.min(file_size - 1);
    Some((start, end))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_range_parsing_rfc9110() {
        assert_eq!(
            parse_http_range(None, 5000),
            RangeOutcome::Full {
                start: 0,
                end: 4999,
                status: 200
            }
        );
        assert_eq!(
            parse_http_range(Some(""), 0),
            RangeOutcome::Full {
                start: 0,
                end: 0,
                status: 200
            }
        );
        assert_eq!(
            parse_http_range(Some("bytes=0-"), 0),
            RangeOutcome::Unsatisfiable {
                content_range: "bytes */0".to_string()
            }
        );
        assert_eq!(
            parse_http_range(Some("bytes=100-200"), 5000),
            RangeOutcome::Partial {
                start: 100,
                end: 200,
                status: 206
            }
        );
        assert_eq!(
            parse_http_range(Some("bytes=4500-"), 5000),
            RangeOutcome::Partial {
                start: 4500,
                end: 4999,
                status: 206
            }
        );
        assert_eq!(
            parse_http_range(Some("bytes=4500-99999"), 5000),
            RangeOutcome::Partial {
                start: 4500,
                end: 4999,
                status: 206
            }
        );
        assert_eq!(
            parse_http_range(Some("bytes=-500"), 5000),
            RangeOutcome::Partial {
                start: 4500,
                end: 4999,
                status: 206
            }
        );
        assert_eq!(
            parse_http_range(Some("bytes=-9999"), 5000),
            RangeOutcome::Partial {
                start: 0,
                end: 4999,
                status: 206
            }
        );
        assert_eq!(
            parse_http_range(Some("bytes=5000-"), 5000),
            RangeOutcome::Unsatisfiable {
                content_range: "bytes */5000".to_string()
            }
        );
        assert_eq!(
            parse_http_range(Some("bytes=2000-1000"), 5000),
            RangeOutcome::Unsatisfiable {
                content_range: "bytes */5000".to_string()
            }
        );
        assert_eq!(
            parse_http_range(Some("bytes=0-100, 200-300"), 5000),
            RangeOutcome::Full {
                start: 0,
                end: 4999,
                status: 200
            }
        );
        assert_eq!(
            parse_http_range(Some("bytes=6000-7000, 8000-9000"), 5000),
            RangeOutcome::Unsatisfiable {
                content_range: "bytes */5000".to_string()
            }
        );
    }
}
