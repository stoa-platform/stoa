// SPDX-License-Identifier: Apache-2.0
// Copyright 2024-2026 CAB Ingénierie / Christophe ABOULICAM
package types

import "encoding/json"

// MCPServerSummary represents an MCP server in list responses
type MCPServerSummary struct {
	ID          string `json:"id" yaml:"id"`
	Name        string `json:"name" yaml:"name"`
	DisplayName string `json:"display_name" yaml:"displayName"`
	Category    string `json:"category" yaml:"category"`
	Status      string `json:"status" yaml:"status"`
	TenantID    string `json:"tenant_id,omitempty" yaml:"tenantId,omitempty"`
	ToolCount   int    `json:"tool_count" yaml:"toolCount"`
}

// MCPServerListResponse is the response from listing MCP servers
type MCPServerListResponse struct {
	Servers    []MCPServerSummary `json:"servers" yaml:"servers"`
	TotalCount int                `json:"total_count" yaml:"totalCount"`
}

// MCPToolSummary represents a tool in list responses
type MCPToolSummary struct {
	Name        string `json:"name" yaml:"name"`
	DisplayName string `json:"display_name" yaml:"displayName"`
	Description string `json:"description" yaml:"description"`
	Enabled     bool   `json:"enabled" yaml:"enabled"`
	ServerName  string `json:"server_name" yaml:"serverName"`
}

// MCPToolListResponse is the response from listing tools
type MCPToolListResponse struct {
	Tools []MCPToolSummary `json:"tools" yaml:"tools"`
}

// MCPToolCallResponse is the response from invoking a tool. Content is a list
// of MCP content blocks; IsError tells that the tool itself failed.
type MCPToolCallResponse struct {
	Content json.RawMessage `json:"content" yaml:"content"`
	IsError bool            `json:"isError" yaml:"isError"`
}

// MCPHealthResponse is the health of the MCP subsystem. Seen from the Control
// Plane API it is the state of the registered gateways; gateway /mcp/health
// returns status/protocolVersion/tools/activeSessions.
type MCPHealthResponse struct {
	Status          string `json:"status" yaml:"status"`
	Version         string `json:"version,omitempty" yaml:"version,omitempty"`
	Uptime          string `json:"uptime,omitempty" yaml:"uptime,omitempty"`
	ProtocolVersion string `json:"protocolVersion,omitempty" yaml:"protocolVersion,omitempty"`
	Tools           int    `json:"tools,omitempty" yaml:"tools,omitempty"`
	ActiveSessions  int    `json:"activeSessions,omitempty" yaml:"activeSessions,omitempty"`
	GatewaysOnline  int    `json:"gatewaysOnline,omitempty" yaml:"gatewaysOnline,omitempty"`
	GatewaysTotal   int    `json:"gatewaysTotal,omitempty" yaml:"gatewaysTotal,omitempty"`
}
