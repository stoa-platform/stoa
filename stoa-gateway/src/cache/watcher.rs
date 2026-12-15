//! File Watcher for Prompt Cache Invalidation (CAB-1123 Phase 2)
//!
//! Watches a directory for file changes and invalidates the prompt cache
//! when knowledge base files are modified. Uses `notify` crate (blocking I/O)
//! wrapped in `tokio::task::spawn_blocking`.

use std::path::Path;
use std::sync::Arc;

use notify::{Event, EventKind, RecursiveMode, Watcher};
use tracing::{info, warn};

use super::PromptCache;

fn should_invalidate(kind: &EventKind) -> bool {
    matches!(
        kind,
        EventKind::Modify(_) | EventKind::Remove(_) | EventKind::Create(_)
    )
}

/// Spawn a background file watcher that clears the prompt cache on file changes.
///
/// Tolerates missing directories (logs a warning, doesn't panic).
/// Runs in a blocking thread since `notify` is synchronous.
pub fn spawn_cache_file_watcher(watch_dir: String, cache: Arc<PromptCache>) {
    let path = Path::new(&watch_dir);
    if !path.exists() {
        warn!(
            dir = %watch_dir,
            "Prompt cache watch directory does not exist — watcher disabled"
        );
        return;
    }

    info!(dir = %watch_dir, "Starting prompt cache file watcher");

    tokio::task::spawn_blocking(move || {
        let cache = cache;
        let (tx, rx) = std::sync::mpsc::channel::<notify::Result<Event>>();

        let mut watcher = match notify::recommended_watcher(tx) {
            Ok(w) => w,
            Err(e) => {
                warn!(error = %e, "Failed to create file watcher");
                return;
            }
        };

        if let Err(e) = watcher.watch(Path::new(&watch_dir), RecursiveMode::Recursive) {
            warn!(error = %e, dir = %watch_dir, "Failed to watch directory");
            return;
        }

        for event in rx {
            match event {
                Ok(event) => {
                    if should_invalidate(&event.kind) {
                        info!(
                            paths = ?event.paths,
                            "File change detected — invalidating prompt cache"
                        );
                        cache.clear();
                    }
                }
                Err(e) => {
                    warn!(error = %e, "File watcher error");
                }
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use std::time::Duration;

    use notify::event::{AccessKind, CreateKind, ModifyKind, RemoveKind};
    use tempfile::TempDir;
    use tokio::runtime::Builder;
    use tokio::time::{sleep, timeout};

    use super::*;
    use crate::cache::PromptCacheConfig;

    #[test]
    fn invalidates_only_on_create_modify_and_remove() {
        assert!(should_invalidate(&EventKind::Create(CreateKind::File)));
        assert!(should_invalidate(&EventKind::Modify(ModifyKind::Any)));
        assert!(should_invalidate(&EventKind::Remove(RemoveKind::File)));
        assert!(!should_invalidate(&EventKind::Access(AccessKind::Any)));
        assert!(!should_invalidate(&EventKind::Any));
        assert!(!should_invalidate(&EventKind::Other));
    }

    #[test]
    fn missing_directory_leaves_cache_untouched() {
        let dir = TempDir::new().expect("create temporary directory");
        let missing_dir = dir.path().join("missing");
        let cache = Arc::new(PromptCache::new(PromptCacheConfig::default()));
        cache.put("greeting".into(), "Hello!".into());

        spawn_cache_file_watcher(missing_dir.to_str().unwrap().into(), Arc::clone(&cache));

        assert_eq!(cache.list_keys(), ["greeting"]);
    }

    #[test]
    fn file_change_clears_prompt_cache() {
        let dir = TempDir::new().expect("create temporary directory");
        let watch_dir = dir.path().to_str().unwrap().to_owned();
        let file = dir.path().join("greeting.txt");
        let cache = Arc::new(PromptCache::new(PromptCacheConfig::default()));
        cache.put("greeting".into(), "Hello!".into());

        let runtime = Builder::new_multi_thread()
            .enable_all()
            .build()
            .expect("create Tokio runtime");
        let invalidation = runtime.block_on(async {
            spawn_cache_file_watcher(watch_dir, Arc::clone(&cache));
            timeout(Duration::from_secs(10), async {
                let keys_before_write = cache.list_keys();
                loop {
                    // Retry the write because the watcher registers asynchronously.
                    tokio::fs::write(&file, "Updated greeting").await?;
                    sleep(Duration::from_millis(50)).await;
                    if cache.list_keys().is_empty() {
                        break Ok::<_, std::io::Error>(keys_before_write);
                    }
                }
            })
            .await
        });

        // The watcher runs in a blocking task for the lifetime of the process.
        runtime.shutdown_background();
        let keys_before_write = invalidation
            .expect("file changes did not clear the prompt cache within 10 seconds")
            .expect("write watched file");
        assert_eq!(keys_before_write, ["greeting"]);
    }
}
