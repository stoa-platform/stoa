package adapters

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	neturl "net/url"
)

// call sends one Admin API request, decodes a 2xx answer into out (when set)
// and turns any other status into an error. The error carries Kong's message
// only: the rest of the answer can hold credentials.
func (k *KongAdapter) call(ctx context.Context, method, url string, payload, out interface{}) (int, error) {
	var body io.Reader
	if payload != nil {
		data, err := json.Marshal(payload)
		if err != nil {
			return 0, err
		}
		body = bytes.NewReader(data)
	}
	req, err := http.NewRequestWithContext(ctx, method, url, body)
	if err != nil {
		return 0, err
	}
	if payload != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	k.setAuth(req)

	resp, err := k.client.Do(req)
	if err != nil {
		var urlErr *neturl.Error
		if errors.As(err, &urlErr) { // without the address, which can be sensitive
			err = urlErr.Err
		}
		return 0, fmt.Errorf("kong %s request: %w", method, err)
	}
	defer func() { _ = resp.Body.Close() }()
	if resp.StatusCode < 200 || resp.StatusCode > 299 {
		var answer struct {
			Message string `json:"message"`
		}
		_ = json.NewDecoder(resp.Body).Decode(&answer)
		return resp.StatusCode, fmt.Errorf("kong answered %d to %s: %.300s", resp.StatusCode, method, answer.Message)
	}
	if out != nil {
		if err := json.NewDecoder(resp.Body).Decode(out); err != nil {
			return resp.StatusCode, fmt.Errorf("decode kong answer: %w", err)
		}
	}
	return resp.StatusCode, nil
}

// kongEntity holds the fields used to tell consumers and credentials apart.
type kongEntity struct {
	ID       string   `json:"id"`
	Username string   `json:"username"`
	Key      string   `json:"key"`
	ClientID string   `json:"client_id"`
	Tags     []string `json:"tags"`
}

// list returns every page of a collection. A collection that Kong does not know
// (plugin not loaded) is empty.
func (k *KongAdapter) list(ctx context.Context, adminURL, path string) ([]kongEntity, error) {
	var all []kongEntity
	for path != "" {
		var page struct {
			Data []kongEntity `json:"data"`
			Next string       `json:"next"`
		}
		status, err := k.call(ctx, http.MethodGet, adminURL+path, nil, &page)
		if status == http.StatusNotFound {
			return all, nil
		}
		if err != nil {
			return nil, err
		}
		all = append(all, page.Data...)
		path = page.Next
	}
	return all, nil
}
