package connect

import (
	"context"
	"errors"
	"fmt"
	"log"
	"os"
	"time"

	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/codes"

	"github.com/stoa-platform/stoa-go/internal/connect/adapters"
)

// CredentialSyncConfig holds configuration for the credential sync loop.
type CredentialSyncConfig struct {
	// Interval between credential sync cycles (default 60s).
	Interval time.Duration
	// TenantID to fetch credentials for.
	TenantID string
}

// CredentialSyncConfigFromEnv creates a CredentialSyncConfig from environment variables.
func CredentialSyncConfigFromEnv() CredentialSyncConfig {
	cfg := CredentialSyncConfig{
		Interval: 60 * time.Second,
		TenantID: os.Getenv("STOA_TENANT_ID"),
	}
	if interval := os.Getenv("STOA_CREDENTIAL_SYNC_INTERVAL"); interval != "" {
		if d, err := time.ParseDuration(interval); err == nil && d > 0 {
			cfg.Interval = d
		}
	}
	return cfg
}

// RunCredentialSync performs a single credential sync cycle:
// read from Vault → inject into local gateway → revoke what Vault no longer has.
func (a *Agent) RunCredentialSync(ctx context.Context, vc *VaultClient, adapter adapters.GatewayAdapter, adminURL string, tenantID string) {
	ctx, span := a.startSpan(ctx, "stoa-connect.credentials.sync",
		attribute.String("stoa.tenant_id", tenantID),
	)
	defer span.End()

	// 1. Check token health and renew if needed
	if err := vc.KeepTokenAlive(ctx); err != nil {
		log.Printf("credential-sync: vault token renewal warning: %v", err)
	}

	// 2. Fetch credentials from Vault
	creds, readErr := vc.ReadCredentials(ctx, tenantID)
	if readErr != nil && !errors.Is(readErr, errUnreadableEntries) {
		span.RecordError(readErr)
		span.SetStatus(codes.Error, "vault read failed")
		log.Printf("credential-sync: vault read error: %v", readErr)
		return
	}

	span.SetAttributes(attribute.Int("stoa.credentials_count", len(creds)))
	log.Printf("credential-sync: %d credentials to inject", len(creds))

	// 3. Inject into local gateway
	var err error
	if len(creds) > 0 {
		err = adapter.InjectCredentials(ctx, adminURL, creds)
	}

	// 4. Revoke what Vault no longer lists. A failed injection does not delay
	// it, an incomplete list does.
	if readErr != nil {
		err = errors.Join(err, fmt.Errorf("nothing revoked: %w", readErr))
	} else if pruner, ok := adapter.(adapters.CredentialPruner); ok {
		err = errors.Join(err, pruner.PruneCredentials(ctx, adminURL, tenantID, creds))
	} else {
		log.Printf("credential-sync: %T cannot revoke credentials: remove retired consumers by hand", adapter)
	}

	if err != nil {
		span.RecordError(err)
		span.SetStatus(codes.Error, "credential sync failed")
		log.Printf("credential-sync: sync error: %v", err)
		return
	}

	span.SetStatus(codes.Ok, "credentials synced")
	log.Printf("credential-sync: %d credentials in sync", len(creds))
}

// StartCredentialSync starts a background goroutine that syncs credentials
// from Vault to the local gateway at the configured interval. See
// runCredentialSyncLoop in loop_credentials.go for the loop body.
func (a *Agent) StartCredentialSync(ctx context.Context, vc *VaultClient, adapter adapters.GatewayAdapter, adminURL string, cfg CredentialSyncConfig) {
	if adminURL == "" {
		log.Println("credential-sync skipped: no gateway admin URL configured")
		return
	}
	if cfg.TenantID == "" {
		log.Println("credential-sync skipped: STOA_TENANT_ID not set")
		return
	}
	interval := cfg.Interval
	if interval == 0 {
		interval = 60 * time.Second
	}
	log.Printf("starting credential sync loop (interval=%s, tenant=%s)", interval, cfg.TenantID)
	a.loops.Go(func() { runCredentialSyncLoop(ctx, a, vc, adapter, adminURL, cfg.TenantID, interval) })
}
