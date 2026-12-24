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

	credURL := consumerURL + "/" + cred.AuthType
	status, err := k.call(ctx, http.MethodPost, credURL, payload, nil)
	if status == http.StatusConflict {
		err = k.refreshCredential(ctx, adminURL, credURL[len(adminURL):], cred, payload)
	}
	if err != nil {
		return fmt.Errorf("create kong credential: %w", err)
	}
	return nil
}

// refreshCredential updates the secret of a credential that exists. It is found
// in the list of the consumer: an address with the key would end up in logs.
func (k *KongAdapter) refreshCredential(ctx context.Context, adminURL, path string, cred Credential, payload interface{}) error {
	existing, err := k.list(ctx, adminURL, path)
	if err != nil {
		return err
	}
	for _, entity := range existing {
		if entity.Key+entity.Username+entity.ClientID != cred.Key {
			continue
		}
		if cred.AuthType == "key-auth" { // has no secret
			return nil
		}
		_, err := k.call(ctx, http.MethodPatch, adminURL+path+"/"+entity.ID, payload, nil)
		return err
	}
	return fmt.Errorf("another consumer has the same %s credential", cred.AuthType)
}
