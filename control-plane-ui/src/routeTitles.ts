// Explicit route patterns keep record identifiers and URL parameters out of the page title.
export type LocalizedTitle = { readonly en: string; readonly fr: string; readonly 'zh-CN': string };

export function routeTitleText(
  title: LocalizedTitle | undefined,
  language: string,
  i18nEnabled: boolean
): string {
  if (!title) return 'Page';
  if (!i18nEnabled) return title.en;
  const [locale] = language.toLowerCase().split('-');
  if (locale === 'fr') return title.fr;
  if (locale === 'zh') return title['zh-CN'];
  return title.en;
}

export const routeTitles: ReadonlyArray<readonly [string, LocalizedTitle]> = [
  ['/', { en: 'Dashboard', fr: 'Tableau de bord', 'zh-CN': '仪表盘' }],
  ['/tenants', { en: 'Tenants', fr: 'Locataires', 'zh-CN': '租户' }],
  ['/apis', { en: 'APIs', fr: 'APIs', 'zh-CN': 'API' }],
  ['/apis/:tenantId/:apiId', { en: 'API Details', fr: "Détails de l'API", 'zh-CN': 'API 详情' }],
  ['/ai-tools', { en: 'AI Tools', fr: 'Outils IA', 'zh-CN': 'AI 工具' }],
  [
    '/ai-tools/subscriptions',
    { en: 'AI Tools / Subscriptions', fr: 'Outils IA / Abonnements', 'zh-CN': 'AI 工具 / 订阅' },
  ],
  [
    '/ai-tools/usage',
    { en: 'AI Tools / Usage', fr: 'Outils IA / Utilisation', 'zh-CN': 'AI 工具 / 用量' },
  ],
  [
    '/ai-tools/:toolName',
    { en: 'AI Tool Details', fr: "Détails de l'outil IA", 'zh-CN': 'AI 工具详情' },
  ],
  ['/applications', { en: 'Applications', fr: 'Applications', 'zh-CN': '应用' }],
  ['/consumers', { en: 'Consumers', fr: 'Consommateurs', 'zh-CN': '消费者' }],
  ['/certificates', { en: 'Certificates', fr: 'Certificats', 'zh-CN': '证书' }],
  ['/subscriptions', { en: 'Subscriptions', fr: 'Abonnements', 'zh-CN': '订阅' }],
  ['/deployments', { en: 'Deployments', fr: 'Déploiements', 'zh-CN': '部署' }],
  ['/monitoring', { en: 'Monitoring', fr: 'Supervision', 'zh-CN': '监控' }],
  ['/errors', { en: 'Errors', fr: 'Erreurs', 'zh-CN': '错误' }],
  ['/mcp-servers', { en: 'MCP Servers', fr: 'Serveurs MCP', 'zh-CN': 'MCP 服务器' }],
  [
    '/external-mcp-servers/:id',
    {
      en: 'External MCP Servers Details',
      fr: 'Détails des serveurs MCP externes',
      'zh-CN': '外部 MCP 服务器详情',
    },
  ],
  ['/mcp-connectors', { en: 'MCP Connectors', fr: 'Connecteurs MCP', 'zh-CN': 'MCP 连接器' }],
  [
    '/external-mcp-servers',
    { en: 'External MCP Servers', fr: 'Serveurs MCP externes', 'zh-CN': '外部 MCP 服务器' },
  ],
  ['/api-deployments', { en: 'API Deployments', fr: "Déploiements d'API", 'zh-CN': 'API 部署' }],
  [
    '/gateway-deployments',
    { en: 'Gateway Deployments', fr: 'Déploiements de passerelle', 'zh-CN': '网关部署' },
  ],
  ['/gateway', { en: 'Gateway', fr: 'Passerelle', 'zh-CN': '网关' }],
  [
    '/gateways/modes',
    { en: 'Gateways / Modes', fr: 'Passerelles / Modes', 'zh-CN': '网关 / 模式' },
  ],
  ['/gateways/:id', { en: 'Gateways Details', fr: 'Détails des passerelles', 'zh-CN': '网关详情' }],
  ['/gateways', { en: 'Gateways', fr: 'Passerelles', 'zh-CN': '网关' }],
  ['/drift', { en: 'Drift', fr: 'Dérive', 'zh-CN': '配置漂移' }],
  [
    '/gateway-observability',
    { en: 'Gateway Observability', fr: 'Observabilité de la passerelle', 'zh-CN': '网关可观测性' },
  ],
  [
    '/gateway-security',
    { en: 'Gateway Security', fr: 'Sécurité de la passerelle', 'zh-CN': '网关安全' },
  ],
  [
    '/gateway-guardrails',
    { en: 'Gateway Guardrails', fr: 'Garde-fous de la passerelle', 'zh-CN': '网关防护措施' },
  ],
  ['/operations', { en: 'Operations', fr: 'Opérations', 'zh-CN': '运维' }],
  ['/my-usage', { en: 'My Usage', fr: 'Mon utilisation', 'zh-CN': '我的用量' }],
  ['/chat-settings', { en: 'Chat Settings', fr: 'Paramètres du chat', 'zh-CN': '聊天设置' }],
  [
    '/tool-permissions',
    { en: 'Tool Permissions', fr: 'Permissions des outils', 'zh-CN': '工具权限' },
  ],
  ['/chat-usage', { en: 'Chat Usage', fr: 'Utilisation du chat', 'zh-CN': '聊天用量' }],
  ['/business', { en: 'Business', fr: 'Activité', 'zh-CN': '业务' }],
  [
    '/admin/prospects',
    { en: 'Admin / Prospects', fr: 'Administration / Prospects', 'zh-CN': '管理 / 潜在客户' },
  ],
  [
    '/admin/access-requests',
    {
      en: 'Admin / Access Requests',
      fr: "Administration / Demandes d'accès",
      'zh-CN': '管理 / 访问申请',
    },
  ],
  [
    '/admin/users',
    { en: 'Admin / Users', fr: 'Administration / Utilisateurs', 'zh-CN': '管理 / 用户' },
  ],
  [
    '/admin/settings',
    { en: 'Admin / Settings', fr: 'Administration / Paramètres', 'zh-CN': '管理 / 设置' },
  ],
  ['/admin/roles', { en: 'Admin / Roles', fr: 'Administration / Rôles', 'zh-CN': '管理 / 角色' }],
  ['/observability', { en: 'Observability', fr: 'Observabilité', 'zh-CN': '可观测性' }],
  [
    '/observability/live-calls',
    {
      en: 'Observability / Live Calls',
      fr: 'Observabilité / Appels en direct',
      'zh-CN': '可观测性 / 实时调用',
    },
  ],
  [
    '/observability/live-calls/trace/:traceId',
    { en: 'Trace Details', fr: 'Détails de la trace', 'zh-CN': '链路详情' },
  ],
  [
    '/observability/security',
    { en: 'Observability / Security', fr: 'Observabilité / Sécurité', 'zh-CN': '可观测性 / 安全' },
  ],
  [
    '/observability/platform',
    {
      en: 'Observability / Platform',
      fr: 'Observabilité / Plateforme',
      'zh-CN': '可观测性 / 平台',
    },
  ],
  [
    '/observability/grafana',
    { en: 'Observability / Grafana', fr: 'Observabilité / Grafana', 'zh-CN': '可观测性 / Grafana' },
  ],
  [
    '/observability/benchmarks',
    {
      en: 'Observability / Benchmarks',
      fr: "Observabilité / Bancs d'essai",
      'zh-CN': '可观测性 / 基准测试',
    },
  ],
  ['/identity', { en: 'Identity', fr: 'Identité', 'zh-CN': '身份管理' }],
  ['/logs', { en: 'Logs', fr: 'Journaux', 'zh-CN': '日志' }],
  [
    '/shadow-discovery',
    { en: 'Shadow Discovery', fr: 'Découverte fantôme', 'zh-CN': '影子 API 发现' },
  ],
  [
    '/token-optimizer',
    { en: 'Token Optimizer', fr: 'Optimiseur de jetons', 'zh-CN': 'Token 优化器' },
  ],
  ['/policies', { en: 'Policies', fr: 'Politiques', 'zh-CN': '策略' }],
  ['/audit-log', { en: 'Audit Log', fr: "Journal d'audit", 'zh-CN': '审计日志' }],
  ['/workflows', { en: 'Workflows', fr: 'Flux de travail', 'zh-CN': '工作流' }],
  ['/backend-apis', { en: 'Backend APIs', fr: 'APIs dorsales', 'zh-CN': '后端 API' }],
  [
    '/backend-apis/:id',
    { en: 'Backend APIs Details', fr: 'Détails des APIs dorsales', 'zh-CN': '后端 API 详情' },
  ],
  ['/eu-catalog', { en: 'EU Catalog', fr: 'Catalogue UE', 'zh-CN': '欧盟目录' }],
  ['/saas-api-keys', { en: 'SaaS API Keys', fr: "Clés d'API SaaS", 'zh-CN': 'SaaS API 密钥' }],
  [
    '/federation/accounts',
    { en: 'Federation / Accounts', fr: 'Fédération / Comptes', 'zh-CN': '联邦 / 账号' },
  ],
  [
    '/federation/accounts/:id',
    {
      en: 'Federation / Accounts Details',
      fr: 'Fédération / Détails des comptes',
      'zh-CN': '联邦 / 账号详情',
    },
  ],
  ['/skills', { en: 'Skills', fr: 'Compétences', 'zh-CN': '技能' }],
  ['/executions', { en: 'Executions', fr: 'Exécutions', 'zh-CN': '执行记录' }],
  [
    '/audience-governance',
    { en: 'Audience Governance', fr: 'Gouvernance des audiences', 'zh-CN': '受众治理' },
  ],
  ['/diagnostics', { en: 'Diagnostics', fr: 'Diagnostics', 'zh-CN': '诊断' }],
  ['/security-posture', { en: 'Security Posture', fr: 'Posture de sécurité', 'zh-CN': '安全态势' }],
  ['/analytics', { en: 'Analytics', fr: 'Analytique', 'zh-CN': '分析' }],
  ['/hegemon', { en: 'Hegemon', fr: 'Hegemon', 'zh-CN': 'Hegemon' }],
  ['/proxy-owner', { en: 'Proxy Owner', fr: 'Propriétaire du proxy', 'zh-CN': '代理负责人' }],
  ['/api-traffic', { en: 'API Traffic', fr: "Trafic d'API", 'zh-CN': 'API 流量' }],
  ['/call-flow', { en: 'Call Flow', fr: "Flux d'appels", 'zh-CN': '调用流程' }],
  [
    '/call-flow/trace/:traceId',
    {
      en: 'Call Flow / Trace Details',
      fr: "Flux d'appels / Détails de la trace",
      'zh-CN': '调用流程 / 链路详情',
    },
  ],
  ['/llm-cost', { en: 'LLM Cost', fr: 'Coût LLM', 'zh-CN': '大模型成本' }],
  ['/webhooks', { en: 'Webhooks', fr: 'Webhooks', 'zh-CN': 'Webhook' }],
  [
    '/credential-mappings',
    { en: 'Credential Mappings', fr: "Correspondances d'identifiants", 'zh-CN': '凭据映射' },
  ],
  ['/contracts', { en: 'Contracts', fr: 'Contrats', 'zh-CN': '契约' }],
  ['/promotions', { en: 'Promotions', fr: 'Promotions', 'zh-CN': '环境晋级' }],
  ['/internal-apis', { en: 'Internal APIs', fr: 'APIs internes', 'zh-CN': '内部 API' }],
  ['/login', { en: 'Login', fr: 'Connexion', 'zh-CN': '登录' }],
  [
    '/mcp-connectors/callback',
    { en: 'Connector Callback', fr: 'Retour du connecteur', 'zh-CN': '连接器回调' },
  ],
];
