{{/*
# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
*/}}

{{/* Reserve space for the bootstrap and headless suffixes. */}}
{{- define "stoa-platform.envoyConnect.name" -}}
{{- printf "%s-envoy-connect" (include "stoa-platform.fullname" . | trunc 39 | trimSuffix "-") -}}
{{- end -}}

{{- define "stoa-platform.envoyConnect.selector" -}}
app.kubernetes.io/name: envoy-connect
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "stoa-platform.envoyConnect.labels" -}}
app.kubernetes.io/name: envoy-connect
{{ include "stoa-platform.labels" . }}
{{- end -}}

{{- define "stoa-platform.envoyConnect.validate" -}}
{{- $e := .envoy -}}
{{- $c := .connect -}}
{{- $secret := $c.controlPlaneSecret | default dict -}}
{{- $required := dict "connect.controlPlaneUrl" $c.controlPlaneUrl
      "connect.controlPlaneSecret.name" $secret.name "connect.controlPlaneSecret.key" $secret.key
      "envoy.nodeUri" $e.nodeUri "envoy.authAddress" $e.authAddress "envoy.tlsSecretName" $e.tlsSecretName -}}
{{- range $key, $value := $required -}}
  {{- if or (not (kindIs "string" $value)) (empty (trim $value)) (ne (trim $value) $value) -}}
    {{- fail (printf "envoyConnect.%s must be a non-empty string without surrounding whitespace" $key) -}}
  {{- end -}}
{{- end -}}
{{- if not (regexMatch "^https://[^/@[:space:]]+(/[^[:space:]]*)?$" $c.controlPlaneUrl) -}}
  {{- fail "envoyConnect.connect.controlPlaneUrl must be an https:// URL without credentials (plaintext http would leak the Control Plane secret)" -}}
{{- end -}}
{{- if or (not (regexMatch `^([^:/[:space:]]+|\[[0-9a-fA-F:]+\]):[1-9][0-9]{0,4}$` $e.authAddress))
          (gt (int (last (splitList ":" $e.authAddress))) 65535) -}}
  {{- fail "envoyConnect.envoy.authAddress must be a gRPC host:port" -}}
{{- end -}}
{{- if ne $c.gatewayMode "envoy" -}}
  {{- fail "envoyConnect.connect.gatewayMode must be envoy" -}}
{{- end -}}
{{- if or (not (regexMatch "^[1-9][0-9]*$" (toString .replicaCount))) (lt (int .replicaCount) 2) -}}
  {{- fail "envoyConnect.replicaCount must be at least 2" -}}
{{- end -}}
{{- if and .pdb.enabled (or (not (regexMatch "^[1-9][0-9]*$" (toString .pdb.minAvailable)))
                            (ge (int .pdb.minAvailable) (int .replicaCount))) -}}
  {{- fail "envoyConnect.pdb.minAvailable must be positive and below replicaCount" -}}
{{- end -}}
{{- if and .serviceMonitor.enabled (not .metricsService.enabled) -}}
  {{- fail "envoyConnect.serviceMonitor requires metricsService.enabled" -}}
{{- end -}}
{{- $ports := dict "envoy.ingressPort" $e.ingressPort "envoy.listenerPort" $e.listenerPort
      "envoy.adminPort" $e.adminPort "envoy.metricsPort" $e.metricsPort
      "connect.adsPort" $c.adsPort "connect.metricsPort" $c.metricsPort "service.port" .service.port -}}
{{- $seen := dict -}}
{{- range $key, $value := $ports -}}
  {{- $port := toString $value -}}
  {{- if or (not (regexMatch "^[1-9][0-9]{0,4}$" $port)) (gt (int $port) 65535) -}}
    {{- fail (printf "envoyConnect.%s must be an integer in 1..65535" $key) -}}
  {{- end -}}
  {{- if ne $key "service.port" -}}
    {{- if hasKey $seen $port -}}
      {{- fail (printf "envoyConnect duplicate Pod port for %s and %s" $key (get $seen $port)) -}}
    {{- end -}}
    {{- $_ := set $seen $port $key -}}
  {{- end -}}
{{- end -}}
{{- if not (has $c.adsListenAddr (list (printf "127.0.0.1:%v" $c.adsPort) (printf "[::1]:%v" $c.adsPort))) -}}
  {{- fail "envoyConnect.connect.adsListenAddr must use 127.0.0.1 or [::1] and match adsPort" -}}
{{- end -}}
{{- end -}}

{{- define "stoa-platform.envoyConnect.image" -}}
{{- $repo := required "image repository is required" .repository -}}
{{- with .tag -}}
  {{- $repo = printf "%s:%s" $repo (toString .) -}}
{{- end -}}
{{ include "stoa-platform.pinnedImage" (dict "repository" $repo "digest" .digest) }}
imagePullPolicy: {{ .pullPolicy | quote }}
{{- end -}}

{{- define "stoa-platform.envoyConnect.security" -}}
privileged: false
runAsNonRoot: true
readOnlyRootFilesystem: true
allowPrivilegeEscalation: false
capabilities:
  drop: ["ALL"]
seccompProfile:
  type: RuntimeDefault
{{- end -}}

{{- define "stoa-platform.envoyConnect.probes" -}}
readinessProbe:
  httpGet:
    path: {{ .readiness | quote }}
    port: {{ .port }}
  periodSeconds: {{ .probes.readinessPeriodSeconds }}
  timeoutSeconds: {{ .probes.timeoutSeconds }}
livenessProbe:
  httpGet:
    path: {{ .liveness | quote }}
    port: {{ .port }}
  initialDelaySeconds: 30
  periodSeconds: {{ .probes.livenessPeriodSeconds }}
  timeoutSeconds: {{ .probes.timeoutSeconds }}
{{- end -}}
