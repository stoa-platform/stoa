import { useState, useEffect, useRef } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import {
  ArrowLeft,
  Wrench,
  Tag,
  ExternalLink,
  Clock,
  Code,
  FileJson,
  PlayCircle,
  AlertCircle,
} from 'lucide-react';
import { mcpGatewayService } from '../../services/mcpGatewayApi';
import { ToolSchemaViewer, SchemaJsonViewer, QuickStartGuide } from '../../components/tools';
import { CardSkeleton } from '@stoa/shared/components/Skeleton';
import type { MCPTool, ToolUsageSummary } from '../../types';

type TabType = 'overview' | 'schema' | 'quickstart' | 'usage';

export function ToolDetail() {
  const { toolName } = useParams<{ toolName: string }>();
  const navigate = useNavigate();

  // State
  const [tool, setTool] = useState<MCPTool | null>(null);
  const [usage, setUsage] = useState<ToolUsageSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copyFailed, setCopyFailed] = useState(false);
  const copyAttempt = useRef(0);
  const [activeTab, setActiveTab] = useState<TabType>('overview');

  // Load data
  useEffect(() => {
    let cancelled = false;
    copyAttempt.current++;
    setCopyFailed(false);

    async function loadTool() {
      if (!toolName) return;

      setLoading(true);
      setError(null);

      // P1-1: allSettled — tool details is primary, usage is auxiliary.
      // If usage fails, still render the tool. If tool fails, surface an error.
      const [toolResult, usageResult] = await Promise.allSettled([
        mcpGatewayService.getTool(toolName),
        mcpGatewayService.getToolUsage(toolName, { period: 'month' }),
      ]);
      if (cancelled) return;

      if (toolResult.status === 'fulfilled') {
        setTool(toolResult.value);
      } else {
        console.error('Failed to load tool');
        const err = toolResult.reason;
        setError(err instanceof Error ? err.message : 'Failed to load tool');
      }
      if (usageResult.status === 'fulfilled') {
        setUsage(usageResult.value);
      } else {
        setUsage(null);
      }
      setLoading(false);
    }

    loadTool();
    return () => {
      cancelled = true;
    };
  }, [toolName]);

  const methodColors: Record<string, string> = {
    GET: 'bg-green-100 text-green-800 border-green-200 dark:bg-green-900/30 dark:text-green-400 dark:border-green-800',
    POST: 'bg-blue-100 text-blue-800 border-blue-200 dark:bg-blue-900/30 dark:text-blue-400 dark:border-blue-800',
    PUT: 'bg-yellow-100 text-yellow-800 border-yellow-200 dark:bg-yellow-900/30 dark:text-yellow-400 dark:border-yellow-800',
    PATCH:
      'bg-orange-100 text-orange-800 border-orange-200 dark:bg-orange-900/30 dark:text-orange-400 dark:border-orange-800',
    DELETE:
      'bg-red-100 text-red-800 border-red-200 dark:bg-red-900/30 dark:text-red-400 dark:border-red-800',
  };

  const tabs: { id: TabType; label: string; icon: React.ReactNode }[] = [
    { id: 'overview', label: 'Overview', icon: <Wrench className="h-4 w-4" /> },
    { id: 'schema', label: 'Schema', icon: <FileJson className="h-4 w-4" /> },
    { id: 'quickstart', label: 'Quick Start', icon: <PlayCircle className="h-4 w-4" /> },
    { id: 'usage', label: 'Usage', icon: <Clock className="h-4 w-4" /> },
  ];

  if (loading) {
    return (
      <div className="space-y-6">
        <div className="flex items-center gap-4">
          <div className="h-4 w-4 bg-neutral-200 rounded animate-pulse" />
          <div className="h-4 w-24 bg-neutral-200 rounded animate-pulse" />
        </div>
        <div className="flex items-center gap-6">
          <div className="h-16 w-16 bg-neutral-200 rounded-lg animate-pulse" />
          <div className="space-y-2 flex-1">
            <div className="h-8 w-64 bg-neutral-200 rounded animate-pulse" />
            <div className="h-4 w-96 bg-neutral-200 rounded animate-pulse" />
          </div>
        </div>
        <CardSkeleton className="h-64" />
      </div>
    );
  }

  if (error || !tool) {
    return (
      <div className="space-y-6">
        <button
          onClick={() => navigate('/ai-tools')}
          className="flex items-center gap-2 text-sm text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to catalog
        </button>

        <div className="flex items-center gap-2 p-4 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg text-red-700 dark:text-red-400">
          <AlertCircle className="h-5 w-5 flex-shrink-0" />
          <span className="text-sm">{error || 'Tool not found'}</span>
        </div>
      </div>
    );
  }

  const copySchema = async () => {
    const attempt = ++copyAttempt.current;
    try {
      if (typeof navigator.clipboard?.writeText !== 'function') return setCopyFailed(true);
      await navigator.clipboard.writeText(JSON.stringify(tool.inputSchema, null, 2));
      if (attempt === copyAttempt.current) setCopyFailed(false);
    } catch {
      if (attempt === copyAttempt.current) setCopyFailed(true);
    }
  };

  return (
    <div className="space-y-6">
      {/* Breadcrumb */}
      <nav className="flex items-center gap-2 text-sm">
        <Link
          to="/ai-tools"
          className="text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300"
        >
          AI Tools
        </Link>
        <span className="text-neutral-300 dark:text-neutral-600">/</span>
        <span className="text-neutral-900 dark:text-white font-medium">{tool.name}</span>
      </nav>

      {/* Header */}
      <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 p-6">
        <div className="flex items-start justify-between">
          <div className="flex items-start gap-4">
            <div className="p-3 bg-blue-50 dark:bg-blue-900/30 rounded-lg">
              <Wrench className="h-8 w-8 text-blue-600" />
            </div>
            <div>
              <div className="flex items-center gap-3 mb-1">
                <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">{tool.name}</h1>
                {tool.method && (
                  <span
                    className={`px-2.5 py-0.5 rounded border text-sm font-medium ${
                      methodColors[tool.method] ||
                      'bg-neutral-100 text-neutral-800 border-neutral-200'
                    }`}
                  >
                    {tool.method}
                  </span>
                )}
                {tool.version && (
                  <span className="text-sm text-neutral-500 dark:text-neutral-400">
                    v{tool.version}
                  </span>
                )}
              </div>
              <p className="text-neutral-600 dark:text-neutral-400 max-w-2xl">{tool.description}</p>

              {/* Metadata */}
              <div className="flex flex-wrap items-center gap-4 mt-4">
                {tool.tags && tool.tags.length > 0 && (
                  <div className="flex items-center gap-2">
                    {tool.tags.map((tag) => (
                      <span
                        key={tag}
                        className="inline-flex items-center gap-1 px-2 py-0.5 bg-neutral-100 dark:bg-neutral-700 text-neutral-600 dark:text-neutral-300 rounded text-xs"
                      >
                        <Tag className="h-3 w-3" />
                        {tag}
                      </span>
                    ))}
                  </div>
                )}
                {tool.tenantId && (
                  <span className="text-xs text-muted">Tenant: {tool.tenantId}</span>
                )}
                {tool.endpoint && (
                  <span className="flex items-center gap-1 text-xs text-muted">
                    <ExternalLink className="h-3 w-3" />
                    API-backed
                  </span>
                )}
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Tabs */}
      <div className="border-b border-neutral-200 dark:border-neutral-700">
        <nav className="flex gap-6">
          {tabs.map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`flex items-center gap-2 px-1 py-3 text-sm font-medium border-b-2 transition-colors ${
                activeTab === tab.id
                  ? 'text-blue-600 border-blue-600'
                  : 'text-neutral-500 dark:text-neutral-400 border-transparent hover:text-neutral-700 dark:hover:text-neutral-300 hover:border-neutral-300 dark:hover:border-neutral-500'
              }`}
            >
              {tab.icon}
              {tab.label}
            </button>
          ))}
        </nav>
      </div>

      {/* Tab Content */}
      <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 p-6">
        {activeTab === 'overview' && (
          <div className="space-y-6">
            <div>
              <h3 className="text-lg font-medium text-neutral-900 dark:text-white mb-2">
                Description
              </h3>
              <p className="text-neutral-600 dark:text-neutral-400">{tool.description}</p>
            </div>

            <div>
              <h3 className="text-lg font-medium text-neutral-900 dark:text-white mb-3">
                Parameters
              </h3>
              <ToolSchemaViewer schema={tool.inputSchema} title="Input Parameters" />
            </div>

            {tool.endpoint && (
              <div>
                <h3 className="text-lg font-medium text-neutral-900 dark:text-white mb-2">
                  Backend Endpoint
                </h3>
                <code className="block px-4 py-3 bg-neutral-100 dark:bg-neutral-900 rounded-lg text-sm font-mono text-neutral-800 dark:text-neutral-300">
                  {tool.method} {tool.endpoint}
                </code>
              </div>
            )}
          </div>
        )}

        {activeTab === 'schema' && (
          <div className="space-y-6">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-medium text-neutral-900 dark:text-white">JSON Schema</h3>
              <button
                onClick={copySchema}
                className="flex items-center gap-1 px-3 py-1.5 text-sm text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white transition-colors"
              >
                <Code className="h-4 w-4" />
                Copy JSON
              </button>
            </div>
            {copyFailed && (
              <p role="alert" className="text-sm text-red-700 dark:text-red-400">
                Could not copy the schema to the clipboard. Select and copy the JSON below manually.
              </p>
            )}
            <SchemaJsonViewer schema={tool.inputSchema} />
          </div>
        )}

        {activeTab === 'quickstart' && <QuickStartGuide tool={tool} />}

        {activeTab === 'usage' && (
          <div className="space-y-6">
            {usage ? (
              <>
                <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                  <div className="p-4 bg-neutral-50 dark:bg-neutral-700 rounded-lg">
                    <div className="text-sm text-neutral-500 dark:text-neutral-400 mb-1">
                      Total Calls
                    </div>
                    <div className="text-2xl font-bold text-neutral-900 dark:text-white">
                      {usage.totalCalls.toLocaleString()}
                    </div>
                  </div>
                  <div className="p-4 bg-neutral-50 dark:bg-neutral-700 rounded-lg">
                    <div className="text-sm text-neutral-500 dark:text-neutral-400 mb-1">
                      Success Rate
                    </div>
                    <div className="text-2xl font-bold text-green-600">
                      {(usage.successRate * 100).toFixed(1)}%
                    </div>
                  </div>
                  <div className="p-4 bg-neutral-50 dark:bg-neutral-700 rounded-lg">
                    <div className="text-sm text-neutral-500 dark:text-neutral-400 mb-1">
                      Avg Latency
                    </div>
                    <div className="text-2xl font-bold text-neutral-900 dark:text-white">
                      {usage.avgLatencyMs.toFixed(0)}ms
                    </div>
                  </div>
                  <div className="p-4 bg-neutral-50 dark:bg-neutral-700 rounded-lg">
                    <div className="text-sm text-neutral-500 dark:text-neutral-400 mb-1">
                      Cost Units
                    </div>
                    <div className="text-2xl font-bold text-purple-600">
                      ${usage.totalCostUnits.toFixed(4)}
                    </div>
                  </div>
                </div>

                <div className="text-sm text-neutral-500 dark:text-neutral-400">
                  Usage data for the last {usage.period} ({usage.startDate} - {usage.endDate})
                </div>
              </>
            ) : (
              <div className="text-center py-8 text-neutral-500 dark:text-neutral-400">
                <Clock className="h-12 w-12 mx-auto mb-4 text-neutral-300 dark:text-neutral-600" />
                <p>No usage data available yet.</p>
                <p className="text-sm mt-1">Start using this tool to see usage statistics.</p>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
