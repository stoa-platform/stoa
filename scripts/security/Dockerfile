# CAB-2071 phase 3: bake openssl + curl + coreutils into the image so the
# CronJob no longer has to `apk add` at runtime — that path was failing with
# "Permission denied" once the container ran with `capabilities.drop: [ALL]`.
#
# The actual probe script (`tls-cert-check.sh`) is mounted from the
# `security-scripts` ConfigMap in `stoa-system`, so the image only ships the
# tools — keeps script iteration cheap (kubectl apply on the ConfigMap, no
# image rebuild).
# Alpine 3.21 reached end of support on 2026-11-01; 3.24 is the current
# stable branch (CAB-2353).
FROM alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf

# Preserve the project distribution notices in the runtime image.
COPY LICENSE NOTICE /usr/share/licenses/stoa/

RUN apk upgrade --no-cache \
    && apk add --no-cache openssl curl coreutils

USER 65532

ENTRYPOINT []
CMD ["sh", "-c", "echo 'tls-cert-monitor: ready (override CMD with /scripts/tls-cert-check.sh)'"]
