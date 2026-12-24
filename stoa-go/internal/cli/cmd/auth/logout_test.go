// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package auth

import (
	"errors"
	"testing"
	"time"

	gokeyring "github.com/zalando/go-keyring"

	"github.com/stoa-platform/stoa-go/pkg/client"
	"github.com/stoa-platform/stoa-go/pkg/config"
	"github.com/stoa-platform/stoa-go/pkg/keyring"
)

// setupLogout isolates HOME and stores a session for the "prod" context in
// both places the client reads: the keychain and the deprecated token file.
func setupLogout(t *testing.T, contexts ...string) *keyring.OSKeyring {
	t.Helper()
	t.Setenv("HOME", t.TempDir())
	t.Setenv("STOA_API_KEY", "")
	t.Setenv("STOA_ADMIN_KEY", "")
	gokeyring.MockInit()

	cfg := &config.Config{CurrentContext: "prod"}
	cfg.SetContext("prod", "http://cp.invalid", "acme")
	if err := cfg.Save(); err != nil {
		t.Fatalf("save config: %v", err)
	}

	expires := time.Now().Add(time.Hour).Unix()
	store := keyring.NewOSKeyring()
	for _, name := range contexts {
		if err := store.Set(name, &keyring.TokenData{AccessToken: "session", ExpiresAt: expires, Context: name}); err != nil {
			t.Fatalf("seed keychain %q: %v", name, err)
		}
	}
	if err := config.SaveTokenCache(&config.TokenCache{AccessToken: "session", ExpiresAt: expires, Context: "prod"}); err != nil {
		t.Fatalf("seed token file: %v", err)
	}
	return store
}

func assertTokenFileCleared(t *testing.T) {
	t.Helper()
	cache, err := config.LoadTokenCache()
	if err != nil {
		t.Fatalf("load token file: %v", err)
	}
	if cache != nil && cache.AccessToken != "" {
		t.Error("token file still holds a session after logout")
	}
}

func TestRegressionLogoutRemovesKeychainTokens(t *testing.T) {
	store := setupLogout(t, "prod", "prod-admin", "staging")

	if err := runLogout(nil, nil); err != nil {
		t.Fatalf("logout: %v", err)
	}

	for _, name := range []string{"prod", "prod-admin"} {
		if data, err := store.Get(name); err != nil || data != nil {
			t.Errorf("keychain entry %q survived logout (data present=%t, err=%v)", name, data != nil, err)
		}
	}
	if data, err := store.Get("staging"); err != nil || data == nil {
		t.Errorf("logout of prod removed the session of another context (err=%v)", err)
	}
	assertTokenFileCleared(t)

	// The admin client resolves its token from the keychain alone.
	if _, err := client.NewAdmin(); err == nil {
		t.Error("admin client still authenticated after logout")
	}
}

func TestLogoutWithoutKeychainEntrySucceeds(t *testing.T) {
	setupLogout(t)
	if err := runLogout(nil, nil); err != nil {
		t.Fatalf("logout without keychain entry: %v", err)
	}
	assertTokenFileCleared(t)
}

func TestLogoutWithoutCurrentContextClearsTokenFile(t *testing.T) {
	setupLogout(t)
	if err := (&config.Config{}).Save(); err != nil {
		t.Fatalf("save config: %v", err)
	}
	if err := runLogout(nil, nil); err != nil {
		t.Fatalf("logout without context: %v", err)
	}
	assertTokenFileCleared(t)
}

// A host without a keychain only ever had the token file: logout must still work.
func TestLogoutWithUnreachableKeychainClearsTokenFile(t *testing.T) {
	setupLogout(t)
	gokeyring.MockInitWithError(errors.New("no secret service"))
	if err := runLogout(nil, nil); err != nil {
		t.Fatalf("logout without keychain: %v", err)
	}
	assertTokenFileCleared(t)
}

// undeletableStore keeps its entry readable, like a keychain that refuses the
// deletion.
type undeletableStore struct{ *keyring.MockKeyring }

func (undeletableStore) Delete(string) error { return errors.New("denied") }

func TestLogoutFailsWhenTokenRemainsReadable(t *testing.T) {
	store := undeletableStore{keyring.NewMockKeyring()}
	if err := store.Set("prod", &keyring.TokenData{AccessToken: "session"}); err != nil {
		t.Fatal(err)
	}
	if err := removeKeychainTokens(store, "prod"); err == nil {
		t.Error("removeKeychainTokens reported success while the token is still readable")
	}
}
