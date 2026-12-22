package main

import (
	"crypto/subtle"
	"encoding/json"
	"io"
	"net/http"
	"strings"

	"github.com/prometheus/client_golang/prometheus/promhttp"
	"github.com/stoa-platform/stoa-go/internal/connect"
	"github.com/stoa-platform/stoa-go/internal/connect/adapters"
	"github.com/stoa-platform/stoa-go/internal/connect/telemetry"
	"github.com/stoa-platform/stoa-go/internal/xds"
)

func writeJSON(w http.ResponseWriter, code int, body map[string]any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(body)
}

func adminHandler(agent *connect.Agent, standalone bool, ads *xds.Server) http.Handler {
	mux := http.NewServeMux()
	mux.Handle("GET /metrics", promhttp.Handler())
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, http.StatusOK, map[string]any{"status": "alive", "version": Version, "commit": Commit})
	})
	health := func(w http.ResponseWriter, r *http.Request) {
		id, synced := agent.SyncState()
		registered := id != "" && id != "unregistered"
		if !registered {
			id = "unregistered"
		}
		synced = standalone || synced
		published := ads == nil || ads.HasSnapshot()
		reason := ""
		switch {
		case !standalone && !registered:
			reason = "registration_pending"
		case !published:
			reason = "snapshot_pending"
		case !synced:
			reason = "initial_sync_pending"
		}
		ready := reason == ""
		if r.URL.Path == "/health" {
			writeJSON(w, http.StatusOK, map[string]any{
				"status": "ok", "version": Version, "commit": Commit,
				"gateway_id": id, "discovered_apis": agent.DiscoveredAPIsCount(),
				"registered": registered, "ready": ready,
			})
			return
		}
		status, code := "ready", http.StatusOK
		if !ready {
			status, code = "not_ready", http.StatusServiceUnavailable
		}
		writeJSON(w, code, map[string]any{
			"status": status, "reason": reason, "registered": registered,
			"initial_sync": synced, "xds_ready": published,
		})
	}
	mux.HandleFunc("GET /health", health)
	mux.HandleFunc("GET /readyz", health)
	return mux
}

func webhookHandler(secret string, logger *telemetry.StructuredLogger) http.Handler {
	mux := http.NewServeMux()
	match := func(value string) bool {
		return len(secret) > 0 && len(value) == len(secret) && subtle.ConstantTimeCompare([]byte(value), []byte(secret)) == 1
	}
	mux.HandleFunc("POST /webhook/events", func(w http.ResponseWriter, r *http.Request) {
		token, bearer := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
		if (!bearer || !match(token)) && !match(r.Header.Get("X-Stoa-Webhook-Secret")) {
			http.Error(w, "unauthorized", http.StatusUnauthorized)
			return
		}
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		if err != nil {
			http.Error(w, "read error", http.StatusBadRequest)
			return
		}
		events, err := adapters.HandleWebhookEvents(body)
		if err != nil {
			http.Error(w, "invalid payload", http.StatusBadRequest)
			return
		}
		logger.Info(r.Context(), "received telemetry events via webhook", "accepted", len(events))
		writeJSON(w, http.StatusOK, map[string]any{"accepted": len(events)})
	})
	return mux
}
