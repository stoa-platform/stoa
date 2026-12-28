// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package delete

import (
	"errors"
	"fmt"
	"maps"
	"slices"
	"strconv"
	"strings"

	"github.com/spf13/cobra"

	"github.com/stoa-platform/stoa-go/internal/cli/cmdflags"
	"github.com/stoa-platform/stoa-go/pkg/client"
	"github.com/stoa-platform/stoa-go/pkg/output"
)

// NewDeleteCmd creates the delete command
func NewDeleteCmd() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "delete",
		Short: "Delete resources",
		Long: `Delete resources by name or ID.

Examples:
  # Delete an API
  stoactl delete api billing-api

  # Delete multiple APIs
  stoactl delete api billing-api payments-api

  # Delete a consumer
  stoactl delete consumer abc-123

  # Delete a contract
  stoactl delete contract my-contract-id

  # Delete an MCP server by ID
  stoactl delete mcpserver srv-1`,
	}

	cmd.AddCommand(newDeleteAPICmd())
	cmd.AddCommand(newDeleteTenantCmd())
	cmd.AddCommand(newDeleteGatewayCmd())
	cmd.AddCommand(newDeleteSubscriptionCmd())
	cmd.AddCommand(newDeleteConsumerCmd())
	cmd.AddCommand(newDeleteContractCmd())
	cmd.AddCommand(newDeleteServiceAccountCmd())
	cmd.AddCommand(newDeletePlanCmd())
	cmd.AddCommand(newDeleteWebhookCmd())
	cmd.AddCommand(newDeleteMCPServerCmd())

	return cmd
}

func newDeleteAPICmd() *cobra.Command {
	return &cobra.Command{
		Use:     "api <name> [name...]",
		Aliases: []string{"apis"},
		Short:   "Delete one or more APIs",
		Long: `Delete one or more APIs by name.

Examples:
  stoactl delete api billing-api
  stoactl delete api billing-api payments-api`,
		Args: cobra.MinimumNArgs(1),
		RunE: runDeleteAPI,
	}
}

func runDeleteAPI(cmd *cobra.Command, args []string) error {
	c, err := cmdflags.NewClientForMode()
	if err != nil {
		return err
	}

	var errors []error
	for _, name := range args {
		if err := c.DeleteAPI(name); err != nil {
			output.Error("Failed to delete api %q: %v", name, err)
			errors = append(errors, err)
			continue
		}
		output.Success("api %q deleted", name)
	}

	if len(errors) > 0 {
		return fmt.Errorf("%d resource(s) failed to delete", len(errors))
	}

	return nil
}

func newDeleteTenantCmd() *cobra.Command {
	return &cobra.Command{
		Use:     "tenant <id> [id...]",
		Aliases: []string{"tenants"},
		Short:   "Delete one or more tenants",
		Args:    cobra.MinimumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			c, err := cmdflags.NewClientForMode()
			if err != nil {
				return err
			}
			return deleteResources(args, "tenant", c.DeleteTenant)
		},
	}
}

func newDeleteGatewayCmd() *cobra.Command {
	return &cobra.Command{
		Use:     "gateway <id> [id...]",
		Aliases: []string{"gateways", "gw"},
		Short:   "Delete one or more gateway instances",
		Args:    cobra.MinimumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			c, err := cmdflags.NewClientForMode()
			if err != nil {
				return err
			}
			return deleteResources(args, "gateway", c.DeleteGateway)
		},
	}
}

func newDeleteSubscriptionCmd() *cobra.Command {
	return &cobra.Command{
		Use:     "subscription <id> [id...]",
		Aliases: []string{"subscriptions", "sub", "subs"},
		Short:   "Delete one or more subscriptions",
		Args:    cobra.MinimumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			c, err := cmdflags.NewClientForMode()
			if err != nil {
				return err
			}
			return deleteResources(args, "subscription", c.DeleteSubscription)
		},
	}
}

func newDeleteConsumerCmd() *cobra.Command {
	return &cobra.Command{
		Use:     "consumer <id> [id...]",
		Aliases: []string{"consumers"},
		Short:   "Delete one or more consumers",
		Args:    cobra.MinimumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			c, err := cmdflags.NewClientForMode()
			if err != nil {
				return err
			}
			return deleteResources(args, "consumer", c.DeleteConsumer)
		},
	}
}

func newDeleteContractCmd() *cobra.Command {
	return &cobra.Command{
		Use:     "contract <id> [id...]",
		Aliases: []string{"contracts", "uac"},
		Short:   "Delete one or more contracts",
		Long: `Delete one or more contracts by ID from the control plane.

Nothing is deleted on the gateways. A warning names the gateways that still
serve a contract with the same tenant and name, and those that could not be
checked. No warning does not prove that no gateway serves the contract.`,
		Args: cobra.MinimumNArgs(1),
		RunE: runDeleteContract,
	}
}

func runDeleteContract(_ *cobra.Command, args []string) error {
	c, err := cmdflags.NewClientForMode()
	if err != nil {
		return err
	}

	failed := 0
	for _, id := range args {
		result, err := c.DeleteContract(id)
		if err != nil && !errors.Is(err, client.ErrDeletedUnreadableAnswer) {
			output.Error("Failed to delete contract %q: %v", id, err)
			failed++
			continue
		}
		output.Success("contract %q deleted", id)
		if err != nil {
			output.Warn("contract %q may still be served by a gateway: the answer of the API could not be read", id)
			continue
		}
		contract := strconv.Quote(id)
		if result.Name != "" { // Gateways know the contract as tenant:name, not by its ID.
			contract = fmt.Sprintf("%q (ID %q)", c.TenantID()+":"+result.Name, id)
		}
		warnContractGateways(contract, result.Gateways)
	}

	if failed > 0 {
		return fmt.Errorf("%d resource(s) failed to delete", failed)
	}

	return nil
}

// warnContractGateways names the gateways where a deleted contract is, or may be, still served.
func warnContractGateways(contract string, gateways map[string]string) {
	var served, notChecked []string
	for _, name := range slices.Sorted(maps.Keys(gateways)) {
		switch gateways[name] {
		case "served":
			served = append(served, strconv.Quote(name))
		case "not_found": // Only one replica answered: this proves nothing, so say nothing.
		default:
			notChecked = append(notChecked, strconv.Quote(name))
		}
	}
	if len(served) > 0 {
		output.Warn("a contract with the same tenant and name as %s is still served by: %s. Nothing was deleted on the gateways.",
			contract, strings.Join(served, ", "))
	}
	if len(notChecked) > 0 {
		output.Warn("these gateways could not be checked and may still serve a contract with the same tenant and name as %s: %s",
			contract, strings.Join(notChecked, ", "))
	}
}

func newDeleteServiceAccountCmd() *cobra.Command {
	return &cobra.Command{
		Use:     "service-account <id> [id...]",
		Aliases: []string{"service-accounts", "sa"},
		Short:   "Delete one or more service accounts",
		Args:    cobra.MinimumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			c, err := cmdflags.NewClientForMode()
			if err != nil {
				return err
			}
			return deleteResources(args, "service-account", c.DeleteServiceAccount)
		},
	}
}

func newDeletePlanCmd() *cobra.Command {
	return &cobra.Command{
		Use:     "plan <id> [id...]",
		Aliases: []string{"plans"},
		Short:   "Delete one or more subscription plans",
		Args:    cobra.MinimumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			c, err := cmdflags.NewClientForMode()
			if err != nil {
				return err
			}
			return deleteResources(args, "plan", c.DeletePlan)
		},
	}
}

func newDeleteWebhookCmd() *cobra.Command {
	return &cobra.Command{
		Use:     "webhook <id> [id...]",
		Aliases: []string{"webhooks", "wh"},
		Short:   "Delete one or more webhooks",
		Args:    cobra.MinimumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			c, err := cmdflags.NewClientForMode()
			if err != nil {
				return err
			}
			return deleteResources(args, "webhook", c.DeleteWebhook)
		},
	}
}

func newDeleteMCPServerCmd() *cobra.Command {
	return &cobra.Command{
		Use:     "mcpserver <id> [id...]",
		Aliases: []string{"mcpservers", "mcp-server"},
		Short:   "Delete one or more MCP servers",
		Long: `Delete one or more MCP servers by ID. Requires an admin role.

Examples:
  stoactl delete mcpserver srv-1
  stoactl delete mcpserver srv-1 srv-2`,
		Args: cobra.MinimumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			c, err := cmdflags.NewClientForMode()
			if err != nil {
				return err
			}
			return deleteResources(args, "mcpserver", c.DeleteMCPServer)
		},
	}
}

// deleteResources is a generic batch-delete helper. It iterates over IDs,
// calls the deleteFn for each, accumulates errors, and returns a summary error.
func deleteResources(ids []string, kind string, deleteFn func(string) error) error {
	var errors []error
	for _, id := range ids {
		if err := deleteFn(id); err != nil {
			output.Error("Failed to delete %s %q: %v", kind, id, err)
			errors = append(errors, err)
			continue
		}
		output.Success("%s %q deleted", kind, id)
	}

	if len(errors) > 0 {
		return fmt.Errorf("%d resource(s) failed to delete", len(errors))
	}

	return nil
}
