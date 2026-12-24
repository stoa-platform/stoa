package adapters

import (
	"context"
	"errors"
	"fmt"
	"log"
	"net/http"
	"net/url"
	"slices"
	"strings"
)

const (
	kongManagedTag      = "stoa-managed"
	kongTenantTagPrefix = "stoa-tenant-"
	kongRouteTagPrefix  = "stoa-route-"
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

// PruneCredentials deletes the stoa-* consumers of the tenant that have no
// credential left in creds, and the retired credentials of the others. It leaves
// alone the consumers that STOA did not create and those of another tenant. An
// earlier version did not write the tenant: such a consumer is only reported.
func (k *KongAdapter) PruneCredentials(ctx context.Context, adminURL, tenantID string, creds []Credential) error {
	authTypes := []string{"key-auth", "basic-auth", "oauth2"}
	wanted, unclear := map[string]map[string]bool{}, map[string]bool{}
	for _, cred := range creds {
		name := kongConsumerPrefix + cred.ConsumerID
		unclear[name] = unclear[name] || !slices.Contains(authTypes, cred.AuthType)
		if wanted[name] == nil {
			wanted[name] = map[string]bool{}
		}
		wanted[name][cred.AuthType+"/"+cred.Key] = true
	}

	consumers, err := k.list(ctx, adminURL, "/consumers?size=1000&tags="+kongManagedTag)
	if err != nil {
		// Without a database, Kong 3.9 answers 500 once a consumer has no tags.
		consumers, err = k.list(ctx, adminURL, "/consumers?size=1000")
	}
	if err != nil {
		return fmt.Errorf("list kong consumers: %w", err)
	}
	var errs []error
	for _, consumer := range consumers {
		if !slices.Contains(consumer.Tags, kongManagedTag) || !strings.HasPrefix(consumer.Username, kongConsumerPrefix) || unclear[consumer.Username] {
			continue
		}
		if !slices.Contains(consumer.Tags, kongTenantTagPrefix+tenantID) {
			if !slices.ContainsFunc(consumer.Tags, func(tag string) bool { return strings.HasPrefix(tag, kongTenantTagPrefix) }) {
				log.Printf("kong: consumer %s has no tenant: remove it by hand if it is retired", consumer.Username)
			}
			continue
		}
		path := "/consumers/" + consumer.ID
		if wanted[consumer.Username] == nil {
			if _, err := k.call(ctx, http.MethodDelete, adminURL+path, nil, nil); err != nil {
				errs = append(errs, fmt.Errorf("delete kong consumer %s: %w", consumer.Username, err))
			}
			continue
		}
		for _, authType := range authTypes {
			existing, err := k.list(ctx, adminURL, path+"/"+authType)
			if err != nil {
				errs = append(errs, fmt.Errorf("list %s of kong consumer %s: %w", authType, consumer.Username, err))
			}
			for _, cred := range existing {
				if wanted[consumer.Username][authType+"/"+cred.Key+cred.Username+cred.ClientID] {
					continue
				}
				if _, err := k.call(ctx, http.MethodDelete, adminURL+path+"/"+authType+"/"+cred.ID, nil, nil); err != nil {
					errs = append(errs, fmt.Errorf("delete %s of kong consumer %s: %w", authType, consumer.Username, err))
				}
			}
		}
	}
	return errors.Join(errs...)
}
