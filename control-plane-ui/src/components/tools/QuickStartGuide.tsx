import { useEffect, useRef, useState } from 'react';
import { Copy, Check, Terminal, Code, Cpu } from 'lucide-react';
import type { MCPTool } from '../../types';
import { config } from '../../config';

interface QuickStartGuideProps {
  tool: MCPTool;
}

type TabType = 'claude-desktop' | 'python' | 'curl';

export function QuickStartGuide({ tool }: QuickStartGuideProps) {
  const [activeTab, setActiveTab] = useState<TabType>('claude-desktop');
  const [copyStatus, setCopyStatus] = useState<'idle' | 'copied' | 'error'>('idle');
  const copied = copyStatus === 'copied';
  const copyTimer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(copyTimer.current), []);

  const mcpGatewayUrl = config.services.mcpGateway.url;

  const tabs: { id: TabType; label: string; icon: React.ReactNode }[] = [
    { id: 'claude-desktop', label: 'Claude Desktop', icon: <Cpu className="h-4 w-4" /> },
    { id: 'python', label: 'Python SDK', icon: <Code className="h-4 w-4" /> },
    { id: 'curl', label: 'cURL', icon: <Terminal className="h-4 w-4" /> },
  ];

  const generateExampleArgs = (): Record<string, unknown> => {
    const args: Record<string, unknown> = {};
    const properties = tool.inputSchema?.properties || {};
    const required = tool.inputSchema?.required || [];

    for (const [name, prop] of Object.entries(properties)) {
      if (required.includes(name) || Object.keys(args).length < 2) {
        if (prop.enum && prop.enum.length > 0) {
          args[name] = prop.enum[0];
        } else if (prop.default !== undefined) {
          args[name] = prop.default;
        } else {
          switch (prop.type) {
            case 'string':
              args[name] = `example_${name}`;
              break;
            case 'number':
            case 'integer':
              args[name] = 42;
              break;
            case 'boolean':
              args[name] = true;
              break;
            case 'array':
              args[name] = [];
              break;
            case 'object':
              args[name] = {};
              break;
            default:
              args[name] = null;
          }
        }
      }
    }
    return args;
  };

  const exampleArgs = generateExampleArgs();
  const pythonContent = `Use the ${tool.name} tool with: ${JSON.stringify(exampleArgs)}`;

  const codeSnippets: Record<TabType, string> = {
    'claude-desktop': `// claude_desktop_config.json
{
  "mcpServers": {
    "stoa": {
      "command": "npx",
      "args": [
        "-y",
        "@anthropic-ai/mcp-remote",
        "${mcpGatewayUrl}",
        "--header",
        "Authorization: Bearer YOUR_TOKEN"
      ]
    }
  }
}

// After configuring, use the tool in Claude Desktop:
// "Use the ${tool.name} tool to..."`,

    python: `from anthropic import Anthropic
import httpx

# Initialize client with MCP support
client = Anthropic()

# Configure MCP server connection
mcp_config = {
    "servers": {
        "stoa": {
            "url": "${mcpGatewayUrl}",
            "headers": {
                "Authorization": "Bearer YOUR_TOKEN"
            }
        }
    }
}

# Invoke tool via Claude
response = client.messages.create(
    model="claude-sonnet-4-20250514",
    max_tokens=1024,
    tools=[{
        "type": "mcp",
        "server": "stoa",
        "tool": "${tool.name}"
    }],
    messages=[{
        "role": "user",
        "content": ${JSON.stringify(pythonContent)}
    }]
)

print(response.content)`,

    curl: `# List available tools
curl -X GET "${mcpGatewayUrl}/mcp/tools" \\
  -H "Authorization: Bearer YOUR_TOKEN" \\
  -H "Content-Type: application/json"

# Invoke the ${tool.name} tool
curl -X POST "${mcpGatewayUrl}/mcp/tools/invoke" \\
  -H "Authorization: Bearer YOUR_TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{
    "name": "${tool.name}",
    "arguments": ${JSON.stringify(exampleArgs, null, 4).split('\n').join('\n    ')}
  }'`,
  };

  const handleCopy = async () => {
    try {
      if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable');
      await navigator.clipboard.writeText(codeSnippets[activeTab]);
    } catch {
      window.clearTimeout(copyTimer.current);
      setCopyStatus('error');
      return;
    }

    window.clearTimeout(copyTimer.current);
    setCopyStatus('copied');
    copyTimer.current = window.setTimeout(() => setCopyStatus('idle'), 2000);
  };

  return (
    <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700">
      {/* Tabs */}
      <div className="flex border-b border-neutral-200 dark:border-neutral-700">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            className={`flex items-center gap-2 px-4 py-3 text-sm font-medium transition-colors ${
              activeTab === tab.id
                ? 'text-blue-600 border-b-2 border-blue-600 -mb-px bg-blue-50 dark:bg-blue-950/30'
                : 'text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 hover:bg-neutral-50 dark:hover:bg-neutral-700'
            }`}
          >
            {tab.icon}
            {tab.label}
          </button>
        ))}
      </div>

      {/* Code Block */}
      <div className="relative">
        <button
          onClick={handleCopy}
          className="absolute top-3 right-3 p-2 bg-neutral-700 hover:bg-neutral-600 rounded text-neutral-300 transition-colors z-10"
          title={copied ? 'Copied!' : 'Copy to clipboard'}
        >
          {copied ? <Check className="h-4 w-4 text-green-400" /> : <Copy className="h-4 w-4" />}
        </button>
        <pre className="bg-neutral-900 text-neutral-100 p-4 overflow-x-auto text-xs leading-relaxed rounded-b-lg">
          <code>{codeSnippets[activeTab]}</code>
        </pre>
      </div>

      {/* Help Text */}
      <div className="px-4 py-3 bg-neutral-50 dark:bg-neutral-800/50 border-t border-neutral-200 dark:border-neutral-700 rounded-b-lg">
        {copyStatus === 'error' && (
          <p role="alert" className="mb-2 text-sm text-red-600 dark:text-red-400">
            Could not copy to the clipboard. Select the code and copy it manually.
          </p>
        )}
        <p className="text-xs text-neutral-500 dark:text-neutral-400">
          {activeTab === 'claude-desktop' && (
            <>
              Add this configuration to your Claude Desktop config file at{' '}
              <code className="bg-neutral-200 dark:bg-neutral-700 px-1 rounded">
                ~/Library/Application Support/Claude/claude_desktop_config.json
              </code>
            </>
          )}
          {activeTab === 'python' && (
            <>
              Install the Anthropic SDK:{' '}
              <code className="bg-neutral-200 dark:bg-neutral-700 px-1 rounded">
                pip install anthropic
              </code>
            </>
          )}
          {activeTab === 'curl' && (
            <>
              Replace{' '}
              <code className="bg-neutral-200 dark:bg-neutral-700 px-1 rounded">YOUR_TOKEN</code>{' '}
              with your Keycloak access token.
            </>
          )}
        </p>
      </div>
    </div>
  );
}
