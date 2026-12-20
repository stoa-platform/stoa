import type { LanguageCode } from './i18n';

export type LocalizedTitle = Readonly<Record<LanguageCode, string>>;

export function routeTitleText(
  title: LocalizedTitle | undefined,
  language: string,
  i18nEnabled: boolean
): string {
  if (!title) return 'Page';
  if (!i18nEnabled) return title.en;
  const locale = language.toLowerCase();
  if (locale.startsWith('fr')) return title.fr;
  if (locale === 'zh-cn') return title['zh-CN'];
  return title.en;
}

// Explicit route patterns keep record identifiers and URL parameters out of the page title.
export const routeTitles: ReadonlyArray<readonly [string, LocalizedTitle]> = [
  ['/', { en: 'Dashboard', fr: 'Tableau de bord', 'zh-CN': '仪表盘' }],
  ['/unauthorized', { en: 'Unauthorized', fr: 'Non autorisé', 'zh-CN': '未获授权' }],
  ['/profile', { en: 'Profile', fr: 'Profil', 'zh-CN': '个人资料' }],
  ['/chat-settings', { en: 'Chat Settings', fr: 'Paramètres du chat', 'zh-CN': '聊天设置' }],
  ['/governance', { en: 'Governance', fr: 'Gouvernance', 'zh-CN': '治理' }],
  ['/onboarding', { en: 'Onboarding', fr: 'Prise en main', 'zh-CN': '快速入门' }],
  ['/workspace', { en: 'Workspace', fr: 'Espace de travail', 'zh-CN': '工作区' }],
  ['/discover', { en: 'Discover', fr: 'Découvrir', 'zh-CN': '探索' }],
  ['/marketplace', { en: 'Marketplace', fr: 'Place de marché', 'zh-CN': '应用市场' }],
  ['/services', { en: 'Services', fr: 'Services', 'zh-CN': '服务' }],
  ['/servers', { en: 'Servers', fr: 'Serveurs', 'zh-CN': '服务器' }],
  [
    '/servers/:serverId',
    { en: 'Servers Details', fr: 'Détails des serveurs', 'zh-CN': '服务器详情' },
  ],
  ['/tools', { en: 'Tools', fr: 'Outils', 'zh-CN': '工具' }],
  ['/tools/:id', { en: 'Tools Details', fr: 'Détails des outils', 'zh-CN': '工具详情' }],
  ['/subscriptions', { en: 'Subscriptions', fr: 'Abonnements', 'zh-CN': '订阅' }],
  ['/apis', { en: 'APIs', fr: 'APIs', 'zh-CN': 'API' }],
  ['/apis/:id', { en: 'API Details', fr: "Détails de l'API", 'zh-CN': 'API 详情' }],
  [
    '/apis/:id/test',
    { en: 'API Testing Sandbox', fr: "Bac à sable de test d'API", 'zh-CN': 'API 测试沙箱' },
  ],
  ['/apps', { en: 'Apps', fr: 'Applications', 'zh-CN': '应用' }],
  ['/apps/:id', { en: 'Apps Details', fr: 'Détails des applications', 'zh-CN': '应用详情' }],
  ['/contracts', { en: 'Contracts', fr: 'Contrats', 'zh-CN': '合约' }],
  ['/usage', { en: 'Usage', fr: 'Utilisation', 'zh-CN': '用量' }],
  ['/executions', { en: 'Executions', fr: 'Exécutions', 'zh-CN': '执行记录' }],
  ['/service-accounts', { en: 'Service Accounts', fr: 'Comptes de service', 'zh-CN': '服务账号' }],
  ['/notifications', { en: 'Notifications', fr: 'Notifications', 'zh-CN': '通知' }],
  ['/audit-log', { en: 'Audit Log', fr: "Journal d'audit", 'zh-CN': '审计日志' }],
  ['/favorites', { en: 'Favorites', fr: 'Favoris', 'zh-CN': '收藏夹' }],
  ['/rate-limits', { en: 'Rate Limits', fr: 'Limites de débit', 'zh-CN': '速率限制' }],
  ['/api-compare', { en: 'API Compare', fr: "Comparaison d'API", 'zh-CN': 'API 对比' }],
  ['/my-servers', { en: 'My Servers', fr: 'Mes serveurs', 'zh-CN': '我的服务器' }],
  ['/my-apis', { en: 'My APIs', fr: 'Mes APIs', 'zh-CN': '我的 API' }],
  ['/contracts/new', { en: 'Contracts / New', fr: 'Contrats / Nouveau', 'zh-CN': '新建合约' }],
  ['/contracts/:id', { en: 'Contracts Details', fr: 'Détails des contrats', 'zh-CN': '合约详情' }],
  [
    '/consumers/register',
    { en: 'Consumers / Register', fr: 'Consommateurs / Inscription', 'zh-CN': '注册使用方' },
  ],
  ['/gateways', { en: 'Gateways', fr: 'Passerelles', 'zh-CN': '网关' }],
  ['/credentials', { en: 'Credentials', fr: 'Identifiants', 'zh-CN': '凭据' }],
  ['/webhooks', { en: 'Webhooks', fr: 'Webhooks', 'zh-CN': 'Webhooks' }],
  ['/signup', { en: 'Signup', fr: 'Inscription', 'zh-CN': '注册' }],
];
