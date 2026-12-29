//! Private copy of the last snapshot, so that a restart works without the control plane.

use super::{SnapshotError, MAX_BYTES};
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::path::Path;
use uuid::Uuid;

/// Read the saved snapshot. `None` means that there is no file.
///
/// The hash has no key: whoever can write the file can forge a valid snapshot. The
/// checks use the open file, which cannot be swapped in between.
pub(super) fn read(path: &Path) -> Result<Option<Vec<u8>>, SnapshotError> {
    let mut options = OpenOptions::new();
    options.read(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        // Neither follow a link nor wait for the writer of a named pipe.
        options.custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK);
    }
    let file = match options.open(path) {
        Ok(file) => file,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(None),
        #[cfg(unix)]
        Err(error) if error.raw_os_error() == Some(libc::ELOOP) => {
            return Err(SnapshotError::UnsafeFile)
        }
        Err(error) => return Err(SnapshotError::NotRead(error.kind())),
    };
    let metadata = file.metadata();
    if !metadata.is_ok_and(|metadata| is_private(&metadata)) {
        return Err(SnapshotError::UnsafeFile);
    }
    let mut body = Vec::new();
    // One more byte than allowed is enough to notice an oversized file.
    file.take(MAX_BYTES as u64 + 1)
        .read_to_end(&mut body)
        .map_err(|error| SnapshotError::NotRead(error.kind()))?;
    Ok(Some(body))
}

fn is_private(metadata: &fs::Metadata) -> bool {
    #[cfg(unix)]
    // SAFETY: geteuid has no arguments or preconditions.
    let safe = private_for(metadata, unsafe { libc::geteuid() });
    #[cfg(not(unix))]
    let safe = true;
    safe && metadata.is_file()
}

#[cfg(unix)]
fn private_for(metadata: &fs::Metadata, uid: u32) -> bool {
    use std::os::unix::fs::MetadataExt;
    metadata.mode() & 0o077 == 0 && metadata.uid() == uid
}

/// Replace the saved snapshot. The previous one stays whole until the rename.
pub(super) fn write(path: &Path, body: &[u8]) -> io::Result<()> {
    let parent = path
        .parent()
        .filter(|dir| !dir.as_os_str().is_empty())
        .unwrap_or(Path::new("."));
    let temporary = parent.join(format!(".subscriptions-{}.tmp", Uuid::new_v4()));
    let mut options = OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut file = options.open(&temporary)?;
    let written = file.write_all(body).and_then(|()| file.sync_all());
    drop(file);
    if let Err(error) = written.and_then(|()| fs::rename(&temporary, path)) {
        let _ = fs::remove_file(&temporary);
        return Err(error);
    }
    // The rename is done. Flush the directory entry where it is supported.
    #[cfg(unix)]
    if let Err(error) = File::open(parent).and_then(|dir| dir.sync_all()) {
        tracing::warn!(kind = ?error.kind(), "Could not flush the subscription snapshot directory");
    }
    Ok(())
}

#[cfg(unix)]
#[test]
fn regression_cab3221_foreign_owner_is_unsafe() {
    let f = tempfile::tempfile().unwrap();
    let metadata = f.metadata().unwrap();
    use std::os::unix::fs::MetadataExt;
    assert!(!private_for(&metadata, metadata.uid().wrapping_add(1)));
}
