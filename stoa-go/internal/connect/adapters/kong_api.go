package adapters

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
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
		return 0, err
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
