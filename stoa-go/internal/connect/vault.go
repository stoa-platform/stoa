package connect

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"os"
	"time"

	vault "github.com/hashicorp/vault/api"

	"github.com/stoa-platform/stoa-go/internal/connect/adapters"
)

// VaultConfig holds configuration for the Vault client.
type VaultConfig struct {
	Addr     string // VAULT_ADDR
	RoleID   string // VAULT_ROLE_ID (AppRole)
	SecretID string // VAULT_SECRET_ID (AppRole)
	Token    string // VAULT_TOKEN (alternative to AppRole)
	Path     string // KV v2 mount path (default: "stoa")
}

// VaultConfigFromEnv creates a VaultConfig from environment variables.
func VaultConfigFromEnv() VaultConfig {
	cfg := VaultConfig{
		Addr:     os.Getenv("VAULT_ADDR"),
		RoleID:   os.Getenv("VAULT_ROLE_ID"),
		SecretID: os.Getenv("VAULT_SECRET_ID"),
		Token:    os.Getenv("VAULT_TOKEN"),
		Path:     os.Getenv("VAULT_KV_PATH"),
	}
	if cfg.Path == "" {
		cfg.Path = "stoa"
	}
	return cfg
}

// VaultClient wraps the HashiCorp Vault API client for credential reads.
type VaultClient struct {
	client *vault.Client
	cfg    VaultConfig
}

// NewVaultClient creates a new Vault client with AppRole or token auth.
func NewVaultClient(cfg VaultConfig) (*VaultClient, error) {
	return NewVaultClientWithContext(context.Background(), cfg)
}

// NewVaultClientWithContext lets runtime shutdown interrupt AppRole login.
func NewVaultClientWithContext(ctx context.Context, cfg VaultConfig) (*VaultClient, error) {
	if cfg.Addr == "" {
		return nil, fmt.Errorf("VAULT_ADDR is required")
	}

	vaultCfg := vault.DefaultConfig()
	vaultCfg.Address = cfg.Addr

	client, err := vault.NewClient(vaultCfg)
	if err != nil {
		return nil, fmt.Errorf("create vault client: %w", err)
	}

	vc := &VaultClient{client: client, cfg: cfg}

	// Authenticate
	if cfg.Token != "" {
		client.SetToken(cfg.Token)
	} else if cfg.RoleID != "" && cfg.SecretID != "" {
		if err := vc.loginAppRole(ctx); err != nil {
			return nil, fmt.Errorf("vault approle login: %w", err)
		}
	} else {
		return nil, fmt.Errorf("VAULT_TOKEN or VAULT_ROLE_ID+VAULT_SECRET_ID required")
	}

	return vc, nil
}

// loginAppRole authenticates with Vault using AppRole.
func (vc *VaultClient) loginAppRole(ctx context.Context) error {
	data := map[string]interface{}{
		"role_id":   vc.cfg.RoleID,
		"secret_id": vc.cfg.SecretID,
	}

	resp, err := vc.client.Logical().WriteWithContext(ctx, "auth/approle/login", data)
	if err != nil {
		return fmt.Errorf("approle login: %w", err)
	}
	if resp == nil || resp.Auth == nil {
		return fmt.Errorf("approle login: empty response")
	}

	vc.client.SetToken(resp.Auth.ClientToken)
	log.Printf("vault: authenticated via AppRole (lease=%ds)", resp.Auth.LeaseDuration)
	return nil
}

// errUnreadableEntries reports that part of the credential list could not be
// used: the returned credentials are valid, but the list is not complete.
var errUnreadableEntries = errors.New("some vault credentials are unreadable")

// ReadCredentials reads consumer credentials from Vault KV v2 at the given path.
// Path format: {mount}/data/consumers/{tenant_id}
// A nil error means that the list is complete, so an empty one means that the
// tenant has no credentials left (secret never written, deleted or emptied).
func (vc *VaultClient) ReadCredentials(ctx context.Context, tenantID string) ([]adapters.Credential, error) {
	path := fmt.Sprintf("%s/data/consumers/%s", vc.cfg.Path, tenantID)

	ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	resp, err := vc.client.Logical().ReadRawWithContext(ctx, path)
	// Vault also answers 404 when the mount does not exist, with an error text.
	var respErr *vault.ResponseError
	if errors.As(err, &respErr) && respErr.StatusCode == http.StatusNotFound && len(respErr.Errors) > 0 {
		return nil, fmt.Errorf("vault read %s: %w", path, err)
	}
	secret, err := vc.client.Logical().ParseRawResponseAndCloseBody(resp, err)
	if err != nil {
		return nil, fmt.Errorf("vault read %s: %w", path, err)
	}
	if secret == nil || secret.Data == nil {
		return nil, nil // No credentials stored
	}

	// KV v2 wraps data in a "data" key, null once the secret is deleted
	if value, found := secret.Data["data"]; found && value == nil {
		return nil, nil
	}
	data, ok := secret.Data["data"].(map[string]interface{})
	if !ok {
		return nil, fmt.Errorf("vault: unexpected data format at %s", path)
	}

	// Parse credentials array from "credentials" key
	value, found := data["credentials"]
	credsRaw, ok := value.([]interface{})
	if (!ok && value != nil) || (!found && len(data) > 0) {
		return nil, fmt.Errorf("vault: no credentials list at %s", path)
	}

	var creds []adapters.Credential
	for _, raw := range credsRaw {
		credMap, _ := raw.(map[string]interface{})
		cred := adapters.Credential{
			ConsumerID: getString(credMap, "consumer_id"),
			APIName:    getString(credMap, "api_name"),
			AuthType:   getString(credMap, "auth_type"),
			Key:        getString(credMap, "key"),
			Secret:     getString(credMap, "secret"),
			TenantID:   tenantID,
		}
		if cred.ConsumerID != "" && cred.Key != "" {
			creds = append(creds, cred)
		}
	}
	if len(creds) < len(credsRaw) {
		return creds, fmt.Errorf("%w: %d of %d", errUnreadableEntries, len(credsRaw)-len(creds), len(credsRaw))
	}

	return creds, nil
}

// tokenRenewThreshold is the remaining TTL, in seconds, below which the token
// is renewed.
const tokenRenewThreshold = 300

// TokenTTL returns the remaining TTL of the current token in seconds.
// Returns 0 if the token lookup fails (e.g., expired) or if it never expires.
func (vc *VaultClient) TokenTTL(ctx context.Context) int {
	ttl, _ := vc.lookupTTL(ctx)
	return ttl
}

func (vc *VaultClient) lookupTTL(ctx context.Context) (int, error) {
	secret, err := vc.client.Auth().Token().LookupSelfWithContext(ctx)
	if err != nil {
		return 0, err
	}
	if secret == nil || secret.Data == nil {
		return 0, nil
	}
	switch v := secret.Data["ttl"].(type) {
	case json.Number: // what the Vault SDK decodes numbers to
		ttl, err := v.Int64()
		return int(ttl), err
	case float64:
		return int(v), nil
	case int:
		return v, nil
	}
	return 0, nil
}

// KeepTokenAlive renews a token that is about to expire, and logs in again with
// AppRole once Vault refuses it: past its max TTL, a token cannot be renewed.
func (vc *VaultClient) KeepTokenAlive(ctx context.Context) error {
	ttl, err := vc.lookupTTL(ctx)
	var refused *vault.ResponseError
	if errors.As(err, &refused) && refused.StatusCode == http.StatusForbidden {
		if vc.cfg.RoleID == "" {
			return fmt.Errorf("vault token expired or revoked: %w", err)
		}
		log.Println("vault: token refused, re-authenticating via AppRole")
		return vc.loginAppRole(ctx)
	}
	if ttl > 0 && ttl < tokenRenewThreshold {
		return vc.RenewToken(ctx)
	}
	return nil
}

// RenewToken attempts to renew the current Vault token.
func (vc *VaultClient) RenewToken(ctx context.Context) error {
	_, err := vc.client.Auth().Token().RenewSelfWithContext(ctx, 0)
	if err != nil {
		// If renewal fails, try re-login with AppRole
		if vc.cfg.RoleID != "" {
			log.Println("vault: token renewal failed, re-authenticating via AppRole")
			return vc.loginAppRole(ctx)
		}
		return fmt.Errorf("vault token renewal: %w", err)
	}
	return nil
}

func getString(m map[string]interface{}, key string) string {
	v, _ := m[key].(string)
	return v
}
