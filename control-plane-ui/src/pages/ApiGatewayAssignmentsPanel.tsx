import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Schemas } from '@stoa/shared/api-types';
import { Button } from '@stoa/shared/components/Button';
import { useConfirm } from '@stoa/shared/components/ConfirmDialog';
import { getEnvLabel } from '@stoa/shared/constants/environments';
import { apiService } from '../services/api';
import type { GatewayInstance } from '../types';

type Props = { tenantId: string; apiId: string; canDeploy: boolean };

function renderError(action: string, error: Error | null) {
  if (!error) return null;
  const detail = (error as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
  const message = typeof detail === 'string' ? detail : JSON.stringify(detail ?? undefined);
  return <p role="alert">{`Could not ${action}: ${message || error.message}`}</p>;
}

const selectClass = 'ml-2 rounded border bg-white p-2 dark:border-neutral-700 dark:bg-neutral-900';

export function ApiGatewayAssignmentsPanel({ tenantId, apiId, canDeploy }: Props) {
  const client = useQueryClient();
  const [confirm, dialog] = useConfirm();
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
      const gateways = new Map<string, GatewayInstance>();
      for (let page = 1; page <= 50; page++) {
        const { items, total = 0 } = await apiService.getGatewayInstances({ ...params, page });
        if (!items.length || items.every((gw) => gateways.has(gw.id))) break;
        for (const gw of items) gateways.set(gw.id, gw);
        // Tenant admins receive the visible count for this page, even on partial pages.
        if (total > items.length && gateways.size >= total) break;
      }
      return [...gateways.values()].filter(({ tenant_id, visibility }) => {
        if (tenant_id != null && tenant_id !== tenantId) return false;
        const allowed = visibility?.tenant_ids;
        return !allowed?.length || allowed.includes(tenantId);
      });
    },
    enabled: canDeploy,
  });
  const { mutate, error, reset, isPending } = useMutation({
    mutationFn: (input: Schemas['AssignmentCreate'] | string) =>
      typeof input === 'string'
        ? apiService.deleteApiGatewayAssignment(tenantId, apiId, input)
        : apiService.createApiGatewayAssignment(tenantId, apiId, input),
    onSuccess: () => client.invalidateQueries({ queryKey }),
  });

  return (
    <section data-testid="gateway-assignments-panel" aria-label="Gateway assignments">
      <h3 className="mb-3 font-semibold">Gateway assignments</h3>
      {dialog}
      {renderError('load assignments', assignments.error)}
      {renderError('load gateways', gatewayError)}
      {renderError('save assignment changes', error)}
      {assignments.isLoading && <p>Loading assignments…</p>}
      {assignments.data?.items.length === 0 && <p>No gateway assignments.</p>}
      <ul className="divide-y dark:divide-neutral-700">
        {assignments.data?.items.map((item) => {
          const name = item.gateway_display_name || item.gateway_name || item.gateway_id;
          const label = `Remove ${name} from ${item.environment}`;
          const remove = async () => {
            const title = 'Remove gateway assignment';
            if (await confirm({ title, message: label + '?', variant: 'danger' })) mutate(item.id);
          };
          return (
            <li key={item.id} className="flex flex-wrap items-center gap-4 py-2">
              <span className="w-24">{getEnvLabel(item.environment)}</span>
              <span className="flex-1 break-all font-medium">{name}</span>
              <span>Auto-deploy: {item.auto_deploy ? 'Enabled' : 'Disabled'}</span>
              {canDeploy && (
                <Button variant="link" aria-label={label} disabled={isPending} onClick={remove}>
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
          onChange={error ? reset : undefined}
          onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            const gateway_id = String(data.get('gateway'));
            mutate({ gateway_id, environment, auto_deploy: data.has('autoDeploy') });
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
          <Button type="submit" size="sm" disabled={isPending || !options?.length}>
            Add assignment
          </Button>
        </form>
      )}
    </section>
  );
}
