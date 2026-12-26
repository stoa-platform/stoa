# STOA Keycloak - Custom theme image
# Based on official Keycloak with the STOA theme (light and dark)
# Theme version: 2.2 - KC 26.8.3 includes Guava 33.7.2-jre (CVE-2026-102554)
# Login theme: parent=keycloak (v1 FreeMarker; self-contained login.ftl/template.ftl)
# Account theme: parent=keycloak.v3 (Account Console of Keycloak 26)
# Mode: production (start --optimized) with PostgreSQL backend (CAB-1955)

# Keycloak 26.8.3 ships RPMs below the patched floors (CAB-2735):
#   sqlite-libs 3.34.1-12.el9_9 (CVE-2026-154739, CVE-2026-154740)
#   glibc       2.34-290.el9_9.2
#   nspr        4.39.0-5.el9_6 and nss* 3.124.0-5.el9_6 (CVE-2026-149235)
# Update them on a full copy of the rootfs so Trivy sees the complete RPM
# inventory. Copy only the checked files and RPM database.
# Remove this stage once an upstream Keycloak digest ships sqlite-libs >= 3.34.1-13.el9_9,
# glibc >= 2.34-290.el9_9.3, nspr >= 4.39.0-8.el9_8 and nss* >= 3.124.0-8.el9_8.
FROM registry.access.redhat.com/ubi9/ubi:9.9@sha256:3fe9cb1e41ae96bc810fd250c173acc5ec8e4fca154f9888c8d5f33b37d80bb4 AS sqlite-update

ARG SQLITE_LIBS_VERSION=3.34.1-13.el9_9
# UBI replaces older glibc, nspr and nss builds. Upgrade by name and check the installed RPMs.
ARG GLIBC_MIN_VERSION=2.34-290.el9_9.3
ARG NSPR_MIN_VERSION=4.39.0-8.el9_8
ARG NSS_MIN_VERSION=3.124.0-8.el9_8
COPY --from=quay.io/keycloak/keycloak:26.8.3@sha256:d4b6ba7b426d96b94d4b47d631d6eaa435c86a4857785491522aec92c51bc222 / /mnt/rootfs
RUN set -eu; \
    rpm --root /mnt/rootfs -qa --qf '%{NAME} %{VERSION}-%{RELEASE}\n' | grep -v -e '^sqlite-libs ' -e '^glibc ' -e '^glibc-common ' -e '^glibc-langpack-en ' -e '^nspr ' -e '^nss ' -e '^nss-softokn ' -e '^nss-softokn-freebl ' -e '^nss-sysinit ' -e '^nss-util ' -e '^gpg-pubkey ' | sort > /tmp/before; \
    dnf upgrade -y --installroot /mnt/rootfs --releasever 9 --nodocs \
        --setopt install_weak_deps=false "sqlite-libs-${SQLITE_LIBS_VERSION}" \
        glibc glibc-common glibc-langpack-en \
        nspr nss nss-softokn nss-softokn-freebl nss-sysinit nss-util; \
    dnf clean all --installroot /mnt/rootfs; \
    rpm --root /mnt/rootfs -qa --qf '%{NAME} %{VERSION}-%{RELEASE}\n' | grep -v -e '^sqlite-libs ' -e '^glibc ' -e '^glibc-common ' -e '^glibc-langpack-en ' -e '^nspr ' -e '^nss ' -e '^nss-softokn ' -e '^nss-softokn-freebl ' -e '^nss-sysinit ' -e '^nss-util ' -e '^gpg-pubkey ' | sort > /tmp/after; \
    # Only sqlite-libs and the glibc, nspr and nss packages listed above may change (plus the
    # imported Red Hat signing keys): the runtime image copies nothing else from this stage.
    test "$(sha256sum < /tmp/before)" = "$(sha256sum < /tmp/after)"; \
    test "$(rpm --root /mnt/rootfs -q --qf '%{VERSION}-%{RELEASE}' sqlite-libs)" = "${SQLITE_LIBS_VERSION}"; \
    for p in glibc glibc-common glibc-langpack-en; do \
        version="$(rpm --root /mnt/rootfs -q --qf '%{VERSION}-%{RELEASE}' "$p")"; \
        test "$(rpm --eval "%{lua:print(rpm.vercmp('$version', os.getenv('GLIBC_MIN_VERSION')))}")" -ge 0; \
    done; \
    for p in nspr nss nss-softokn nss-softokn-freebl nss-sysinit nss-util; do \
        case "$p" in nspr) floor="${NSPR_MIN_VERSION}" ;; *) floor="${NSS_MIN_VERSION}" ;; esac; \
        version="$(rpm --root /mnt/rootfs -q --qf '%{VERSION}-%{RELEASE}' "$p")"; \
        test "$(rpm --eval "%{lua:print(rpm.vercmp('$version', '$floor'))}")" -ge 0; \
    done; \
    test -f /mnt/rootfs/usr/lib64/libsqlite3.so.0.8.6; \
    # Stage the files owned by the glibc, nspr and nss packages (no directories, no ghost files),
    # with their parent directories resolved through the usr-merge symlinks. Files that
    # the base image does not ship (excluded locales) are skipped.
    rpm --root /mnt/rootfs -q --qf '[%{FILEMODES:perms} %{FILENAMES} %{FILEFLAGS:fflags}\n]' glibc glibc-common glibc-langpack-en \
        nspr nss nss-softokn nss-softokn-freebl nss-sysinit nss-util \
        | awk '$1 !~ /^d/ && $3 !~ /g/ {print $2}' | sort -u > /tmp/patched-files; \
    mkdir -p /mnt/patched-out; \
    while read -r f; do \
        rd="$(cd "/mnt/rootfs$(dirname "$f")" 2>/dev/null && pwd -P)" || continue; \
        case "$rd" in /mnt/rootfs/*) rd="${rd#/mnt/rootfs}" ;; *) echo "unexpected path: $f" >&2; exit 1 ;; esac; \
        if [ -e "/mnt/rootfs$rd/$(basename "$f")" ] || [ -L "/mnt/rootfs$rd/$(basename "$f")" ]; then \
            mkdir -p "/mnt/patched-out$rd"; \
            cp -a "/mnt/rootfs$rd/$(basename "$f")" "/mnt/patched-out$rd/"; \
        fi; \
    done < /tmp/patched-files; \
    test -e /mnt/patched-out/usr/lib64/libc.so.6; \
    test -e /mnt/patched-out/usr/lib64/ld-linux-x86-64.so.2; \
    test -e /mnt/patched-out/usr/lib64/libnspr4.so; \
    test -e /mnt/patched-out/usr/lib64/libnss3.so

FROM quay.io/keycloak/keycloak:26.8.3@sha256:d4b6ba7b426d96b94d4b47d631d6eaa435c86a4857785491522aec92c51bc222 AS builder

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
FROM quay.io/keycloak/keycloak:26.8.3@sha256:d4b6ba7b426d96b94d4b47d631d6eaa435c86a4857785491522aec92c51bc222

# Preserve the project distribution notices in the runtime image.
COPY LICENSE NOTICE /usr/share/licenses/stoa/

# Copy built providers and themes
COPY --from=builder /opt/keycloak/ /opt/keycloak/

# Patched sqlite-libs, glibc, nspr and nss files, and the matching rpm database (CAB-2735, see sqlite-update).
COPY --from=sqlite-update /mnt/rootfs/usr/lib64/libsqlite3.so.0.8.6 /usr/lib64/libsqlite3.so.0.8.6
COPY --from=sqlite-update /mnt/patched-out/ /
COPY --from=sqlite-update /mnt/rootfs/var/lib/rpm/ /var/lib/rpm/

ENTRYPOINT ["/opt/keycloak/bin/kc.sh"]
