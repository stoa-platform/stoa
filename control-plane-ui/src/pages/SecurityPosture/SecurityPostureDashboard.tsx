import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import {
  RefreshCw,
  Shield,
  AlertTriangle,
  CheckCircle,
  MinusCircle,
  XCircle,
  Lock,
  Eye,
  FileWarning,
  ExternalLink,
  Fingerprint,
  Key,
  ArrowUpDown,
  ChevronUp,
  ChevronDown,
  Ban,
  EyeOff,
  Ticket,
  Timer,
  Activity,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { Schemas } from '@stoa/shared/api-types';
import { useAuth } from '../../contexts/AuthContext';
import { apiService } from '../../services/api';
import { CardSkeleton } from '@stoa/shared/components/Skeleton';
import { StatCard } from '@stoa/shared/components/StatCard';
import { ScoreGauge, type ScoreGaugeProps } from '@stoa/shared/components/ScoreGauge';
import { errorDetail } from '../../utils/errors';

const AUTO_REFRESH_INTERVAL = 30_000;
const ACTIVE_TENANT_KEY = 'stoa-active-tenant';
const NO_DATA = '—';

type SeverityLevel = 'critical' | 'high' | 'medium' | 'low';
type SortField = 'severity' | 'category';
type SortDirection = 'asc' | 'desc';

interface SecurityFinding {
  id: string;
  category: string;
  severity: SeverityLevel;
  title: string;
  description: string;
  resource: string;
  detected_at: string;
  status: 'open' | 'resolved' | 'suppressed';
}

type DriftItem = Schemas['EntityDriftDetail']['items'][number] & { entity_type: string };

interface TokenBindingStatus {
  strategy: string;
  label: string;
  description: string;
  dpop_enforced: boolean;
  mtls_enforced: boolean;
  dpop_available: boolean;
  mtls_available: boolean;
  replay_protection: boolean;
}

interface SecurityScan {
  id: string;
  scan_type: string;
  status: 'completed' | 'failed' | 'running';
  started_at: string;
  completed_at: string | null;
  findings_count: number;
  duration_seconds: number | null;
}

const SEVERITY_CONFIG: Record<SeverityLevel, { bg: string; text: string; label: string }> = {
  critical: {
    bg: 'bg-red-100 dark:bg-red-900/30',
    text: 'text-red-700 dark:text-red-400',
    label: 'Critical',
  },
  high: {
    bg: 'bg-orange-100 dark:bg-orange-900/30',
    text: 'text-orange-700 dark:text-orange-400',
    label: 'High',
  },
  medium: {
    bg: 'bg-yellow-100 dark:bg-yellow-900/30',
    text: 'text-yellow-700 dark:text-yellow-400',
    label: 'Medium',
  },
  low: {
    bg: 'bg-blue-100 dark:bg-blue-900/30',
    text: 'text-blue-700 dark:text-blue-400',
    label: 'Low',
  },
};

const SEVERITY_ORDER: Record<SeverityLevel, number> = {
  critical: 0,
  high: 1,
  medium: 2,
  low: 3,
};

function SeverityBadge({ severity }: { severity: SeverityLevel }) {
  const cfg = SEVERITY_CONFIG[severity];
  return (
    <span className={`inline-flex px-2 py-0.5 rounded text-xs font-medium ${cfg.bg} ${cfg.text}`}>
      {cfg.label}
    </span>
  );
}

/** Color of a count that should be zero. An unknown count (null) has no color. */
function countColor(count: number | null, limit: number): string | undefined {
  if (count === null) return undefined;
  if (count === 0) return 'text-green-600';
  return count > limit ? 'text-red-600' : 'text-yellow-600';
}

/** One line of the compliance list. Null: no data says whether the check passes. */
function ComplianceCheck({ label, pass }: { label: string; pass: boolean | null }) {
  const { t } = useTranslation();
  const Icon = pass === null ? MinusCircle : pass ? CheckCircle : XCircle;
  const color = pass === null ? 'text-muted' : pass ? 'text-green-500' : 'text-red-500';
  return (
    <li className="flex items-center gap-2">
      <Icon className={`h-4 w-4 ${color} flex-shrink-0`} />
      <span className="text-sm text-neutral-700 dark:text-neutral-300">{label}</span>
      <span className={pass === null ? 'ml-auto text-xs text-muted' : 'sr-only'}>
        {pass === null ? t('common.unavailable') : pass ? 'Passed' : 'Failed'}
      </span>
    </li>
  );
}

/** The shared gauge needs a number: an unknown score is shown as unavailable instead. */
function OptionalScoreGauge({
  score,
  ...gauge
}: Omit<ScoreGaugeProps, 'score'> & { score: number | null }) {
  const { t } = useTranslation();
  if (score !== null) return <ScoreGauge score={score} {...gauge} />;
  return (
    <StatCard
      label={gauge.title}
      value={NO_DATA}
      icon={gauge.icon}
      subtitle={t('common.unavailable')}
    />
  );
}

/** Score from the findings only: drift and authentication failures are shown next to it. */
function computeSecurityScore(findings: SecurityFinding[]): number {
  const openFindings = findings.filter((f) => f.status === 'open');

  // Scanner findings (trivy, kubescape) get full penalty weight
  const scannerFindings = openFindings.filter(
    (f) => f.category !== 'audit' && f.category !== 'security_event'
  );
  // Audit-derived findings get reduced weight (operational events, not CVEs)
  const auditFindings = openFindings.filter(
    (f) => f.category === 'audit' || f.category === 'security_event'
  );

  let score = 100;

  // Scanner findings: full weight per finding
  score -= scannerFindings.filter((f) => f.severity === 'critical').length * 15;
  score -= scannerFindings.filter((f) => f.severity === 'high').length * 8;
  score -= scannerFindings.filter((f) => f.severity === 'medium').length * 3;

  // Audit findings: capped penalty (many events ≠ many vulns)
  const auditCritical = auditFindings.filter((f) => f.severity === 'critical').length;
  const auditHigh = auditFindings.filter((f) => f.severity === 'high').length;
  const auditMedium = auditFindings.filter((f) => f.severity === 'medium').length;
  score -= Math.min(auditCritical, 5) * 5;
  score -= Math.min(auditHigh, 10) * 2;
  score -= Math.min(auditMedium, 20) * 1;

  return Math.max(0, Math.min(100, Math.round(score)));
}

export function SecurityPostureDashboard() {
  const { t } = useTranslation();
  const { user, isReady, hasPermission } = useAuth();
  // Null means unknown: a source that cannot be read is neither a zero nor a passed check.
  const [findings, setFindings] = useState<SecurityFinding[] | null>(null);
  const [authFailures, setAuthFailures] = useState<number | null>(null);
  const [driftCount, setDriftCount] = useState<number | null>(null);
  const [driftItems, setDriftItems] = useState<DriftItem[]>([]);
  const [tokenBinding, setTokenBinding] = useState<TokenBindingStatus | null>(null);
  const [scans, setScans] = useState<SecurityScan[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filterSeverity, setFilterSeverity] = useState<SeverityLevel | 'all'>('all');
  const [sortField, setSortField] = useState<SortField>('severity');
  const [sortDirection, setSortDirection] = useState<SortDirection>('asc');

  const tenantId = localStorage.getItem(ACTIVE_TENANT_KEY) || user?.tenant_id || 'default';

  const canManageFindings = hasPermission('admin:servers');

  const handleAcknowledgeAll = async () => {
    const openItems = (findings ?? []).filter((f) => f.status === 'open');
    if (openItems.length === 0) return;
    if (!confirm(`Resolve all ${openItems.length} open findings?`)) return;
    try {
      await Promise.all(
        openItems.map((f) => apiService.post(`/v1/security/${tenantId}/findings/${f.id}/resolve`))
      );
      setFindings((prev) => prev && prev.map((f) => ({ ...f, status: 'resolved' as const })));
    } catch {
      setError('Failed to resolve some findings');
    }
  };

  const handleSuppressLow = async () => {
    const lowFindings = (findings ?? []).filter((f) => f.status === 'open' && f.severity === 'low');
    if (lowFindings.length === 0) return;
    if (!confirm(`Suppress ${lowFindings.length} low-severity findings?`)) return;
    try {
      await Promise.all(
        lowFindings.map((f) => apiService.post(`/v1/security/${tenantId}/findings/${f.id}/resolve`))
      );
      setFindings(
        (prev) =>
          prev &&
          prev.map((f) =>
            f.severity === 'low' && f.status === 'open'
              ? { ...f, status: 'suppressed' as const }
              : f
          )
      );
    } catch {
      setError('Failed to suppress low findings');
    }
  };

  const mountedRef = useRef(true);

  const loadData = useCallback(async () => {
    // P1-1: allSettled per-slice (the pre-existing per-promise `.catch`
    // already returned defaults, so we now use allSettled for consistency
    // and to cover any non-axios throw in the chain).
    const [findingsResult, securityResult, driftResult, tokenBindingResult, scansResult] =
      await Promise.allSettled([
        apiService.get<{
          findings: Array<{
            id: string;
            severity: SeverityLevel;
            rule_name: string;
            description: string | null;
            resource_name: string | null;
            created_at: string;
            status: string;
            scanner: string;
          }>;
          total: number;
        }>(`/v1/security/${tenantId}/findings`),
        apiService.get<Schemas['SecurityEventsResponse']>(`/v1/audit/${tenantId}/security`),
        apiService.get<Schemas['DriftReportResponse']>('/v1/admin/governance/drift'),
        apiService.get<TokenBindingStatus>(`/v1/security/${tenantId}/token-binding`),
        apiService.get<{ scans: SecurityScan[] }>(`/v1/security/${tenantId}/scans`),
      ]);

    if (!mountedRef.current) return;

    // An answer without a list of findings is unavailable, not empty.
    const reported =
      findingsResult.status === 'fulfilled' ? findingsResult.value.data?.findings : null;
    if (Array.isArray(reported)) {
      const realFindings: SecurityFinding[] = reported.map((f) => ({
        id: f.id,
        category: f.scanner,
        severity: f.severity,
        title: f.rule_name,
        description: f.description || 'No description',
        resource: f.resource_name || tenantId,
        detected_at: f.created_at,
        status: f.status === 'resolved' ? ('resolved' as const) : ('open' as const),
      }));
      setFindings(realFindings);
    } else {
      setFindings(null);
      console.error('Failed to load security findings');
    }
    const events = securityResult.status === 'fulfilled' ? securityResult.value.data : null;
    setAuthFailures(events?.summary?.auth_failure ?? null);
    const drift = driftResult.status === 'fulfilled' ? driftResult.value.data : null;
    setDriftCount(drift?.total_drifted ?? null);
    setDriftItems(
      (drift?.entities ?? []).flatMap(({ entity_type, items }) =>
        items.map((item) => ({ ...item, entity_type }))
      )
    );
    setTokenBinding(
      tokenBindingResult.status === 'fulfilled' ? tokenBindingResult.value.data : null
    );
    if (scansResult.status === 'fulfilled') setScans(scansResult.value.data.scans || []);

    const allFailed = [
      findingsResult,
      securityResult,
      driftResult,
      tokenBindingResult,
      scansResult,
    ].every((r) => r.status === 'rejected');
    if (allFailed) {
      const err: unknown = findingsResult.status === 'rejected' ? findingsResult.reason : null;
      setError(errorDetail(err) || 'Failed to load security data');
    } else {
      setError(null);
    }
    if (mountedRef.current) setLoading(false);
  }, [tenantId]);

  useEffect(() => {
    mountedRef.current = true;
    if (isReady) loadData();
    return () => {
      mountedRef.current = false;
    };
  }, [isReady, loadData]);

  useEffect(() => {
    if (!isReady) return;
    const interval = setInterval(loadData, AUTO_REFRESH_INTERVAL);
    return () => clearInterval(interval);
  }, [isReady, loadData]);

  const unavailable = t('common.unavailable');
  const securityScore = findings && computeSecurityScore(findings);
  const openFindings = (findings ?? []).filter((f) => f.status === 'open');
  const countOpen = (severity: SeverityLevel) =>
    findings && openFindings.filter((f) => f.severity === severity).length;

  const filteredFindings =
    filterSeverity === 'all'
      ? openFindings
      : openFindings.filter((f) => f.severity === filterSeverity);

  const toggleSort = (field: SortField) => {
    if (sortField === field) {
      setSortDirection((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortField(field);
      setSortDirection('asc');
    }
  };

  const sortedFindings = useMemo(() => {
    return [...filteredFindings].sort((a, b) => {
      const multiplier = sortDirection === 'asc' ? 1 : -1;
      if (sortField === 'severity') {
        return (SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity]) * multiplier;
      }
      return a.category.localeCompare(b.category) * multiplier;
    });
  }, [filteredFindings, sortField, sortDirection]);

  function SortIcon({ field }: { field: SortField }) {
    if (sortField !== field) {
      return <ArrowUpDown className="h-3 w-3 ml-1 inline opacity-40" />;
    }
    return sortDirection === 'asc' ? (
      <ChevronUp className="h-3 w-3 ml-1 inline" />
    ) : (
      <ChevronDown className="h-3 w-3 ml-1 inline" />
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">Security Posture</h1>
          <p className="text-sm text-neutral-500 dark:text-neutral-400 mt-1">
            Compliance findings, security score, configuration assessment
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={loadData}
            className="flex items-center gap-2 border border-neutral-300 dark:border-neutral-600 text-neutral-700 dark:text-neutral-300 px-3 py-2 rounded-lg text-sm hover:bg-neutral-50 dark:hover:bg-neutral-700"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Error banner */}
      {error && (
        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 px-4 py-3 rounded-lg flex items-center justify-between">
          <span className="text-sm">{error}</span>
          <button
            onClick={() => setError(null)}
            className="text-red-500 hover:text-red-700 dark:hover:text-red-300"
          >
            &times;
          </button>
        </div>
      )}

      {loading ? (
        <div className="space-y-6">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            {[1, 2, 3, 4].map((i) => (
              <CardSkeleton key={i} className="h-24" />
            ))}
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <CardSkeleton className="h-48" />
            <CardSkeleton className="h-48 lg:col-span-2" />
          </div>
        </div>
      ) : (
        <>
          {/* KPI Row */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <StatCard
              label="Open Findings"
              value={findings ? openFindings.length : NO_DATA}
              icon={FileWarning}
              colorClass={countColor(findings && openFindings.length, 5)}
              subtitle={
                findings
                  ? `${countOpen('critical')} critical, ${countOpen('high')} high`
                  : unavailable
              }
            />
            <StatCard
              label="Auth Failures (24h)"
              value={authFailures ?? NO_DATA}
              icon={Lock}
              colorClass={countColor(authFailures, 50)}
              subtitle={authFailures === null ? unavailable : 'Failed authentication attempts'}
            />
            <StatCard
              label="Config Drift"
              value={driftCount ?? NO_DATA}
              icon={AlertTriangle}
              colorClass={countColor(driftCount, 3)}
              subtitle={driftCount === null ? unavailable : 'Out-of-sync resources'}
            />
            {securityScore === null ? (
              <StatCard
                label="Compliance"
                value={NO_DATA}
                icon={MinusCircle}
                subtitle={unavailable}
              />
            ) : (
              <StatCard
                label="Compliance"
                value={securityScore >= 80 ? 'Passing' : 'At Risk'}
                icon={securityScore >= 80 ? CheckCircle : XCircle}
                colorClass={securityScore >= 80 ? 'text-green-600' : 'text-red-600'}
                subtitle="DORA / NIS2 readiness"
              />
            )}
          </div>

          {/* Severity Breakdown Cards */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            {(
              [
                { level: 'critical' as SeverityLevel, count: countOpen('critical') },
                { level: 'high' as SeverityLevel, count: countOpen('high') },
                { level: 'medium' as SeverityLevel, count: countOpen('medium') },
                { level: 'low' as SeverityLevel, count: countOpen('low') },
              ] as const
            ).map(({ level, count }) => {
              const cfg = SEVERITY_CONFIG[level];
              return (
                <div
                  key={level}
                  data-testid={`severity-card-${level}`}
                  className={`rounded-lg border p-4 ${cfg.bg} border-opacity-50`}
                >
                  <div className={`text-xs font-medium uppercase ${cfg.text}`}>{cfg.label}</div>
                  <div className={`text-2xl font-bold mt-1 ${cfg.text}`}>{count ?? NO_DATA}</div>
                  <div className="text-xs text-neutral-500 dark:text-neutral-400 mt-1">
                    {count === null ? unavailable : 'open findings'}
                  </div>
                </div>
              );
            })}
          </div>

          {/* Score + Findings Row */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            {/* Security Score Gauge */}
            <div className="space-y-4">
              <OptionalScoreGauge
                title="Security Score"
                score={securityScore}
                max={100}
                icon={Shield}
                thresholds={[
                  {
                    min: 80,
                    label: 'Good',
                    bg: 'bg-green-500',
                    text: 'text-green-700 dark:text-green-400',
                  },
                  {
                    min: 60,
                    label: 'Fair',
                    bg: 'bg-yellow-500',
                    text: 'text-yellow-700 dark:text-yellow-400',
                  },
                  {
                    min: 0,
                    label: 'At Risk',
                    bg: 'bg-red-500',
                    text: 'text-red-700 dark:text-red-400',
                  },
                ]}
              />

              {/* Compliance Checklist */}
              <div className="bg-white dark:bg-neutral-800 rounded-lg shadow p-4">
                <h2 className="text-sm font-semibold text-neutral-700 dark:text-neutral-300 uppercase mb-3">
                  Compliance Checks
                </h2>
                <ul className="space-y-2">
                  <ComplianceCheck
                    label="mTLS enforcement"
                    pass={tokenBinding?.mtls_enforced ?? null}
                  />
                  <ComplianceCheck
                    label="DPoP token binding"
                    pass={tokenBinding?.dpop_enforced ?? null}
                  />
                  <ComplianceCheck
                    label="Auth policy active"
                    pass={authFailures === null ? null : authFailures < 50}
                  />
                  <ComplianceCheck
                    label="No config drift"
                    pass={driftCount === null ? null : driftCount === 0}
                  />
                  {/* No API reports these two: the page cannot claim that they pass. */}
                  <ComplianceCheck label="Audit logging enabled" pass={null} />
                  <ComplianceCheck label="PII masking active" pass={null} />
                </ul>
              </div>
            </div>

            {/* Findings Table */}
            <div className="lg:col-span-2 bg-white dark:bg-neutral-800 rounded-lg shadow overflow-hidden">
              <div className="flex items-center justify-between p-4 border-b border-neutral-100 dark:border-neutral-700">
                <h2 className="text-sm font-semibold text-neutral-700 dark:text-neutral-300 uppercase">
                  Security Findings
                </h2>
                <div className="flex items-center gap-2">
                  <select
                    aria-label="Severity"
                    value={filterSeverity}
                    onChange={(e) => setFilterSeverity(e.target.value as SeverityLevel | 'all')}
                    className="text-xs border border-neutral-300 dark:border-neutral-600 bg-white dark:bg-neutral-700 text-neutral-700 dark:text-neutral-300 rounded-lg px-2 py-1"
                  >
                    <option value="all">All Severities</option>
                    <option value="critical">Critical</option>
                    <option value="high">High</option>
                    <option value="medium">Medium</option>
                    <option value="low">Low</option>
                  </select>
                </div>
              </div>
              {sortedFindings.length > 0 ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase border-b border-neutral-100 dark:border-neutral-700">
                        <th className="px-4 py-3">Finding</th>
                        <th
                          className="px-4 py-3 cursor-pointer select-none"
                          aria-sort={
                            sortField === 'severity'
                              ? sortDirection === 'asc'
                                ? 'ascending'
                                : 'descending'
                              : 'none'
                          }
                        >
                          <button
                            type="button"
                            onClick={() => toggleSort('severity')}
                            className="inline-flex items-center focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-700 dark:focus-visible:outline-primary-300"
                          >
                            Severity
                            <SortIcon field="severity" />
                          </button>
                        </th>
                        <th
                          className="px-4 py-3 cursor-pointer select-none"
                          aria-sort={
                            sortField === 'category'
                              ? sortDirection === 'asc'
                                ? 'ascending'
                                : 'descending'
                              : 'none'
                          }
                        >
                          <button
                            type="button"
                            onClick={() => toggleSort('category')}
                            className="inline-flex items-center focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary-700 dark:focus-visible:outline-primary-300"
                          >
                            Category
                            <SortIcon field="category" />
                          </button>
                        </th>
                        <th className="px-4 py-3 text-right">Occurrences</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-neutral-50 dark:divide-neutral-700">
                      {sortedFindings.map((finding) => (
                        <tr
                          key={finding.id}
                          className="hover:bg-neutral-50 dark:hover:bg-neutral-750"
                        >
                          <td className="px-4 py-3">
                            <div className="font-medium text-neutral-900 dark:text-white">
                              {finding.title}
                            </div>
                            <div className="text-xs text-neutral-500 dark:text-neutral-400 mt-0.5">
                              {finding.description}
                            </div>
                          </td>
                          <td className="px-4 py-3">
                            <SeverityBadge severity={finding.severity} />
                          </td>
                          <td className="px-4 py-3 text-neutral-600 dark:text-neutral-400">
                            {finding.category}
                          </td>
                          <td className="px-4 py-3 text-right text-neutral-700 dark:text-neutral-300">
                            {finding.description.match(/\d+/)?.[0] || '—'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="flex flex-col items-center justify-center py-12">
                  <Shield
                    className={`h-8 w-8 mb-2 ${findings ? 'text-green-400 dark:text-green-600' : 'text-muted'}`}
                  />
                  <p className="text-sm text-neutral-500 dark:text-neutral-400">
                    {findings ? 'No open security findings' : unavailable}
                  </p>
                </div>
              )}
            </div>
          </div>

          {/* Token Binding Status (CAB-438) */}
          {tokenBinding && (
            <div className="bg-white dark:bg-neutral-800 rounded-lg shadow p-4">
              <div className="flex items-center justify-between mb-4">
                <div className="flex items-center gap-2">
                  <Fingerprint className="h-5 w-5 text-indigo-500" />
                  <h2 className="text-sm font-semibold text-neutral-700 dark:text-neutral-300 uppercase">
                    Token Binding
                  </h2>
                </div>
                <span
                  className={`inline-flex px-2 py-0.5 rounded text-xs font-medium ${
                    tokenBinding.strategy === 'auto'
                      ? 'bg-yellow-100 dark:bg-yellow-900/30 text-yellow-700 dark:text-yellow-400'
                      : 'bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400'
                  }`}
                >
                  {tokenBinding.label}
                </span>
              </div>
              <p className="text-sm text-neutral-500 dark:text-neutral-400 mb-4">
                {tokenBinding.description}
              </p>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                {[
                  {
                    icon: Key,
                    label: 'DPoP (RFC 9449)',
                    active: tokenBinding.dpop_enforced,
                    available: tokenBinding.dpop_available,
                  },
                  {
                    icon: Lock,
                    label: 'mTLS (RFC 8705)',
                    active: tokenBinding.mtls_enforced,
                    available: tokenBinding.mtls_available,
                  },
                  {
                    icon: Shield,
                    label: 'Replay Protection',
                    active: tokenBinding.replay_protection,
                    available: true,
                  },
                  {
                    icon: Fingerprint,
                    label: 'Sender Constraint',
                    active: tokenBinding.dpop_enforced || tokenBinding.mtls_enforced,
                    available: true,
                  },
                ].map((item) => (
                  <div
                    key={item.label}
                    className={`flex items-center gap-2 p-3 rounded-lg border ${
                      item.active
                        ? 'border-green-200 dark:border-green-800 bg-green-50 dark:bg-green-900/20'
                        : item.available
                          ? 'border-yellow-200 dark:border-yellow-800 bg-yellow-50 dark:bg-yellow-900/20'
                          : 'border-neutral-200 dark:border-neutral-700 bg-neutral-50 dark:bg-neutral-900'
                    }`}
                  >
                    <item.icon
                      className={`h-4 w-4 flex-shrink-0 ${
                        item.active
                          ? 'text-green-500'
                          : item.available
                            ? 'text-yellow-500'
                            : 'text-muted'
                      }`}
                    />
                    <div>
                      <div className="text-xs font-medium text-neutral-900 dark:text-white">
                        {item.label}
                      </div>
                      <div
                        className={`text-xs ${
                          item.active
                            ? 'text-green-600 dark:text-green-400'
                            : item.available
                              ? 'text-yellow-600 dark:text-yellow-400'
                              : 'text-neutral-500'
                        }`}
                      >
                        {item.active ? 'Enforced' : item.available ? 'Available' : 'N/A'}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Scan History Timeline */}
          {scans.length > 0 && (
            <div className="bg-white dark:bg-neutral-800 rounded-lg shadow p-4">
              <div className="flex items-center gap-2 mb-4">
                <Activity className="h-5 w-5 text-blue-500" />
                <h2 className="text-sm font-semibold text-neutral-700 dark:text-neutral-300 uppercase">
                  Scan History
                </h2>
              </div>
              <div className="space-y-3">
                {scans.slice(0, 10).map((scan) => (
                  <div
                    key={scan.id}
                    className="flex items-center justify-between p-3 rounded-lg border border-neutral-100 dark:border-neutral-700"
                  >
                    <div className="flex items-center gap-3">
                      {scan.status === 'completed' ? (
                        <CheckCircle className="h-4 w-4 text-green-500 flex-shrink-0" />
                      ) : scan.status === 'failed' ? (
                        <XCircle className="h-4 w-4 text-red-500 flex-shrink-0" />
                      ) : (
                        <Timer className="h-4 w-4 text-yellow-500 flex-shrink-0 animate-pulse" />
                      )}
                      <div>
                        <span className="text-sm font-medium text-neutral-900 dark:text-white">
                          {scan.scan_type}
                        </span>
                        <span className="text-xs text-neutral-500 dark:text-neutral-400 ml-2">
                          {new Date(scan.started_at).toLocaleString()}
                        </span>
                      </div>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="text-xs text-neutral-500 dark:text-neutral-400">
                        {scan.findings_count} findings
                      </span>
                      {scan.duration_seconds != null && (
                        <span className="text-xs text-muted">{scan.duration_seconds}s</span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Quick Actions (RBAC-gated) */}
          {canManageFindings && openFindings.length > 0 && (
            <div className="bg-white dark:bg-neutral-800 rounded-lg shadow p-4">
              <h2 className="text-sm font-semibold text-neutral-700 dark:text-neutral-300 uppercase mb-3">
                Quick Actions
              </h2>
              <div className="flex flex-wrap gap-3">
                <button
                  onClick={handleAcknowledgeAll}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg border border-neutral-300 dark:border-neutral-600 text-sm text-neutral-700 dark:text-neutral-300 hover:bg-neutral-50 dark:hover:bg-neutral-700"
                >
                  <Ban className="h-4 w-4" />
                  Acknowledge All
                </button>
                <button
                  onClick={handleSuppressLow}
                  className="flex items-center gap-2 px-4 py-2 rounded-lg border border-neutral-300 dark:border-neutral-600 text-sm text-neutral-700 dark:text-neutral-300 hover:bg-neutral-50 dark:hover:bg-neutral-700"
                >
                  <EyeOff className="h-4 w-4" />
                  Suppress Low
                </button>
                <button className="flex items-center gap-2 px-4 py-2 rounded-lg border border-neutral-300 dark:border-neutral-600 text-sm text-neutral-700 dark:text-neutral-300 hover:bg-neutral-50 dark:hover:bg-neutral-700">
                  <Ticket className="h-4 w-4" />
                  Create Ticket
                </button>
              </div>
            </div>
          )}

          {/* Drift Detection */}
          {driftItems.length > 0 && (
            <div className="bg-white dark:bg-neutral-800 rounded-lg shadow p-4">
              <div className="flex items-center justify-between mb-4">
                <h2 className="text-sm font-semibold text-neutral-700 dark:text-neutral-300 uppercase">
                  Configuration Drift
                </h2>
                <a
                  href="/drift"
                  className="text-xs text-blue-600 dark:text-blue-400 hover:underline flex items-center gap-1"
                >
                  Full Report
                  <ExternalLink className="h-3 w-3" />
                </a>
              </div>
              <div className="space-y-2">
                {driftItems.slice(0, 5).map((item, i) => (
                  <div
                    key={i}
                    className="flex items-center justify-between p-3 rounded-lg border border-neutral-100 dark:border-neutral-700"
                  >
                    <div className="flex items-center gap-3">
                      <Eye className="h-4 w-4 text-orange-500 flex-shrink-0" />
                      <div>
                        <span className="text-sm font-medium text-neutral-900 dark:text-white">
                          {item.entity_name}
                        </span>
                        <span className="text-xs text-neutral-500 dark:text-neutral-400 ml-2">
                          {item.entity_type}
                        </span>
                      </div>
                    </div>
                    <span className="text-xs text-orange-600 dark:text-orange-400 font-medium">
                      {item.drift_type}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

export default SecurityPostureDashboard;
