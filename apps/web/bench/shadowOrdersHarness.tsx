import { StrictMode, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { ShadowOrdersPanel, type ShadowFilter } from '../src/features/position/components/ShadowOrdersPanel.tsx';
import type { ShadowOrder, ShadowOrderList } from '../src/features/position/types.ts';
import { LANG_STORAGE_KEY, LanguageProvider } from '../src/shared/i18n.tsx';
import '../src/index.css';
import '../src/styles/quant-platform.css';

/**
 * 影子订单面板无头验证页（需求 §15.3 Q7 / D6 / D7）：纯展示组件 ShadowOrdersPanel +
 * 注入的假数据（不发任何后端请求，供 Chrome headless 截图取证）。
 *
 * 查询参数：
 * - lang = en：英文模式截图（写入 tradepulse.lang 后由 LanguageProvider 读取）。
 *
 * 覆盖行：OPEN 的 MANUAL、CLOSED/STOP 亏损、CLOSED/TARGET 盈利、REPLACED（qty 为 null）、
 * AUTO_REJECTED 带 detail（超 60 字符验证截断）、PLAN_REJECTED 带 detail；
 * 第 2 页补 POSITION_PERIOD / LIVE_NOT_SUPPORTED 等行以展示分页。
 */

const params = new URLSearchParams(location.search);
const LANG_PARAM = params.get('lang');
const IS_EN = LANG_PARAM === 'en';
if (LANG_PARAM === 'en' || LANG_PARAM === 'zh') {
  try {
    localStorage.setItem(LANG_STORAGE_KEY, LANG_PARAM);
  } catch {
    /* 隐私模式等写入失败：忽略 */
  }
}

const PAGE_SIZE = 6;
const TOTAL = 12;

function order(index: number, overrides: Partial<ShadowOrder>): ShadowOrder {
  const minute = String(index).padStart(2, '0');
  const openedAt = `2026-12-0${(index % 9) + 1}T10:${minute}:00Z`;
  return {
    publicId: `shadow-${String(index).padStart(2, '0')}`,
    signalId: 100 + index,
    planId: index % 3 === 0 ? 300 + index : null,
    instrumentId: 'BINANCE:SPOT:BTCUSDT',
    barInterval: '1h',
    period: 'INTRADAY',
    side: 'LONG',
    entryPrice: '112.65',
    stopPrice: '110.1',
    targetPrice: '117.75',
    quantity: '0.85',
    notional: '95.75',
    reason: 'MANUAL',
    reasonDetail: null,
    status: 'OPEN',
    openedAt,
    closePrice: null,
    closedAt: null,
    closeReason: null,
    pnl: null,
    returnPct: null,
    ...overrides,
  };
}

/** 12 行假数据：第 1 页覆盖 6 种核心形态，第 2 页补齐原因覆盖并演示分页。 */
const FAKE_ORDERS: ShadowOrder[] = [
  order(1, {
    instrumentId: 'BINANCE:SPOT:BTCUSDT',
    side: 'LONG',
    status: 'OPEN',
    reason: 'MANUAL',
  }),
  order(2, {
    publicId: 'shadow-02',
    instrumentId: 'BINANCE:SPOT:ETHUSDT',
    side: 'SHORT',
    entryPrice: '3820.5',
    stopPrice: '3960',
    targetPrice: '3600',
    quantity: '1.2',
    notional: '4584.6',
    status: 'CLOSED',
    reason: 'MANUAL',
    closePrice: '3965',
    closedAt: '2026-12-03T14:30:00Z',
    closeReason: 'STOP',
    pnl: '-42.1',
    returnPct: '-3.8',
  }),
  order(3, {
    instrumentId: 'BINANCE:SPOT:BTCUSDT',
    status: 'CLOSED',
    closePrice: '118.4',
    closedAt: '2026-12-04T08:12:00Z',
    closeReason: 'TARGET',
    pnl: '156.3',
    returnPct: '6.4',
  }),
  order(4, {
    publicId: 'shadow-04',
    instrumentId: 'BINANCE:SPOT:SOLUSDT',
    side: 'LONG',
    entryPrice: '208.4',
    stopPrice: '196.2',
    targetPrice: '236.8',
    quantity: null, // 按名义金额记录：无数量
    notional: '512.4',
    status: 'REPLACED',
    reason: 'MANUAL',
    closeReason: 'PLAN_EXECUTED',
    closePrice: null,
    closedAt: '2026-12-04T11:05:00Z',
    pnl: null,
    returnPct: null,
  }),
  order(5, {
    publicId: 'shadow-05',
    instrumentId: 'BINANCE:PERP:BTCUSDT',
    side: 'SHORT',
    entryPrice: '109820',
    stopPrice: '112400',
    targetPrice: '104600',
    quantity: '0.008',
    notional: '878.56',
    status: 'OPEN',
    reason: 'AUTO_REJECTED',
    reasonDetail: IS_EN
      ? 'Precheck failed: CASH_SUFFICIENT — paper account cash is below the order notional, and the notional exceeds the auto-execution cap (MAX_NOTIONAL)'
      : '预检未通过：现金充足（CASH_SUFFICIENT）模拟账户可用现金低于下单所需名义金额，且单笔名义超出自动执行限额（MAX_NOTIONAL）',
  }),
  order(6, {
    publicId: 'shadow-06',
    instrumentId: 'BINANCE:SPOT:ETHUSDT',
    side: 'LONG',
    entryPrice: '3765',
    stopPrice: '3618.5',
    targetPrice: '4021.5',
    quantity: '0.31',
    notional: '1167.15',
    status: 'OPEN',
    reason: 'PLAN_REJECTED',
    reasonDetail: IS_EN
      ? 'Plan calculation rejected: R:R below the minimum (RR_MIN 1.5) and stop distance outside the period-tier band'
      : '计划计算未通过：盈亏比低于下限（RR_MIN 1.5），且止损距离超出周期档允许区间',
  }),
  // ---- 第 2 页 ----
  order(7, {
    publicId: 'shadow-07',
    instrumentId: 'BINANCE:SPOT:BNBUSDT',
    status: 'CLOSED',
    closePrice: '918.3',
    closedAt: '2026-11-30T19:44:00Z',
    closeReason: 'MAX_HOLDING',
    pnl: '8.4',
    returnPct: '1.1',
  }),
  order(8, {
    publicId: 'shadow-08',
    instrumentId: 'BINANCE:SPOT:BTCUSDT',
    period: 'POSITION',
    barInterval: '1d',
    status: 'OPEN',
    reason: 'POSITION_PERIOD',
  }),
  order(9, {
    publicId: 'shadow-09',
    instrumentId: 'BINANCE:PERP:ETHUSDT',
    side: 'SHORT',
    entryPrice: '3902.1',
    stopPrice: '4055.6',
    targetPrice: '3674.3',
    quantity: '0.9',
    notional: '3511.89',
    status: 'OPEN',
    reason: 'LIVE_NOT_SUPPORTED',
  }),
  order(10, {
    publicId: 'shadow-10',
    instrumentId: 'BINANCE:SPOT:SOLUSDT',
    status: 'CLOSED',
    closePrice: '196.4',
    closedAt: '2026-11-29T03:20:00Z',
    closeReason: 'STOP',
    pnl: '-19.9',
    returnPct: '-2.2',
  }),
  order(11, {
    publicId: 'shadow-11',
    instrumentId: 'BINANCE:PERP:BTCUSDT',
    side: 'SHORT',
    entryPrice: '108400',
    stopPrice: '111250',
    targetPrice: '102900',
    quantity: '0.006',
    notional: '650.4',
    status: 'CLOSED',
    closePrice: '104780',
    closedAt: '2026-11-28T22:01:00Z',
    closeReason: 'TARGET',
    pnl: '64.2',
    returnPct: '3.4',
  }),
  order(12, {
    publicId: 'shadow-12',
    instrumentId: 'BINANCE:SPOT:BNBUSDT',
    status: 'REPLACED',
    quantity: '0.4',
    notional: null,
    closeReason: 'PLAN_EXECUTED',
    closedAt: '2026-11-27T09:15:00Z',
  }),
];

/** 全量口径汇总（与 12 行数据自洽：open 4 / closed 5，胜 3 负 2，REPLACED 不计胜负）。 */
const FAKE_SUMMARY = {
  open: 4,
  closed: 5,
  wins: 3,
  losses: 2,
  winRate: '0.6',
  totalPnl: '166.90',
  avgReturnPct: '0.98',
};

export function ShadowOrdersHarness() {
  const [filter, setFilter] = useState<ShadowFilter>('ALL');
  // ?page=1：直接落到第 2 页，取证分页内容（POSITION_PERIOD / LIVE_NOT_SUPPORTED 等行）
  const [page, setPage] = useState(() => {
    const parsed = Number(params.get('page') ?? '0');
    return Number.isInteger(parsed) && parsed > 0 ? parsed : 0;
  });
  const data = useMemo<ShadowOrderList>(() => {
    const start = page * PAGE_SIZE;
    return {
      items: FAKE_ORDERS.slice(start, start + PAGE_SIZE),
      page,
      size: PAGE_SIZE,
      total: TOTAL,
      summary: FAKE_SUMMARY,
    };
  }, [page]);
  return (
    <div style={{ width: 1240, padding: '12px 16px' }}>
      <div style={{ fontSize: 12, marginBottom: 8 }} data-testid="shadow-harness-state">
        {`lang-param=${LANG_PARAM ?? 'zh'} filter=${filter} page=${page}`}
      </div>
      <ShadowOrdersPanel
        data={data}
        loading={false}
        error={null}
        filter={filter}
        page={page}
        onFilterChange={(next) => {
          setFilter(next);
          setPage(0);
        }}
        onPageChange={setPage}
        onRefresh={() => undefined}
      />
    </div>
  );
}

createRoot(document.getElementById('shadow-orders-root')!).render(
  <StrictMode>
    <LanguageProvider>
      <ShadowOrdersHarness />
    </LanguageProvider>
  </StrictMode>,
);
