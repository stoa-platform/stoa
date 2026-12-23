package adapters

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"net/url"
)

const (
	kongManagedTag      = "stoa-managed"
	kongTenantTagPrefix = "stoa-tenant-"
	kongConsumerPrefix  = "stoa-"
)

// InjectCredentials provisions consumers and their credentials on Kong. A
// credential that fails does not hold the others back.
func (k *KongAdapter) InjectCredentials(ctx context.Context, adminURL string, creds []Credential) error {
	var errs []error
	for _, cred := range creds {
		if err := k.injectCredential(ctx, adminURL, cred); err != nil {
			errs = append(errs, fmt.Errorf("consumer %s: %w", cred.ConsumerID, err))
		}
	}
	return errors.Join(errs...)
}

func (k *KongAdapter) injectCredential(ctx context.Context, adminURL string, cred Credential) error {
	var payload map[string]interface{}
	switch cred.AuthType {
	case "key-auth":
		payload = map[string]interface{}{"key": cred.Key}
	case "basic-auth":
		payload = map[string]interface{}{"username": cred.Key, "password": cred.Secret}
	case "oauth2":
		payload = map[string]interface{}{"name": cred.APIName, "client_id": cred.Key, "client_secret": cred.Secret, "hash_secret": false}
	default:
		return fmt.Errorf("unsupported auth type for kong: %s", cred.AuthType)
	}

	name := kongConsumerPrefix + cred.ConsumerID
	tags := []string{kongManagedTag}
	if cred.TenantID != "" {
		tags = append(tags, kongTenantTagPrefix+cred.TenantID)
	}
	consumerURL := adminURL + "/consumers/" + url.PathEscape(name)
	consumer := map[string]interface{}{"username": name, "tags": tags}
	if _, err := k.call(ctx, http.MethodPut, consumerURL, consumer, nil); err != nil {
		return fmt.Errorf("upsert kong consumer: %w", err)
	}

	status, err := k.call(ctx, http.MethodPost, consumerURL+"/"+cred.AuthType, payload, nil)
	if err != nil && status != http.StatusConflict { // already there
		return fmt.Errorf("create kong credential: %w", err)
	}
	return nil
}
