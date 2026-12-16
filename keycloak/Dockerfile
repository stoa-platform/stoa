# STOA Keycloak - Custom theme image
# Based on official Keycloak with STOA dark theme
# Theme version: 2.2 - KC 26.8.2 upgrade (CVE fixes; 26.6 line ended at 26.6.4)
# sqlite-libs and glibc patched from UBI9 until upstream ships fixed versions (CAB-2735)
# Login theme: parent=keycloak (v1 FreeMarker; self-contained login.ftl/template.ftl)
# Account theme: parent=keycloak.v2 (current)
# Mode: production (start --optimized) with PostgreSQL backend (CAB-1955)

# CAB-2735: the pinned Keycloak base still ships sqlite-libs 3.34.1-11.el9_8
# (CVE-2026-119373, CVE-2026-119379, CVE-2026-119586, fixed in 3.34.1-12.el9_9).
# It also still ships glibc, glibc-common and glibc-langpack-en 2.34-290.el9_9
# (CVE-2026-136270, CVE-2026-84243, fixed in 2.34-290.el9_9.2).
# Upgrade them from the UBI9 repositories on a full copy of the Keycloak rootfs, so
# the rpm database keeps every other package visible to Trivy, then copy only the
# files owned by the upgraded packages and the rpm database into the runtime image.
# Remove this stage once an upstream Keycloak digest ships sqlite-libs >= 3.34.1-12.el9_9
# and glibc >= 2.34-290.el9_9.3.
FROM registry.access.redhat.com/ubi9/ubi:9.9@sha256:3fe9cb1e41ae96bc810fd250c173acc5ec8e4fca154f9888c8d5f33b37d80bb4 AS sqlite-update

ARG SQLITE_LIBS_VERSION=3.34.1-12.el9_9
# UBI replaces older glibc builds. Upgrade by name and check the installed RPMs.
ARG GLIBC_MIN_VERSION=2.34-290.el9_9.3
COPY --from=quay.io/keycloak/keycloak:26.8.2@sha256:7e66a96e4739239070aeaf72e4c5decf0f7f682cfc725b9f7ea2b336eaba38b3 / /mnt/rootfs
RUN set -eu; \
    rpm --root /mnt/rootfs -qa --qf '%{NAME} %{VERSION}-%{RELEASE}\n' | grep -v -e '^sqlite-libs ' -e '^glibc ' -e '^glibc-common ' -e '^glibc-langpack-en ' -e '^gpg-pubkey ' | sort > /tmp/before; \
    dnf upgrade -y --installroot /mnt/rootfs --releasever 9 --nodocs \
        --setopt install_weak_deps=false "sqlite-libs-${SQLITE_LIBS_VERSION}" \
        glibc glibc-common glibc-langpack-en; \
    dnf clean all --installroot /mnt/rootfs; \
    rpm --root /mnt/rootfs -qa --qf '%{NAME} %{VERSION}-%{RELEASE}\n' | grep -v -e '^sqlite-libs ' -e '^glibc ' -e '^glibc-common ' -e '^glibc-langpack-en ' -e '^gpg-pubkey ' | sort > /tmp/after; \
    # Only sqlite-libs, glibc, glibc-common and glibc-langpack-en may change (plus the
    # imported Red Hat signing keys): the runtime image copies nothing else from this stage.
    test "$(sha256sum < /tmp/before)" = "$(sha256sum < /tmp/after)"; \
    test "$(rpm --root /mnt/rootfs -q --qf '%{VERSION}-%{RELEASE}' sqlite-libs)" = "${SQLITE_LIBS_VERSION}"; \
    for p in glibc glibc-common glibc-langpack-en; do \
        version="$(rpm --root /mnt/rootfs -q --qf '%{VERSION}-%{RELEASE}' "$p")"; \
        test "$(rpm --eval "%{lua:print(rpm.vercmp('$version', os.getenv('GLIBC_MIN_VERSION')))}")" -ge 0; \
    done; \
    test -f /mnt/rootfs/usr/lib64/libsqlite3.so.0.8.6; \
    # Stage the files owned by the three glibc packages (no directories, no ghost files),
    # with their parent directories resolved through the usr-merge symlinks. Files that
    # the base image does not ship (excluded locales) are skipped.
    rpm --root /mnt/rootfs -q --qf '[%{FILEMODES:perms} %{FILENAMES} %{FILEFLAGS:fflags}\n]' glibc glibc-common glibc-langpack-en \
        | awk '$1 !~ /^d/ && $3 !~ /g/ {print $2}' | sort -u > /tmp/glibc-files; \
    mkdir -p /mnt/glibc-out; \
    while read -r f; do \
        rd="$(cd "/mnt/rootfs$(dirname "$f")" 2>/dev/null && pwd -P)" || continue; \
        case "$rd" in /mnt/rootfs/*) rd="${rd#/mnt/rootfs}" ;; *) echo "unexpected path: $f" >&2; exit 1 ;; esac; \
        if [ -e "/mnt/rootfs$rd/$(basename "$f")" ] || [ -L "/mnt/rootfs$rd/$(basename "$f")" ]; then \
            mkdir -p "/mnt/glibc-out$rd"; \
            cp -a "/mnt/rootfs$rd/$(basename "$f")" "/mnt/glibc-out$rd/"; \
        fi; \
    done < /tmp/glibc-files; \
    test -e /mnt/glibc-out/usr/lib64/libc.so.6; \
    test -e /mnt/glibc-out/usr/lib64/ld-linux-x86-64.so.2

FROM quay.io/keycloak/keycloak:26.8.2@sha256:7e66a96e4739239070aeaf72e4c5decf0f7f682cfc725b9f7ea2b336eaba38b3 AS builder

# Copy STOA theme (invalidate cache on theme changes)
COPY themes/stoa /opt/keycloak/themes/stoa

# Configure for PostgreSQL + production mode
ENV KC_DB=postgres
ENV KC_HEALTH_ENABLED=true
ENV KC_HTTP_ENABLED=true
ENV KC_FEATURES=token-exchange,dpop,par

# Build optimized image
RUN /opt/keycloak/bin/kc.sh build

# Application version baked at build time. docker-publish passes the release
# tag version; manual or local builds default to 0.0.0-dev.
ARG APP_VERSION=0.0.0-dev
RUN printf '%s\n' "${APP_VERSION}" | { read -r version || true; printf '%s\n' "${version:-0.0.0-dev}"; } > /opt/keycloak/stoa-version.txt

# Production image
FROM quay.io/keycloak/keycloak:26.8.2@sha256:7e66a96e4739239070aeaf72e4c5decf0f7f682cfc725b9f7ea2b336eaba38b3

# Preserve the project distribution notices in the runtime image.
COPY LICENSE NOTICE /usr/share/licenses/stoa/

# Copy built providers and themes
COPY --from=builder /opt/keycloak/ /opt/keycloak/

# Patched sqlite-libs and glibc files, and the matching rpm database (CAB-2735, see sqlite-update).
COPY --from=sqlite-update /mnt/rootfs/usr/lib64/libsqlite3.so.0.8.6 /usr/lib64/libsqlite3.so.0.8.6
COPY --from=sqlite-update /mnt/glibc-out/ /
COPY --from=sqlite-update /mnt/rootfs/var/lib/rpm/ /var/lib/rpm/

ENTRYPOINT ["/opt/keycloak/bin/kc.sh"]
