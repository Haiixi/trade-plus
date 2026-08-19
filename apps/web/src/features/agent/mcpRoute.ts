/** Keyword → MCP tool name (mirrors backend AgentChatService.routeTool). */
export function routeMcpTool(text: string): string | null {
  const raw = text.trim();
  if (!raw) return null;
  const lower = raw.toLowerCase();
  if (containsAny(raw, lower, ['策略组合', '融合组合', 'book'])) return 'list_strategy_books';
  if (containsAny(raw, lower, ['订阅', 'subscription'])) return 'list_subscriptions';
  if (containsAny(raw, lower, ['信号', 'signal'])) return null;
  if (containsAny(raw, lower, ['策略', 'strateg'])) return 'list_strategies';
  if (containsAny(raw, lower, ['回测', 'backtest'])) return 'list_backtests';
  if (containsAny(raw, lower, ['连接', 'exchange', '密钥'])) return 'list_connections';
  if (containsAny(raw, lower, ['订单', 'order'])) return 'list_orders';
  if (containsAny(raw, lower, ['账户', 'account'])) return 'list_paper_accounts';
  if (containsAny(raw, lower, ['自选', 'watchlist'])) return 'list_watchlist_groups';
  if (containsAny(raw, lower, ['分类', 'categor'])) return 'list_categories';
  if (containsAny(raw, lower, ['行情', '标的', 'instrument'])) return 'list_instruments';
  return null;
}

export const MCP_HELP =
  '可用列表指令：策略 / 策略组合 / 订阅 / 回测 / 连接 / 账户 / 订单 / 自选 / 行情。订单需 accountPublicId=…。写操作请用 MCP tools/call 或配置 LLM。禁 LIVE 与密钥。';

export function formatMcpToolResult(tool: string, data: unknown): string {
  const items = extractItems(data);
  if (tool === 'list_orders' && items === null && isRecord(data) && typeof data.message === 'string') {
    return data.message;
  }
  if (!items) {
    return typeof data === 'string' ? data : JSON.stringify(data, null, 2);
  }
  if (items.length === 0) {
    return emptyLabel(tool);
  }
  const lines = [`共 ${items.length} 条：`];
  for (const item of items.slice(0, 20)) {
    lines.push(`- ${summarizeItem(tool, item)}`);
  }
  return lines.join('\n');
}

function emptyLabel(tool: string): string {
  switch (tool) {
    case 'list_strategies':
      return '暂无策略。';
    case 'list_strategy_books':
      return '暂无策略组合。';
    case 'list_subscriptions':
      return '暂无订阅。';
    case 'list_backtests':
      return '暂无回测。';
    case 'list_connections':
      return '暂无交易所连接。';
    case 'list_paper_accounts':
      return '暂无模拟账户。';
    case 'list_orders':
      return '暂无订单。';
    case 'list_watchlist_groups':
      return '暂无自选分组。';
    case 'list_instruments':
      return '暂无标的。';
    case 'list_categories':
      return '暂无分类。';
    default:
      return '无数据。';
  }
}

function summarizeItem(tool: string, item: Record<string, unknown>): string {
  const name = str(item.name) || str(item.publicId) || str(item.instrumentId) || '?';
  switch (tool) {
    case 'list_strategies':
      return `${name} [${str(item.assetClass)}] ${str(item.status)}`;
    case 'list_strategy_books':
      return `${name} [${str(item.assetClass)}] ${str(item.fusionPolicy)}`;
    case 'list_subscriptions':
      return `${str(item.publicId)} ${str(item.instrumentId)} ${str(item.interval)} [${str(item.status)}]`;
    case 'list_backtests':
      return `${str(item.publicId)} ${str(item.status)} ${str(item.instrumentId)}`;
    case 'list_connections':
      return `${str(item.label) || str(item.venue)} ${str(item.network)} ${str(item.status)}`;
    case 'list_paper_accounts':
      return `${str(item.name) || str(item.publicId)} [${str(item.assetClass)}] cash=${str(item.cash)}`;
    case 'list_orders':
      return `${str(item.side)} ${str(item.instrumentId)} qty=${str(item.quantity)} ${str(item.status)}`;
    case 'list_watchlist_groups':
      return `${name} id=${str(item.groupId) || str(item.publicId) || str(item.id)}`;
    case 'list_instruments':
      return `${str(item.instrumentId) || name} [${str(item.assetClass)}]`;
    case 'list_categories':
      return `${name} [${str(item.assetClass)}]`;
    default:
      return name;
  }
}

function extractItems(data: unknown): Record<string, unknown>[] | null {
  if (!isRecord(data)) return null;
  if (Array.isArray(data.items)) {
    return data.items.filter(isRecord);
  }
  return null;
}

function containsAny(text: string, lower: string, needles: string[]): boolean {
  return needles.some((n) => text.includes(n) || lower.includes(n.toLowerCase()));
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function str(v: unknown): string {
  if (v == null) return '';
  return String(v);
}

/** Parse accountPublicId=xxx from free text for list_orders. */
export function parseAccountPublicId(text: string): string | undefined {
  const m = text.match(/accountPublicId\s*[=:]\s*([0-9a-fA-F-]{36})/);
  return m?.[1];
}

export function parseAssetClass(text: string): string | undefined {
  const upper = text.toUpperCase();
  if (upper.includes('CRYPTO')) return 'CRYPTO';
  if (upper.includes('CN_STOCK') || text.includes('A股') || text.includes('A 股')) return 'CN_STOCK';
  return undefined;
}
