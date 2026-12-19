import { Field, FieldLabel, FieldSelect, Form, FormError } from '@stoa/shared/components/Field';
import { Modal, ModalTitle } from '@stoa/shared/components/Modal';
import { useState, useEffect, useMemo } from 'react';
import { X, AlertCircle, CheckCircle2, Search } from 'lucide-react';
import { apiService } from '../../services/api';
import type { API, GatewayDeployment } from '../../types';
import { getEnvLabel, normalizeEnvironment } from '@stoa/shared/constants/environments';

interface GatewayOption {
  id: string;
  name: string;
  display_name: string;
  gateway_type: string;
  environment: string;
}

interface DeployableEnv {
  environment: string;
  deployable: boolean;
  promotion_status: string;
}

interface ExistingDeployment {
  gateway_instance_id: string;
  sync_status: string;
}

interface Tenant {
  id: string;
  name: string;
}

interface DeployAPIDialogProps {
  onClose: () => void;
  onDeployed: () => void;
  /** Pre-select an API (from API Detail page). Format: "tenantId:apiName" */
  preselectedApiKey?: string;
  /** Pre-select the target environment when opening from the API catalog. */
  preselectedEnvironment?: string;
}

function sameEnvironment(left: string, right: string): boolean {
  return normalizeEnvironment(left) === normalizeEnvironment(right);
}

export function DeployAPIDialog({
  onClose,
  onDeployed,
  preselectedApiKey,
  preselectedEnvironment,
}: DeployAPIDialogProps) {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [selectedTenant, setSelectedTenant] = useState('');
  const [apis, setApis] = useState<API[]>([]);
  const [gateways, setGateways] = useState<GatewayOption[]>([]);
  const [selectedApi, setSelectedApi] = useState('');
  const [selectedEnv, setSelectedEnv] = useState('');
  const [selectedGateways, setSelectedGateways] = useState<string[]>([]);
  const [deployableEnvs, setDeployableEnvs] = useState<DeployableEnv[]>([]);
  const [existingDeployments, setExistingDeployments] = useState<ExistingDeployment[]>([]);
  const [apiSearchTerm, setApiSearchTerm] = useState('');
  const [loading, setLoading] = useState(true);
  const [loadingApis, setLoadingApis] = useState(false);
  const [loadingEnvs, setLoadingEnvs] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Load tenants and gateways on mount
  useEffect(() => {
    async function loadData() {
      // P1-1: allSettled — tenants and gateways are independent; partial
      // failure should not leave the dialog completely unusable.
      const [tenantResult, gwResult] = await Promise.allSettled([
        apiService.getTenants(),
        apiService.getGatewayInstances({ page_size: 100 }),
      ]);
      let tenantList: Awaited<ReturnType<typeof apiService.getTenants>> | undefined;
      if (tenantResult.status === 'fulfilled') {
        tenantList = tenantResult.value;
        setTenants(tenantList);
      } else {
        console.error('Failed to load tenants');
      }
      if (gwResult.status === 'fulfilled') {
        setGateways(gwResult.value.items);
      } else {
        console.error('Failed to load gateway instances');
      }

      // Auto-select first tenant (or preselected)
      if (tenantList) {
        if (preselectedApiKey) {
          const [tenantId] = preselectedApiKey.split(':');
          setSelectedTenant(tenantId);
        } else if (tenantList.length > 0) {
          setSelectedTenant(tenantList[0].id);
        }
      }

      if (tenantResult.status === 'rejected' && gwResult.status === 'rejected') {
        setError('Failed to load data');
      }
      setLoading(false);
    }
    loadData();
  }, [preselectedApiKey]);

  // Load APIs when tenant changes (from Git, same as /apis page)
  useEffect(() => {
    if (!selectedTenant) {
      setApis([]);
      setSelectedApi('');
      return;
    }

    setLoadingApis(true);
    apiService
      .getApis(selectedTenant)
      .then((result) => {
        setApis(result);
        // Auto-select preselected API
        if (preselectedApiKey) {
          const [, apiName] = preselectedApiKey.split(':');
          const found = result.find((a) => a.name === apiName || a.id === apiName);
          if (found) setSelectedApi(found.name);
        }
      })
      .catch(() => setApis([]))
      .finally(() => setLoadingApis(false));
  }, [selectedTenant, preselectedApiKey]);

  // Load deployable environments when API is selected
  useEffect(() => {
    if (!selectedApi || !selectedTenant) {
      setDeployableEnvs([]);
      setSelectedEnv('');
      return;
    }

    setLoadingEnvs(true);
    // Use the deploy endpoint which will ensure-sync the API to catalog
    apiService
      .getDeployableEnvironments(selectedTenant, selectedApi)
      .then((result) => {
        setDeployableEnvs(result.environments);
        const requestedEnv = preselectedEnvironment
          ? result.environments.find(
              (env) => env.deployable && sameEnvironment(env.environment, preselectedEnvironment)
            )
          : undefined;
        const firstDeployable = result.environments.find((e) => e.deployable);
        if (requestedEnv) {
          setSelectedEnv(requestedEnv.environment);
        } else if (firstDeployable) {
          setSelectedEnv(firstDeployable.environment);
        }
      })
      .catch(() => {
        // If API not in catalog yet, dev is always deployable
        setDeployableEnvs([
          { environment: 'dev', deployable: true, promotion_status: 'not_required' },
          { environment: 'staging', deployable: false, promotion_status: 'not_promoted' },
          { environment: 'production', deployable: false, promotion_status: 'not_promoted' },
        ]);
        setSelectedEnv(
          preselectedEnvironment && sameEnvironment(preselectedEnvironment, 'dev')
            ? preselectedEnvironment
            : 'dev'
        );
      })
      .finally(() => setLoadingEnvs(false));
  }, [selectedApi, selectedTenant, preselectedEnvironment]);

  // Load existing deployments when env changes
  useEffect(() => {
    if (!selectedEnv) {
      setExistingDeployments([]);
      return;
    }
    apiService
      .getGatewayDeployments({ environment: selectedEnv, page_size: 100 })
      .then((result) => {
        setExistingDeployments(
          result.items
            .filter((d: GatewayDeployment) => {
              const apiName = d.desired_state?.api_name as string;
              const apiId = d.desired_state?.api_id as string;
              return apiName === selectedApi || apiId === selectedApi;
            })
            .map((d: GatewayDeployment) => ({
              gateway_instance_id: d.gateway_instance_id,
              sync_status: d.sync_status,
            }))
        );
      })
      .catch(() => setExistingDeployments([]));
  }, [selectedEnv, selectedApi]);

  // Filter APIs by search term
  const filteredApis = useMemo(() => {
    if (!apiSearchTerm) return apis;
    const term = apiSearchTerm.toLowerCase();
    return apis.filter(
      (api) =>
        api.name.toLowerCase().includes(term) ||
        (api.version && api.version.toLowerCase().includes(term))
    );
  }, [apis, apiSearchTerm]);

  // Filter gateways by selected environment, accepting both `prod` and
  // `production` wire shapes. ADF-8 forbids keeping cross-env gateway targets.
  const filteredGateways = useMemo(
    () => gateways.filter((gw) => selectedEnv && sameEnvironment(gw.environment, selectedEnv)),
    [gateways, selectedEnv]
  );

  const selectedGatewayIdsForEnv = useMemo(() => {
    const validGatewayIds = new Set(filteredGateways.map((gw) => gw.id));
    return selectedGateways.filter((id) => validGatewayIds.has(id));
  }, [filteredGateways, selectedGateways]);

  useEffect(() => {
    if (!selectedEnv) return;
    const validGatewayIds = new Set(filteredGateways.map((gw) => gw.id));
    setSelectedGateways((prev) => {
      const next = prev.filter((id) => validGatewayIds.has(id));
      if (next.length === prev.length) return prev;
      return next;
    });
  }, [filteredGateways, selectedEnv]);

  const isAlreadyDeployed = (gwId: string) =>
    existingDeployments.some((d) => d.gateway_instance_id === gwId && d.sync_status === 'synced');

  const toggleGateway = (id: string) => {
    setSelectedGateways((prev) =>
      prev.includes(id) ? prev.filter((g) => g !== id) : [...prev, id]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedApi || !selectedEnv || !selectedTenant || selectedGatewayIdsForEnv.length === 0) {
      return;
    }

    setSubmitting(true);
    setError(null);

    try {
      await apiService.deployApiToEnv(selectedTenant, selectedApi, {
        environment: selectedEnv,
        gateway_ids: selectedGatewayIdsForEnv,
      });
      onDeployed();
    } catch (err) {
      const detail =
        err && typeof err === 'object'
          ? (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail
          : undefined;
      const message: unknown = Array.isArray(detail) ? detail[0]?.msg : detail;
      setError(typeof message === 'string' && message.trim() ? message : 'Failed to deploy API');
    } finally {
      setSubmitting(false);
    }
  };

  const getEnvironmentLabel = (env: string) => getEnvLabel(env);

  return (
    <Modal
      onClose={onClose}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50"
    >
      <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-xl w-full max-w-2xl mx-4">
        {/* Header */}
        <div className="flex items-center justify-between border-b dark:border-neutral-700 px-6 py-4">
          <ModalTitle as="h2" className="text-lg font-semibold text-neutral-900 dark:text-white">
            Deploy API to Gateways
          </ModalTitle>
          <button
            aria-label="Close dialog"
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-muted hover:bg-neutral-100 dark:hover:bg-neutral-700 hover:text-neutral-600 dark:hover:text-neutral-300"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Body */}
        <Form error={error} onSubmit={handleSubmit} className="p-6 space-y-5">
          {error && (
            <FormError className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 px-4 py-3 rounded-lg text-sm flex items-center gap-2">
              <AlertCircle className="h-4 w-4 flex-shrink-0" />
              {error}
            </FormError>
          )}

          {loading ? (
            <div className="space-y-4 py-4">
              <div className="space-y-2">
                <div className="h-4 w-32 bg-neutral-200 dark:bg-neutral-700 rounded animate-pulse" />
                <div className="h-10 w-full bg-neutral-200 dark:bg-neutral-700 rounded animate-pulse" />
              </div>
              <div className="space-y-2">
                <div className="h-4 w-28 bg-neutral-200 dark:bg-neutral-700 rounded animate-pulse" />
                <div className="h-32 w-full bg-neutral-200 dark:bg-neutral-700 rounded animate-pulse" />
              </div>
            </div>
          ) : (
            <>
              {/* Tenant Selection */}
              {tenants.length > 1 && (
                <Field>
                  <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                    Tenant
                  </FieldLabel>
                  <FieldSelect
                    value={selectedTenant}
                    onChange={(e) => {
                      setSelectedTenant(e.target.value);
                      setApiSearchTerm('');
                      setSelectedApi('');
                      setSelectedEnv('');
                      setSelectedGateways([]);
                    }}
                    required
                    disabled={!!preselectedApiKey}
                    className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500 disabled:opacity-60"
                  >
                    <option value="">Select a tenant...</option>
                    {tenants.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name || t.id}
                      </option>
                    ))}
                  </FieldSelect>
                </Field>
              )}

              {/* API Selection (from Git, same source as /apis page) */}
              <Field>
                <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                  API
                </FieldLabel>
                {loadingApis ? (
                  <div className="h-10 w-full bg-neutral-200 dark:bg-neutral-700 rounded animate-pulse" />
                ) : apis.length === 0 && selectedTenant ? (
                  <p className="text-sm text-neutral-500 dark:text-neutral-400">
                    No APIs found for this tenant.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {apis.length > 5 && !preselectedApiKey && (
                      <div className="relative">
                        <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted" />
                        <input
                          aria-label="Search APIs"
                          type="text"
                          placeholder="Search APIs..."
                          value={apiSearchTerm}
                          onChange={(e) => setApiSearchTerm(e.target.value)}
                          className="w-full pl-10 pr-3 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg text-sm bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500"
                        />
                      </div>
                    )}
                    <FieldSelect
                      value={selectedApi}
                      onChange={(e) => {
                        setSelectedApi(e.target.value);
                        setSelectedEnv('');
                        setSelectedGateways([]);
                      }}
                      required
                      disabled={!!preselectedApiKey || !selectedTenant}
                      size={filteredApis.length > 5 ? 6 : undefined}
                      className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500 disabled:opacity-60"
                    >
                      {!selectedApi && filteredApis.length <= 5 && (
                        <option value="">Select an API...</option>
                      )}
                      {filteredApis.map((api) => (
                        <option key={api.name} value={api.name}>
                          {api.name} v{api.version}
                        </option>
                      ))}
                    </FieldSelect>
                    {apiSearchTerm && filteredApis.length === 0 && (
                      <p className="text-xs text-neutral-500 dark:text-neutral-400">
                        No APIs match &quot;{apiSearchTerm}&quot;
                      </p>
                    )}
                  </div>
                )}
              </Field>

              {/* Environment Selection */}
              {selectedApi && (
                <Field>
                  <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                    Environment
                  </FieldLabel>
                  {loadingEnvs ? (
                    <div className="h-10 w-full bg-neutral-200 dark:bg-neutral-700 rounded animate-pulse" />
                  ) : (
                    <FieldSelect
                      value={selectedEnv}
                      onChange={(e) => {
                        setSelectedEnv(e.target.value);
                        setSelectedGateways([]);
                      }}
                      required
                      className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                    >
                      <option value="">Select environment...</option>
                      {deployableEnvs.map((env) => (
                        <option
                          key={env.environment}
                          value={env.environment}
                          disabled={!env.deployable}
                        >
                          {getEnvironmentLabel(env.environment)}
                          {!env.deployable ? ' (not promoted)' : ''}
                        </option>
                      ))}
                    </FieldSelect>
                  )}
                </Field>
              )}

              {/* Gateway Multi-Select */}
              {selectedEnv && (
                <fieldset>
                  <legend className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-2">
                    Target Gateways ({getEnvironmentLabel(selectedEnv)})
                  </legend>
                  {filteredGateways.length === 0 ? (
                    <p className="text-sm text-neutral-500 dark:text-neutral-400">
                      No gateways registered in {getEnvironmentLabel(selectedEnv)}.
                    </p>
                  ) : (
                    <div className="space-y-2 max-h-48 overflow-y-auto border border-neutral-200 dark:border-neutral-600 rounded-lg p-3">
                      {filteredGateways.map((gw) => {
                        const deployed = isAlreadyDeployed(gw.id);
                        return (
                          <label
                            key={gw.id}
                            className={`flex items-center gap-3 p-2 rounded-lg cursor-pointer ${
                              deployed
                                ? 'opacity-60 bg-green-50 dark:bg-green-900/10'
                                : 'hover:bg-neutral-50 dark:hover:bg-neutral-700'
                            }`}
                          >
                            <input
                              type="checkbox"
                              checked={deployed || selectedGateways.includes(gw.id)}
                              onChange={() => !deployed && toggleGateway(gw.id)}
                              disabled={deployed}
                              className="h-4 w-4 rounded border-neutral-300 text-blue-600 focus:ring-blue-500 disabled:opacity-50"
                            />
                            <div className="flex-1 min-w-0">
                              <p className="text-sm font-medium text-neutral-900 dark:text-white">
                                {gw.display_name}
                              </p>
                              <p className="text-xs text-neutral-500 dark:text-neutral-400">
                                {gw.gateway_type}
                              </p>
                            </div>
                            {deployed && (
                              <span className="flex items-center gap-1 text-xs text-green-600 dark:text-green-400">
                                <CheckCircle2 className="h-3.5 w-3.5" />
                                Synced
                              </span>
                            )}
                          </label>
                        );
                      })}
                    </div>
                  )}
                </fieldset>
              )}
            </>
          )}

          {/* Actions */}
          <div className="flex justify-end gap-3 pt-2 border-t dark:border-neutral-700">
            <button
              type="button"
              onClick={onClose}
              className="border border-neutral-300 dark:border-neutral-600 text-neutral-700 dark:text-neutral-300 px-4 py-2 rounded-lg text-sm hover:bg-neutral-50 dark:hover:bg-neutral-700"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={
                submitting || !selectedApi || !selectedEnv || selectedGatewayIdsForEnv.length === 0
              }
              className="bg-blue-600 text-white px-4 py-2 rounded-lg text-sm hover:bg-blue-700 disabled:opacity-50"
            >
              {submitting
                ? 'Deploying...'
                : `Deploy to ${selectedGatewayIdsForEnv.length} gateway${
                    selectedGatewayIdsForEnv.length !== 1 ? 's' : ''
                  }`}
            </button>
          </div>
        </Form>
      </div>
    </Modal>
  );
}
