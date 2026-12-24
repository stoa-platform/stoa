//! Upstream URL assembly for dynamic routes.

use url::Url;

use super::credentials::url_origin;

/// Encoded path syntax left after the single decoding done for route matching.
/// Another decoder downstream could give it a different meaning.
const ENCODED_SYNTAX: [&str; 7] = ["%23", "%25", "%2e", "%2f", "%3b", "%3f", "%5c"];

fn is_ambiguous(path: &str) -> bool {
    let lower = path.to_ascii_lowercase();
    path.chars()
        .any(|c| c.is_control() || matches!(c, '\\' | '?' | '#'))
        // Some servers drop path parameters before resolving dot segments.
        || path
            .split('/')
            .any(|segment| matches!(segment.split(';').next(), Some("." | "..")))
        || ENCODED_SYNTAX.iter().any(|form| lower.contains(form))
}

/// Append the decoded `rest` of a request path to `backend`, segment by segment.
///
/// `None` when the path is ambiguous or when `backend` is not a plain base URL.
/// The scheme, host and port always come from `backend`.
pub(super) fn assemble(backend: &str, rest: &str, query: Option<&str>) -> Option<String> {
    if is_ambiguous(rest) {
        return None;
    }
    let mut target = Url::parse(backend).ok()?;
    if !target.username().is_empty() || target.password().is_some() {
        return None;
    }
    let mut segments = target.path_segments_mut().ok()?;
    segments.pop_if_empty();
    if !rest.is_empty() {
        segments.extend(rest.strip_prefix('/').unwrap_or(rest).split('/'));
    }
    drop(segments);
    if let Some(query) = query {
        let merged = match target.query() {
            Some(base) => format!("{base}&{query}"),
            None => query.to_string(),
        };
        target.set_query(Some(&merged));
    }
    // Credentials are resolved for this URL only: recheck its origin.
    (url_origin(target.as_str()) == url_origin(backend)).then(|| target.into())
}

#[cfg(test)]
mod tests {
    use super::assemble;

    #[test]
    fn regression_target_keeps_the_backend_origin() {
        let backend = "https://backend.test:8443/v1";
        for rest in [
            "@b.test/x",
            ".b.test",
            ":81/x",
            "//b.test",
            "https://b.test",
        ] {
            let target = assemble(backend, rest, Some("n=//b.test")).unwrap();
            assert!(
                target.starts_with("https://backend.test:8443/v1/"),
                "{rest}"
            );
        }
        for backend in ["https://user@backend.test", "https://:pw@backend.test"] {
            assert!(assemble(backend, "/x", None).is_none(), "{backend}");
        }
    }
}
