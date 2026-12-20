// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package config

import (
	"os"
	"testing"

	cfg "github.com/stoa-platform/stoa-go/pkg/config"
)

func TestRegressionCAB3170RejectBlankContextName(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("USERPROFILE", home)

	run := func(command, name string) error {
		cmd := NewConfigCmd()
		cmd.SilenceUsage = true
		cmd.SilenceErrors = true
		args := []string{command, name}
		if command == "set-context" {
			args = append(args, "--server=https://api.example.com", "--tenant=dev")
		}
		cmd.SetArgs(args)
		return cmd.Execute()
	}

	if err := run("set-context", "dev"); err != nil {
		t.Fatal(err)
	}
	if err := run("use-context", "dev"); err != nil {
		t.Fatal(err)
	}
	config, err := cfg.Load()
	if err != nil {
		t.Fatal(err)
	}
	current, err := config.GetCurrentContext()
	if err != nil {
		t.Fatal(err)
	}
	if current.Name != "dev" {
		t.Errorf("current context = %q, want dev", current.Name)
	}

	path := cfg.DefaultConfigPath()
	saved, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	// A comment reveals a redundant save. Invalid YAML reveals a premature load.
	for _, original := range []string{"# keep this comment\n" + string(saved), "contexts: ["} {
		if err := os.WriteFile(path, []byte(original), 0600); err != nil {
			t.Fatal(err)
		}
		for _, command := range []string{"set-context", "use-context"} {
			for _, name := range []string{"", "   "} {
				if err := run(command, name); err == nil || err.Error() != "context name cannot be blank" {
					t.Errorf("%s %q: expected blank name error, got %v", command, name, err)
				}
				data, err := os.ReadFile(path)
				if err != nil {
					t.Fatal(err)
				}
				if string(data) != original {
					t.Fatalf("%s %q modified the config", command, name)
				}
			}
		}
	}
}
