package stoagateway

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func contract(version, owner string) Contract {
	return Contract{"name": "sample", "tenant_id": "sandbox", "version": version, "status": "published", "classification": "H", "description": owner, "inboundAuth": "jwt", "inboundAuthAudience": "items-read", "endpoints": []any{map[string]any{"path": "/items/", "methods": []string{"GET"}, "backend_url": "/upstream/"}}}
}

func TestPublishRollbackAndOwnership(t *testing.T) {
	for _, mode := range []string{"probe", "verify", "foreign", "new", "concurrent"} {
		t.Run(mode, func(t *testing.T) {
			previous := contract("1", "owner-a")
			var live Contract
			if mode != "new" {
				live = previous
			}
			posts, deletes := 0, 0
			srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				switch {
				case r.Method == http.MethodPost:
					expected := `"old"`
					if posts > 0 {
						expected = `"written"`
					} else if mode == "new" {
						expected = ""
					}
					if r.Header.Get("If-Match") != expected {
						t.Errorf("POST expected If-Match %q", expected)
					}
					w.Header().Set("ETag", `"written"`)
					posts++
					_ = json.NewDecoder(r.Body).Decode(&live)
					if mode == "foreign" {
						live["description"] = "owner-b"
					}
				case r.Method == http.MethodDelete:
					if r.Header.Get("If-Match") != `"written"` {
						t.Error("missing rollback If-Match")
					}
					deletes++
					live = nil
				case r.URL.Path == "/apis/sandbox/sample/items/":
					w.WriteHeader(http.StatusOK)
				default:
					if live == nil {
						w.WriteHeader(404)
						return
					}
					if mode == "verify" && posts == 1 {
						w.WriteHeader(500)
						return
					}
					tag := `"old"`
					if posts > 0 {
						tag = `"written"`
					}
					if posts > 0 && mode == "concurrent" {
						tag = `"other"`
					}
					w.Header().Set("ETag", tag)
					_ = json.NewEncoder(w).Encode(live)
				}
			}))
			defer srv.Close()
			a := New(srv.URL, srv.URL, "test-token", srv.Client())
			_, err := a.Publish(context.Background(), contract("2", "owner-a"))
			if err == nil {
				t.Fatal("expected failure")
			}
			switch mode {
			case "foreign", "concurrent":
				if deletes != 0 || posts != 1 {
					t.Fatal("foreign contract changed")
				}
			case "new":
				if deletes != 1 || live != nil {
					t.Fatal("new contract not removed")
				}
			case "probe":
				if live.String("version") != "1" || posts != 2 {
					t.Fatal("previous version not restored")
				}
			case "verify":
				if posts != 1 {
					t.Fatal("rollback must fail closed when ownership cannot be read")
				}
			}
		})
	}
}

func TestDeleteRefusesForeign(t *testing.T) {
	deletes := 0
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodDelete {
			deletes++
		}
		_ = json.NewEncoder(w).Encode(contract("1", "other"))
	}))
	defer srv.Close()
	a := New(srv.URL, srv.URL, "test-token", srv.Client())
	if a.Delete(context.Background(), contract("1", "owner")) == nil || deletes != 0 {
		t.Fatal("foreign deletion allowed")
	}
}

func TestRegressionCAB3313IfMatch(t *testing.T) {
	for _, method := range []string{http.MethodPost, http.MethodDelete} {
		for _, status := range []int{200, 412, 428} {
			t.Run(fmt.Sprintf("%s/%d", method, status), func(t *testing.T) {
				live := contract("1", "owner")
				writes := 0
				srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
					if strings.HasPrefix(r.URL.Path, "/apis/") {
						w.WriteHeader(http.StatusUnauthorized)
						return
					}
					if r.Method == http.MethodGet {
						w.Header().Set("ETag", `"opaque-v1"`)
						_ = json.NewEncoder(w).Encode(live)
						return
					}
					writes++
					if r.Method != method || r.Header.Get("If-Match") != `"opaque-v1"` {
						t.Errorf("got %s with If-Match %q", r.Method, r.Header.Get("If-Match"))
					}
					if status == 200 && method == http.MethodPost {
						_ = json.NewDecoder(r.Body).Decode(&live)
					}
					w.WriteHeader(status)
				}))
				defer srv.Close()
				a := New(srv.URL, srv.URL, "", srv.Client())
				want := contract("2", "owner")
				var err error
				if method == http.MethodPost {
					_, err = a.Publish(context.Background(), want)
				} else {
					err = a.Delete(context.Background(), want)
				}
				if writes != 1 {
					t.Errorf("got %d writes, want one", writes)
				}
				if status == 200 {
					if err != nil {
						t.Fatal(err)
					}
				} else if err == nil || !strings.Contains(err.Error(), fmt.Sprint(status)) || !strings.Contains(err.Error(), "If-Match") {
					t.Fatalf("expected actionable precondition error, got %v", err)
				}
			})
		}
	}
}

// Another owner creates the contract between the read and the write.
func TestRegressionCAB3313CreationNeverReplaces(t *testing.T) {
	var live Contract
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == http.MethodGet {
			w.WriteHeader(http.StatusNotFound)
			live = contract("9", "someone-else")
			return
		}
		if r.Header.Get("If-None-Match") == "*" && live != nil {
			w.WriteHeader(http.StatusPreconditionFailed)
			return
		}
		_ = json.NewDecoder(r.Body).Decode(&live)
	}))
	defer srv.Close()
	_, err := New(srv.URL, srv.URL, "", srv.Client()).Publish(context.Background(), contract("1", "me"))
	if err == nil || !strings.Contains(err.Error(), "412") {
		t.Errorf("expected a precondition error, got %v", err)
	}
	if live.String("description") != "someone-else" || live.String("version") != "9" {
		t.Errorf("replaced another owner's contract: %v", live)
	}
}
