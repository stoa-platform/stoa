// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package config

import (
	"github.com/spf13/cobra"

	cfg "github.com/stoa-platform/stoa-go/pkg/config"
)

func contextNameArgs(cmd *cobra.Command, args []string) error {
	if err := cobra.ExactArgs(1)(cmd, args); err != nil {
		return err
	}
	return cfg.ValidateContextName(args[0])
}

// NewConfigCmd creates the config command
func NewConfigCmd() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "config",
		Short: "Manage stoactl configuration",
		Long:  `Manage stoactl contexts and configuration settings.`,
	}

	cmd.AddCommand(newSetContextCmd())
	cmd.AddCommand(newUseContextCmd())
	cmd.AddCommand(newGetContextsCmd())
	cmd.AddCommand(newCurrentContextCmd())
	cmd.AddCommand(newViewCmd())

	return cmd
}
