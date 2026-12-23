// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM

package client

import (
	"encoding/json"
	"net/http"
	"reflect"
	"testing"

	"github.com/stoa-platform/stoa-go/pkg/client/audit"
	"github.com/stoa-platform/stoa-go/pkg/client/testutil"
	"github.com/stoa-platform/stoa-go/pkg/types"
)

// notAnOperation lists the exported methods that call no fixed route.
var notAnOperation = map[string]bool{
	"Audit": true, "Catalog": true, "Do": true, "GetBaseURL": true,
	"IsAuthenticated": true, "SetTenantID": true, "TenantID": true,
	"Validate": true, "ValidateResource": true,
}

// TestRegressionClientFollowsTheAPIContract calls every method of the client
// and checks each request against the OpenAPI schema of the Control Plane API.
// Arguments are generated, so a new method is covered without a change here.
func TestRegressionClientFollowsTheAPIContract(t *testing.T) {
	calls := 0
	server := testutil.NewContractServer(t, func(w http.ResponseWriter, _ *http.Request) {
		calls++
		_, _ = w.Write([]byte(`{}`))
	})
	c := NewWithConfig(server.URL, "acme", "test")

	for _, target := range []any{c, c.Catalog(), c.Audit()} {
		value := reflect.ValueOf(target)
		for i := range value.NumMethod() {
			method := value.Type().Method(i)
			if notAnOperation[method.Name] {
				continue
			}
			t.Run(value.Type().String()+"."+method.Name, func(t *testing.T) {
				before := calls
				args := make([]reflect.Value, 0, value.Method(i).Type().NumIn())
				for in := range value.Method(i).Type().Ins() {
					args = append(args, sampleArgument(in))
				}
				value.Method(i).Call(args)
				if calls == before {
					t.Error("no request reached a route of the contract")
				}
			})
		}
	}
}

func sampleArgument(in reflect.Type) reflect.Value {
	switch reflect.Zero(in).Interface().(type) {
	case string:
		return reflect.ValueOf("sample")
	case int:
		return reflect.ValueOf(1)
	case json.RawMessage:
		return reflect.ValueOf(json.RawMessage(`{}`))
	case audit.ExportOpts:
		return reflect.ValueOf(audit.ExportOpts{TenantID: "acme", Page: 1, PageSize: 1})
	case *types.Resource:
		return reflect.ValueOf(&types.Resource{
			APIVersion: "gostoa.dev/v1", Kind: "API",
			Metadata: types.Metadata{Name: "sample"},
			Spec:     types.APISpec{Version: "1.0.0", Upstream: types.UpstreamSpec{URL: "https://backend.example.com"}},
		})
	}
	if in.Kind() == reflect.Pointer {
		return reflect.New(in.Elem())
	}
	return reflect.Zero(in)
}
