// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';
import { config } from '../../config';
import {
  usePortalEnvironment,
  type PortalEnvironmentConfig,
} from '../../contexts/EnvironmentContext';
import { toolsService } from '../../services/tools';
import type { API, MCPTool } from '../../types';
import { SandboxConfirmationModal } from '../testing';
import { TryItForm } from '../tools/TryItForm';

/**
 * Name of the operation, for the tools the gateway names `{tenant}:{api}:{operation}`.
 * It also has tools named after the API id only. They are left out: ids are unique per tenant,
 * and such a tool does not say which tenant it calls.
 */
const operationOf = (tool: MCPTool, api: API): string | undefined => {
  const prefix = `${api.tenantId}:${api.id}:`;
  return tool.name.startsWith(prefix) ? tool.name.slice(prefix.length) || undefined : undefined;
};

export function ApiToolTrial({ api }: { api: API }) {
  const { activeConfig, loading, error } = usePortalEnvironment();
  if (loading) return <Loading />;
  // The portal calls the gateway of its own environment, whatever the one on display
  if (error || !activeConfig?.is_current) {
    return (
      <p className="p-6 text-sm text-neutral-600 dark:text-neutral-400">
        Tools can only be tried in the environment of this portal.
      </p>
    );
  }
  // One trial per environment: neither the tools nor the confirmation carry over
  return <Trial key={activeConfig.name} api={api} environment={activeConfig} />;
}

function Loading() {
  return (
    <div role="status" aria-label="Loading tools" className="flex justify-center py-12">
      <Loader2 className="h-6 w-6 animate-spin text-primary-600" />
    </div>
  );
}

function Trial({ api, environment }: { api: API; environment: PortalEnvironmentConfig }) {
  const [selected, setSelected] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const { data, isPending, isError, refetch } = useQuery({
    queryKey: [environment.name, 'api-tools', api.tenantId, api.id],
    queryFn: async () => (await toolsService.listTools()).tools.filter((t) => operationOf(t, api)),
  });

  if (isPending) return <Loading />;
  if (isError) {
    return (
      <div role="alert" className="p-6 text-sm text-red-700 dark:text-red-400">
        Could not load the tools of this API.{' '}
        <button type="button" onClick={() => refetch()} className="font-medium underline">
          Retry
        </button>
      </div>
    );
  }

  const tool = data.find((t) => t.name === selected) ?? data[0];
  if (!tool) {
    return (
      <p className="p-6 text-sm text-neutral-600 dark:text-neutral-400">
        No tool of this API is available to you. The gateway must publish one tool per operation.
      </p>
    );
  }

  const isProduction = config.portalMode === 'production' || environment.name === 'prod';
  if (isProduction && config.testing.requireSandboxConfirmation && !confirmed) {
    return (
      <div className="space-y-4 p-6 text-sm text-neutral-700 dark:text-neutral-300">
        <p>These tools call the production API and may change its data.</p>
        <button
          type="button"
          onClick={() => setConfirming(true)}
          className="rounded-lg bg-primary-600 px-4 py-2 font-medium text-white hover:bg-primary-700"
        >
          Test on production
        </button>
        <SandboxConfirmationModal
          isOpen={confirming}
          onClose={() => setConfirming(false)}
          onConfirm={() => setConfirmed(true)}
          environmentName={environment.label}
        />
      </div>
    );
  }

  return (
    <div data-testid="api-tool-trial" className="space-y-4 p-6">
      {data.length > 1 && (
        <label className="block text-sm font-medium text-neutral-700 dark:text-neutral-300">
          Operation
          <select
            value={tool.name}
            onChange={(e) => setSelected(e.target.value)}
            className="mt-1 block w-full rounded-lg border border-neutral-300 px-3 py-2 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white"
          >
            {data.map((t) => (
              <option key={t.name} value={t.name}>
                {operationOf(t, api)}
              </option>
            ))}
          </select>
        </label>
      )}
      <p className="text-sm text-neutral-600 dark:text-neutral-400">{tool.description}</p>
      <TryItForm
        schema={tool.inputSchema}
        toolName={tool.name}
        onInvoke={(args, signal) => toolsService.invokeTool(tool.name, args, signal)}
      />
    </div>
  );
}
