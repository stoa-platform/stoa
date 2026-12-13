import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Schemas } from '@stoa/shared/api-types';
import { Button } from '@stoa/shared/components/Button';
import { getEnvLabel } from '@stoa/shared/constants/environments';
import { apiService } from '../services/api';
import type { GatewayInstance } from '../types';

type Props = { tenantId: string; apiId: string; canDeploy: boolean };

function renderError(error: Error | null) {
  if (!error) return null;
  const detail = (error as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
  const message = typeof detail === 'string' ? detail : JSON.stringify(detail ?? undefined);
  return <p role="alert">{message || error.message}</p>;
}

const selectClass = 'ml-2 rounded border bg-white p-2 dark:border-neutral-700 dark:bg-neutral-900';

export function ApiGatewayAssignmentsPanel({ tenantId, apiId, canDeploy }: Props) {
  const client = useQueryClient();
  const [environment, setEnvironment] = useState('dev');
  const queryKey = ['api-gateway-assignments', tenantId, apiId];
  const assignments = useQuery<Schemas['AssignmentListResponse']>({
    queryKey,
    queryFn: () => apiService.getApiGatewayAssignments(tenantId, apiId),
  });
  const { data: options, error: gatewayError } = useQuery({
    queryKey: ['assignment-gateways', tenantId, environment],
    queryFn: async () => {
      const params = { tenant_id: tenantId, environment, page_size: 100 };
      const gateways: GatewayInstance[] = [];
      for (let page = 1; ; page++) {
        const { items, total = 0 } = await apiService.getGatewayInstances({ ...params, page });
        gateways.push(...items);
        // Tenant admins can receive the visible page count as total, even on a full page.
        if (items.length < params.page_size && page * params.page_size >= total) break;
      }
      return gateways.filter(({ tenant_id, visibility }) => {
        if (tenant_id != null && tenant_id !== tenantId) return false;
        const allowed = visibility?.tenant_ids;
        return !allowed?.length || allowed.includes(tenantId);
      });
    },
    enabled: canDeploy,
  });
  const change = useMutation({
    mutationFn: (input: Schemas['AssignmentCreate'] | string) =>
      typeof input === 'string'
        ? apiService.deleteApiGatewayAssignment(tenantId, apiId, input)
        : apiService.createApiGatewayAssignment(tenantId, apiId, input),
    onSuccess: () => client.invalidateQueries({ queryKey }),
  });

  return (
    <section data-testid="gateway-assignments-panel" aria-label="Gateway assignments">
      <h3 className="mb-3 font-semibold">Gateway assignments</h3>
      {renderError(assignments.error)}
      {renderError(gatewayError)}
      {renderError(change.error)}
      {assignments.isLoading && <p>Loading assignments…</p>}
      {assignments.data?.items.length === 0 && <p>No gateway assignments.</p>}
      <ul className="divide-y dark:divide-neutral-700">
        {assignments.data?.items.map((item) => {
          const name = item.gateway_display_name || item.gateway_name || item.gateway_id;
          return (
            <li key={item.id} className="flex flex-wrap items-center gap-4 py-2">
              <span className="w-24">{getEnvLabel(item.environment)}</span>
              <span className="flex-1 break-all font-medium">{name}</span>
              <span>
                Auto-deploy: <strong>{item.auto_deploy ? 'Enabled' : 'Disabled'}</strong>
              </span>
              {canDeploy && (
                <Button
                  size="sm"
                  variant="secondary"
                  aria-label={`Remove ${name} from ${item.environment}`}
                  disabled={change.isPending}
                  onClick={() => change.mutate(item.id)}
                >
                  Remove
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      {canDeploy && (
        <form
          className="mt-3 flex flex-wrap items-center gap-4 text-sm"
          onChange={change.isError ? change.reset : undefined}
          onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            const gateway_id = String(data.get('gateway'));
            change.mutate({ gateway_id, environment, auto_deploy: data.has('autoDeploy') });
          }}
        >
          <label>
            Environment
            <select className={selectClass} onChange={(e) => setEnvironment(e.target.value)}>
              <option value="dev">Development</option>
              <option value="staging">Staging</option>
              <option value="production">Production</option>
            </select>
          </label>
          <label>
            Gateway
            <select key={environment} className={selectClass} name="gateway" required>
              <option value="">{options?.length === 0 ? 'No gateways' : 'Select gateway'}</option>
              {options?.map((gw) => (
                <option key={gw.id} value={gw.id}>
                  {gw.display_name || gw.name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" name="autoDeploy" />
            Auto-deploy
          </label>
          <Button type="submit" size="sm" disabled={change.isPending || !options?.length}>
            Add assignment
          </Button>
        </form>
      )}
    </section>
  );
}
