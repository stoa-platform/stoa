import { useState } from 'react';
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Schemas } from '@stoa/shared/api-types';
import { Button } from '@stoa/shared/components/Button';
import { useConfirm } from '@stoa/shared/components/ConfirmDialog';
import { getEnvLabel } from '@stoa/shared/constants/environments';
import { apiService } from '../services/api';
import type { GatewayInstance } from '../types';
type Props = { tenantId: string; apiId: string; canDeploy: boolean; isCpiAdmin?: boolean };
const selectClass = 'ml-2 rounded border bg-white p-2 dark:border-neutral-700 dark:bg-neutral-900';
function renderError(action: string, error: Error | null) {
  if (!error) return null;
  const detail = (error as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
  const message = Array.isArray(detail) ? detail.map((e) => e?.msg).join(', ') : detail;
  return <p role="alert">{`Could not ${action}: ${message || error.message}`}</p>;
}
export function ApiGatewayAssignmentsPanel({ tenantId, apiId, canDeploy, isCpiAdmin }: Props) {
  const client = useQueryClient();
  const [confirm, dialog] = useConfirm();
  const [environment, setEnvironment] = useState('dev');
  const queryKey = ['api-gateway-assignments', tenantId, apiId];
  const assignments = useQuery<Schemas['AssignmentListResponse']>({
    queryKey,
    queryFn: () => apiService.getApiGatewayAssignments(tenantId, apiId),
  });
  const list = useInfiniteQuery({
    queryKey: ['assignment-gateways', tenantId, environment, isCpiAdmin],
    initialPageParam: 1,
    queryFn: async ({ pageParam }) => {
      const params = { tenant_id: tenantId, environment, page_size: 100 };
      const found = new Map<string, GatewayInstance>();
      // Tenant totals count visible rows on this page only. Bound each search and allow more.
      for (let page = pageParam; page < pageParam + 2; page++) {
        const { items, total } = await apiService.getGatewayInstances({ ...params, page });
        for (const gw of items) found.set(gw.id, gw);
        if (isCpiAdmin && page * params.page_size >= total) return { found };
      }
      return { found, next: pageParam + 2 };
    },
    getNextPageParam: (batch) => batch.next,
    enabled: canDeploy,
  });
  const all = new Map(list.data?.pages.flatMap(({ found }) => [...found]));
  const options = [...all.values()].filter(({ tenant_id, visibility }) => {
    if (tenant_id != null && tenant_id !== tenantId) return false;
    const allowed = visibility?.tenant_ids;
    return !allowed?.length || allowed.includes(tenantId);
  });
  const emptyLabel = list.hasNextPage ? 'No gateways found yet' : 'No gateways';
  const { mutate, error, reset, isPending, variables } = useMutation({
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
      {renderError('load gateways', list.error)}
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
          onChange={error && typeof variables !== 'string' ? reset : undefined}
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
              <option value="">
                {options.length || !list.data ? 'Select gateway' : emptyLabel}
              </option>
              {options.map((gw) => (
                <option key={gw.id} value={gw.id}>
                  {gw.display_name || gw.name}
                </option>
              ))}
            </select>
          </label>
          {list.hasNextPage && (
            <Button variant="link" loading={list.isFetching} onClick={() => list.fetchNextPage()}>
              Check gateways from page {list.data?.pages[list.data.pages.length - 1].next}
            </Button>
          )}
          <label>
            <input type="checkbox" name="autoDeploy" /> Auto-deploy
          </label>
          <Button type="submit" size="sm" disabled={isPending || !options.length}>
            Add assignment
          </Button>
        </form>
      )}
    </section>
  );
}
