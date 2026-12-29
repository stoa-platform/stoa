import React from 'react';
import { AxiosError, type AxiosHeaders, type InternalAxiosRequestConfig } from 'axios';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SchemaViewer } from '../../components/tools/SchemaViewer';
import { TryItForm } from '../../components/tools/TryItForm';
import type { MCPInputSchema } from '../../types';
import { apiClient } from '../../services/api';
import { apiCatalogService } from '../../services/apiCatalog';
import { gatewaysService } from '../../services/gateways';
import { marketplaceService } from '../../services/marketplace';
import { mcpClient } from '../../services/mcpClient';
import { mcpServersService } from '../../services/mcpServers';

function expectFixedPrimitives(calls: unknown[][], forbidden: string[]): void {
  expect(calls.length).toBeGreaterThan(0);
  for (const args of calls) {
    for (const arg of args) {
      expect(['string', 'number']).toContain(typeof arg);
      if (typeof arg === 'string') {
        for (const token of forbidden) expect(arg).not.toContain(token);
      }
    }
  }
}

function makeHttpErr(url: string, status: number, message: string, detail: string): AxiosError {
  const cfg: InternalAxiosRequestConfig = { url, headers: {} as AxiosHeaders };
  const res = { status, statusText: 'Error', headers: {}, config: cfg, data: { detail } };
  return new AxiosError(message, 'ERR_BAD_RESPONSE', cfg, {}, res);
}

function makeNetErr(url: string, message: string): AxiosError {
  const cfg: InternalAxiosRequestConfig = { url, headers: {} as AxiosHeaders };
  return new AxiosError(message, 'ERR_NETWORK', cfg, { ok: false });
}

describe('regression/CAB-3100 portal client diagnostics', () => {
  let errorSpy: ReturnType<typeof vi.spyOn>;
  let warnSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  describe('HTTP error simulation', () => {
    it('logs fixed context and numeric status on apiClient and mcpClient and propagates rejection', async () => {
      const apiErr = makeHttpErr('/v1/synthetic-http', 503, 'synthetic-http-msg', 'synthetic-body');
      await expect(
        apiClient.get('/v1/synthetic-http', { adapter: () => Promise.reject(apiErr) })
      ).rejects.toBe(apiErr);
      expect(errorSpy).toHaveBeenCalledWith('API: Request failed', 503);
      expectFixedPrimitives(errorSpy.mock.calls, ['synthetic-http-msg', 'synthetic-body']);

      const mcpErr = makeHttpErr('/v1/synthetic-tool', 422, 'synthetic-mcp-msg', 'synthetic-mcp');
      await expect(
        mcpClient.post('/v1/synthetic-tool', {}, { adapter: () => Promise.reject(mcpErr) })
      ).rejects.toBe(mcpErr);
      expect(warnSpy).toHaveBeenCalledWith('MCP: Invalid tool arguments', 422);
      expectFixedPrimitives(warnSpy.mock.calls, ['synthetic-mcp-msg', 'synthetic-mcp']);
    });

    it('logs fixed context and numeric status in gateways and marketplace services', async () => {
      const httpErr = {
        message: 'synthetic-svc-msg',
        response: { status: 502, data: { detail: 'synthetic-svc-body' } },
      };

      vi.spyOn(apiClient, 'get').mockRejectedValueOnce(httpErr);
      expect(await gatewaysService.getGateway('synthetic-gw-99')).toBeNull();
      expect(errorSpy).toHaveBeenCalledWith('Failed to fetch gateway', 502);
      expectFixedPrimitives(errorSpy.mock.calls, [
        'synthetic-gw-99',
        'synthetic-svc-msg',
        'synthetic-svc-body',
      ]);

      errorSpy.mockClear();
      vi.spyOn(apiCatalogService, 'listAPIs').mockRejectedValueOnce(httpErr);
      vi.spyOn(mcpServersService, 'getServers').mockResolvedValueOnce([]);
      expect(await marketplaceService.getFeaturedItems()).toEqual([]);
      expect(errorSpy).toHaveBeenCalledWith('Failed to fetch featured items', 502);
      expectFixedPrimitives(errorSpy.mock.calls, ['synthetic-svc-msg', 'synthetic-svc-body']);
    });
  });

  describe('network error simulation', () => {
    it('omits free-form messages on network errors and preserves rejection and fallbacks', async () => {
      const apiNetErr = makeNetErr('/v1/synthetic-net', 'synthetic-api-net');
      await expect(
        apiClient.get('/v1/synthetic-net', { adapter: () => Promise.reject(apiNetErr) })
      ).rejects.toBe(apiNetErr);
      expect(errorSpy).toHaveBeenCalledWith('API: No response received');
      expectFixedPrimitives(errorSpy.mock.calls, ['synthetic-api-net']);

      errorSpy.mockClear();
      const mcpNetErr = makeNetErr('/v1/synthetic-mcp-net', 'synthetic-mcp-net');
      await expect(
        mcpClient.get('/v1/synthetic-mcp-net', { adapter: () => Promise.reject(mcpNetErr) })
      ).rejects.toBe(mcpNetErr);
      expect(errorSpy).toHaveBeenCalledWith('MCP: No response received');
      expectFixedPrimitives(errorSpy.mock.calls, ['synthetic-mcp-net']);

      errorSpy.mockClear();
      vi.spyOn(apiClient, 'get').mockRejectedValueOnce(new Error('synthetic-offline-msg'));
      expect(await gatewaysService.listGateways()).toEqual({
        items: [],
        total: 0,
        page: 1,
        page_size: 20,
      });
      expect(errorSpy).toHaveBeenCalledWith('Failed to fetch gateways');
      expectFixedPrimitives(errorSpy.mock.calls, ['synthetic-offline-msg']);
    });
  });

  describe('form exception simulation', () => {
    const schema: MCPInputSchema = {
      type: 'object',
      properties: { query: { type: 'string' } },
      required: ['query'],
    };

    it('surfaces TryItForm invoke errors and omits objects on clipboard copy failures', async () => {
      const onInvoke = vi.fn().mockRejectedValueOnce(new Error('synthetic-invoke-error'));
      const { unmount } = render(
        React.createElement(TryItForm, { schema, toolName: 'synthetic-tool', onInvoke })
      );

      fireEvent.change(screen.getByPlaceholderText('Enter query...'), {
        target: { value: 'synthetic-value' },
      });
      fireEvent.click(screen.getByRole('button', { name: /Invoke Tool/i }));
      expect(await screen.findByText('synthetic-invoke-error')).toBeInTheDocument();
      expect(errorSpy).not.toHaveBeenCalled();
      unmount();

      Object.defineProperty(navigator, 'clipboard', {
        configurable: true,
        value: { writeText: vi.fn().mockRejectedValue(new Error('synthetic-copy-detail')) },
      });

      render(
        React.createElement(TryItForm, {
          schema,
          toolName: 'synthetic-tool',
          onInvoke: vi.fn().mockResolvedValue({ ok: true }),
        })
      );
      fireEvent.change(screen.getByPlaceholderText('Enter query...'), {
        target: { value: 'synthetic-value' },
      });
      fireEvent.click(screen.getByRole('button', { name: /Invoke Tool/i }));
      await screen.findByText('Response');
      const buttons = screen.getAllByRole('button');
      fireEvent.click(buttons[buttons.length - 1]);

      await waitFor(() => expect(errorSpy).toHaveBeenCalledWith('Failed to copy'));
      expectFixedPrimitives(errorSpy.mock.calls, ['synthetic-copy-detail']);

      errorSpy.mockClear();
      const schemaView = render(React.createElement(SchemaViewer, { schema }));
      fireEvent.click(within(schemaView.container).getByRole('button', { name: /Copy/i }));
      await waitFor(() => expect(errorSpy).toHaveBeenCalledWith('Failed to copy schema'));
      expectFixedPrimitives(errorSpy.mock.calls, ['synthetic-copy-detail']);
    });
  });
});
