import { StrictMode, useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { CandleChart } from '../src/features/markets/components/CandleChart.tsx';
import { PositionZonePicker } from '../src/features/markets/components/PositionZonePicker.tsx';
import {
  StudyConfigModal,
  type ObjectStyleRow,
} from '../src/features/markets/components/StudyConfigModal.tsx';
import type { ObjectStyleOverride } from '../src/features/markets/chartObjectStyle.ts';
import { usePositionZone, type PositionZoneApiOverrides } from '../src/features/markets/usePositionZone.ts';
import {
  buildPositionZone,
  derivePositionZoneSeeds,
  type ZoneDirection,
} from '../src/features/markets/positionZone.ts';
import { loadStyleOverrides } from '../src/features/markets/chartObjectStyle.ts';
import { setSession } from '../src/features/auth/session.ts';
// 副作用 import：auth/api 在模块加载时 bindHttpAuth（apiFetch 才会带 Bearer / 自动续期）
import '../src/features/auth/api.ts';
import { LanguageProvider } from '../src/shared/i18n.tsx';
import type { Candle } from '../src/features/markets/types.ts';
import type { CalculateBody, CalculationResult, Plan } from '../src/features/position/types.ts';
import type { ZoneSeedStudy } from '../src/features/markets/positionZone.ts';
import type { AccountSummary } from '../src/features/paper/types.ts';
import '../src/index.css';
import '../src/styles/quant-platform.css';

/**
 * 「策略仓位」区无头验证页（需求 §15.2 P0 + §15.5 P1）：合成 K 线 + 指定方向的仓位区，
 * 挂真实 CandleChart，供 Chrome headless 截图与 --dump-dom 校验标签镜像。
 *
 * 查询参数：
 * - dir = LONG | SHORT（默认 LONG）：直接传 positionZone 模型的方向；
 * - zone = 0：不传 positionZone（隔离排查用）；
 * - style = 1：向 localStorage 注入 position-zone 颜色覆盖，经 loadStyleOverrides
 *   解析后注入 positionZone.colors（P1 样式覆盖链路验证）；
 * - panel = 1：面板联调模式——渲染真实 PositionZonePicker + usePositionZone；
 * - p1 = autorefresh | stale | save | save-disabled：P1 场景，全部走注入的假接口
 *   （不访问网络），fake 接口把请求体留在 window.__pzCapture 供断言；
 * - diag = 1：输出可视区间与 canvas 墨量诊断。
 */

const params = new URLSearchParams(location.search);
const DIR: ZoneDirection = params.get('dir') === 'SHORT' ? 'SHORT' : 'LONG';
/** ?zone=0：不传 positionZone，用于隔离排查画布问题。 */
const WITH_ZONE = params.get('zone') !== '0';
const PANEL_MODE = params.get('panel') === '1';
const AUTOGEN = params.get('autogen') === '1';
const P1 = params.get('p1'); // autorefresh | stale | save | save-disabled | save-reedit
/** P2 场景：drag（单 study 拖拽）/ overlay（双 study 叠加 + 切换）/ overlay-off（关叠加）。 */
const P2 = params.get('p2');
const MODAL_MODE = params.get('modal') != null; // style 弹窗布局取证（study/zone 并排）
const INSTRUMENT_ID = params.get('inst') ?? 'PZTEST:SPOT:PZTEST';

// 面板联调模式（真实后端）才注入会话；P1 场景一律假接口，不访问网络
const AT = params.get('at') ?? '';
const RT = params.get('rt') ?? '';
if (AT && RT) setSession(AT, RT, true);

// P1 样式场景：注入覆盖（进 localStorage → loadStyleOverrides 解析校验 → colors 注入）
if (params.get('style') === '1') {
  try {
    localStorage.setItem(
      'tradepulse.chartObjectStyle',
      JSON.stringify({
        'position-zone': {
          stopZone: { color: '#7b3ff2' },
          targetZone: { color: '#e08a00' },
          entryLine: { color: '#123b8a' },
        },
      }),
    );
  } catch {
    /* 忽略 */
  }
}

const START = Date.UTC(2026, 0, 1, 0, 0, 0);
const STEP_MS = 5 * 60 * 1000;
const BAR_COUNT = 120;

function isoAt(index: number): string {
  return new Date(START + index * STEP_MS).toISOString().replace('.000Z', 'Z');
}

/** 围绕 100 的正弦合成 K 线（确定性，方便对照两张截图）。 */
function makeCandles(count: number): Candle[] {
  const rows: Candle[] = [];
  let seed = 424242;
  const rand = () => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed / 2147483648;
  };
  let price = 100;
  for (let i = 0; i < count; i++) {
    const drift = Math.sin(i / 11) * 0.9 + (rand() - 0.5) * 0.5;
    const open = price;
    const close = Math.max(5, open + drift);
    const high = Math.max(open, close) + rand() * 0.4;
    const low = Math.min(open, close) - rand() * 0.4;
    const t = isoAt(i);
    rows.push({
      instrumentId: 'BENCH:SPOT:BENCH',
      venue: 'BENCH',
      interval: '5m',
      openTime: t,
      open: open.toFixed(4),
      high: high.toFixed(4),
      low: low.toFixed(4),
      close: close.toFixed(4),
      volume: '1200',
      source: 'BENCH',
      asOf: t,
    });
    price = close;
  }
  return rows;
}

/** 分步灌入合成 K 线（真实页面 REST 也是异步到达；先挂空图避免首帧缺数据）。 */
function useSyntheticCandles(): Candle[] {
  const [candles, setCandles] = useState<Candle[]>([]);
  useEffect(() => {
    const timer = setTimeout(() => setCandles(makeCandles(BAR_COUNT)), 60);
    return () => clearTimeout(timer);
  }, []);
  return candles;
}

// ---- P1 假接口（不访问网络）：请求体全部留在 window.__pzCapture 供 dump-dom 断言 ----

type FakeCapture = {
  calculate: CalculateBody[];
  save: Array<{ body: CalculateBody; note?: string }>;
};

const capture: FakeCapture = { calculate: [], save: [] };
(window as unknown as { __pzCapture?: FakeCapture }).__pzCapture = capture;

const FAKE_ACCOUNTS: AccountSummary[] = [
  {
    publicId: 'pz-acc-1',
    name: 'PZ 验证',
    mode: 'PAPER',
    assetClass: 'CRYPTO',
    currency: 'USDT',
    cash: '10000',
    createdAt: '2026-01-01T00:00:00Z',
  },
  {
    publicId: 'pz-acc-2',
    name: 'PZ 备用',
    mode: 'PAPER',
    assetClass: 'CRYPTO',
    currency: 'USDT',
    cash: '20000',
    createdAt: '2026-01-01T00:00:00Z',
  },
];

/** 与后端同形状的计算结果（确定性本地推导，仅供 hook 消费）。 */
function makeFakeResult(body: CalculateBody): CalculationResult {
  const entry = Number(body.entry);
  const stop = Number(body.stop ?? 0);
  const target = Number(body.target ?? 0);
  const equity = Number(body.equity);
  const leverage = body.leverage;
  const risk = Math.abs(entry - stop);
  const qty = (equity * 0.01) / risk;
  const notional = qty * entry;
  const rr = risk > 0 ? Math.abs(target - entry) / risk : null;
  return {
    input: {
      instrumentId: body.instrumentId,
      equity: body.equity,
      leverage,
      riskLevel: body.riskLevel ?? null,
      period: body.period,
      side: body.side,
      stopMode: body.stopMode,
      entry: body.entry,
      stop: body.stop ?? null,
      target: body.target ?? null,
      zoneTop: body.zoneTop ?? null,
      zoneBottom: body.zoneBottom ?? null,
      buffer: '0',
    },
    computed: {
      riskBudget: (equity * 0.01).toFixed(2),
      riskPct: '1.00',
      stopDistance: risk.toFixed(2),
      stopPct: ((risk / entry) * 100).toFixed(2),
      theoreticalQty: qty.toFixed(8),
      qty: qty.toFixed(8),
      notional: notional.toFixed(2),
      margin: (notional / leverage).toFixed(2),
      marginUsagePct: '40.00',
      exposureMultiple: '0.80',
      uCapPct: '50.00',
      xCap: '5000.00',
      rr: rr != null ? rr.toFixed(2) : null,
      fees: '0.00',
      expectedProfit: (qty * Math.abs(target - entry)).toFixed(2),
      expectedLoss: (qty * risk).toFixed(2),
      converged: true,
      convergeReason: null,
    },
    verdict: { allowed: true, checks: [], suggestions: [] },
  };
}

function fakePlan(body: CalculateBody, note?: string): Plan {
  const now = new Date().toISOString();
  return {
    publicId: `pz-plan-${capture.save.length}`,
    accountPublicId: body.accountPublicId,
    instrumentId: body.instrumentId,
    stopMode: body.stopMode,
    stopTriggerMode: null,
    status: 'DRAFT',
    input: '',
    computed: '',
    verdict: '',
    orderPublicId: null,
    note: note ?? null,
    expiresAt: null,
    approvedBy: null,
    approvedAt: null,
    executionNote: null,
    createdAt: now,
    updatedAt: now,
  };
}

/** P1 面板场景的信号源：e1/e2 两根锚点 K 线，运行中把 e1 换成 e2 即「新信号到达」。 */
const SIGNAL_ANCHORS: Record<string, string> = { e1: isoAt(60), e2: isoAt(80) };

function buildStudies(signalId: string, multi = false): Record<string, ZoneSeedStudy> {
  const s0 = {
    name: '超级趋势特殊形态策略',
    events: {
      [signalId]: {
        id: signalId,
        kind: 'openLong',
        order: 0,
        anchorTime: SIGNAL_ANCHORS[signalId] ?? isoAt(60),
        observedAt: null,
        confirmedAt: null,
        state: 'confirmed',
        marker: null,
      },
    },
    objects: {},
  };
  if (!multi) return { s0 };
  // P2 叠加场景：第二个研究实例（SMC，反向做空信号，锚点更晚 → 默认活动项）
  return {
    s0,
    s1: {
      name: 'SMC 结构 · Smart Money Concepts',
      events: {
        c1: {
          id: 'c1',
          kind: 'openShort',
          order: 0,
          anchorTime: isoAt(90),
          observedAt: null,
          confirmedAt: null,
          state: 'confirmed',
          marker: null,
        },
      },
      objects: {
        ob: {
          id: 'ob',
          type: 'orderBlock',
          direction: 'bearish',
          price: { top: 121, bottom: 116 },
          anchorTime: isoAt(70),
          status: 'active',
        },
      },
    },
  };
}

/** 面板联调模式：真实 PositionZonePicker + usePositionZone + CandleChart。 */
export function PanelHarness() {
  const candles = useSyntheticCandles();
  // bump=1 时 autogen 在生成后切换一次 interval，验证「切周期清空区域」
  const [interval, setIntervalState] = useState('5m');
  const [signalId, setSignalId] = useState('e1');
  const [saveBodyMatch, setSaveBodyMatch] = useState<boolean | null>(null);
  const [saveReeditCheck, setSaveReeditCheck] = useState<string | null>(null);
  const [flow, setFlow] = useState('init');
  const overrides = useMemo<PositionZoneApiOverrides | undefined>(() => {
    if (!P1 && !P2) return undefined;
    return {
      // save-disabled：无账户（按钮禁用并说明原因）；其余场景给假账户
      accounts: P1 === 'save-disabled' ? [] : FAKE_ACCOUNTS,
      calculatePosition: async (body) => {
        capture.calculate.push(body);
        return makeFakeResult(body);
      },
      savePlan: async (body, note) => {
        capture.save.push({ body, note });
        return fakePlan(body, note);
      },
    };
  }, []);
  const multi = P2 === 'overlay' || P2 === 'overlay-off';
  const studies = useMemo(() => buildStudies(signalId, multi), [signalId, multi]);
  const zoneSeeds = candles.length > 0
    ? derivePositionZoneSeeds({ studies, candles, interval })
    : [];
  const zone = usePositionZone({
    instrumentId: INSTRUMENT_ID,
    interval,
    enabled: candles.length > 0,
    seeds: zoneSeeds,
    overrides,
  });
  const zoneRef = useRef(zone);
  zoneRef.current = zone;

  // 场景编排（时间线见各分支注释）；全部只动 DOM / state，不访问网络
  useEffect(() => {
    const timers: number[] = [];
    const click = (selector: string) => document.querySelector<HTMLElement>(selector)?.click();
    const push = (ms: number, fn: () => void) => timers.push(window.setTimeout(fn, ms));
    const typeInto = (selector: string, value: string) => {
      const input = document.querySelector<HTMLInputElement>(selector);
      if (!input) return;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
      setter?.call(input, value);
      input.dispatchEvent(new Event('input', { bubbles: true }));
    };
    const selectInto = (selector: string, value: string) => {
      const select = document.querySelector<HTMLSelectElement>(selector);
      if (!select) return;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value')?.set;
      setter?.call(select, value);
      select.dispatchEvent(new Event('change', { bubbles: true }));
    };

    if (AUTOGEN || P1 || P2) {
      // 900ms：打开面板菜单（表单输入只在菜单打开时存在）
      push(900, () => {
        const toggle = document.querySelector<HTMLElement>(
          '[data-testid="position-zone-harness"] .picker-toggle',
        );
        if (!toggle) {
          setFlow('no-toggle');
          return;
        }
        toggle.click();
        setFlow('menu-open');
      });
    }
    if (P1 === 'autorefresh' || P1 === 'stale') {
      // 1500ms：先手动生成一次（保证「已有区域」可被覆盖/保留对照）
      push(1500, () => {
        click('[data-testid="position-zone-generate"]');
        setFlow('generated-v1');
      });
      if (P1 === 'stale') {
        // 2600ms：模拟用户手改入场价（走 React onChange → patchForm → dirty）
        push(2600, () => {
          typeInto('[data-testid="position-zone-panel-entry"]', '999');
          setFlow('entry-edited');
        });
      }
      // 4200ms：新入场信号到达（e1 → e2）
      push(4200, () => {
        setSignalId('e2');
        setFlow('signal-e2');
      });
    }
    if (P2 === 'drag') {
      // 2000ms：自动生成（假 calculate #1），之后由 CDP 脚本在图上拖动入场线
      push(2000, () => {
        click('[data-testid="position-zone-generate"]');
        setFlow('p2-drag-generated');
      });
    }
    if (P2 === 'overlay' || P2 === 'overlay-off') {
      // 2000ms：自动生成默认活动区（最新信号 = s1 做空；也可手动点）
      push(2000, () => {
        click('[data-testid="position-zone-generate"]');
        setFlow('p2-generated');
      });
      if (P2 === 'overlay') {
        // 3400ms：点击第一个来源（s0）切换活动区
        push(3400, () => {
          click('[data-testid="position-zone-source-s0"]');
          setFlow('p2-switched-s0');
        });
        // 4200ms：重新生成（切来源后需手动生成一次）
        push(4200, () => {
          click('[data-testid="position-zone-generate"]');
          setFlow('p2-s0-generated');
        });
      }
      if (P2 === 'overlay-off') {
        // 3400ms：关闭叠加开关
        push(3400, () => {
          click('[data-testid="position-zone-show-overlays"]');
          setFlow('p2-overlays-off');
        });
      }
    }
    if (P1 === 'save' || P1 === 'save-disabled' || P1 === 'save-reedit') {
      // 1500ms：生成（有假账户 → 请求体留存；无账户 → 本地画区、无请求体）
      push(1500, () => {
        click('[data-testid="position-zone-generate"]');
        setFlow('generated');
      });
      if (P1 === 'save') {
        // 3000ms：保存为计划（假 savePlan 捕获请求体）
        push(3000, () => {
          click('[data-testid="position-zone-save-plan"]');
          setFlow('save-clicked');
        });
        // 3800ms：断言 save 请求体与 calculate 请求体完全一致
        push(3800, () => {
          const calcBody = capture.calculate[capture.calculate.length - 1];
          const saveBody = capture.save[0]?.body;
          setSaveBodyMatch(
            !!calcBody && !!saveBody && JSON.stringify(calcBody) === JSON.stringify(saveBody),
          );
          setFlow('save-checked');
        });
      }
      if (P1 === 'save-reedit') {
        // 2600ms：生成后切换账户（面板修改 → 留存请求体失效，保存禁用）
        push(2600, () => {
          selectInto('#position-zone-account', 'pz-acc-2');
          setFlow('account-switched');
        });
        // 3300ms：读取禁用态取证
        push(3300, () => {
          const btn = document.querySelector<HTMLButtonElement>('[data-testid="position-zone-save-plan"]');
          setSaveReeditCheck(btn?.disabled ? 'disabled-after-edit' : 'still-enabled');
          setFlow('reedit-checked');
        });
        // 4000ms：重新生成（新请求体：pz-acc-2）
        push(4000, () => {
          click('[data-testid="position-zone-generate"]');
          setFlow('regenerated');
        });
        // 4700ms：再次保存
        push(4700, () => {
          click('[data-testid="position-zone-save-plan"]');
          setFlow('save-clicked-2');
        });
        // 5400ms：新请求体一致性断言（账户应为 pz-acc-2）
        push(5400, () => {
          const calcBody = capture.calculate[capture.calculate.length - 1];
          const saveBody = capture.save[0]?.body;
          setSaveBodyMatch(
            !!calcBody &&
              !!saveBody &&
              saveBody.accountPublicId === 'pz-acc-2' &&
              calcBody.accountPublicId === 'pz-acc-2' &&
              JSON.stringify(calcBody) === JSON.stringify(saveBody),
          );
          setFlow('reedit-checked-done');
        });
      }
    }
    return () => {
      timers.forEach((t) => window.clearTimeout(t));
    };
  }, []);

  return (
    <div data-testid="position-zone-harness" style={{ width: 1180, padding: '8px 0' }}>
      <div style={{ padding: '0 8px 4px', minHeight: 24, fontSize: 12 }}>
        <span data-testid="panel-flow">{flow}</span>
        <span style={{ marginLeft: 12 }} data-testid="panel-account">{zone.form.accountId || 'no-account'}</span>
        <span style={{ marginLeft: 12 }} data-testid="panel-interval">{interval}</span>
        <span style={{ marginLeft: 12 }} data-testid="panel-signal">{signalId}</span>
        <span style={{ marginLeft: 12 }} data-testid="p2-active-seed">
          {zone.activeSeed?.studyId ?? zone.activeSeed?.signalId ?? 'default'}
        </span>
        <span style={{ marginLeft: 12 }} data-testid="p2-seeds-count">{zone.seeds.length}</span>
        <span style={{ marginLeft: 12 }} data-testid="p2-show-overlays">{String(zone.showOverlays)}</span>
        <span style={{ marginLeft: 12 }} data-testid="p1-capture">
          {JSON.stringify({
            calculate: capture.calculate.length,
            save: capture.save.length,
            note: capture.save[0]?.note ?? '',
          })}
        </span>
        <span style={{ marginLeft: 12 }} data-testid="p1-save-body-match">
          {saveBodyMatch == null ? '' : saveBodyMatch ? 'match' : 'mismatch'}
        </span>
        <span style={{ marginLeft: 12 }} data-testid="p1-save-reedit-check">
          {saveReeditCheck ?? ''}
        </span>
        <button
          type="button"
          data-testid="panel-bump-interval"
          style={{ marginLeft: 12 }}
          onClick={() => setIntervalState((v) => (v === '5m' ? '15m' : '5m'))}
        >
          bump interval
        </button>
      </div>
      <PositionZonePicker
        form={zone.form}
        patchForm={zone.patchForm}
        accounts={zone.accounts}
        calc={zone.calc}
        calcError={zone.calcError}
        generating={zone.generating}
        overlay={zone.overlay}
        onGenerate={() => void zone.generate()}
        onClear={zone.clear}
        autoFollow={zone.autoFollow}
        onAutoFollowChange={zone.setAutoFollow}
        staleSignal={zone.staleSignal}
        onApplyStaleSignal={zone.applyStaleSignal}
        onOpenStyle={() => undefined}
        canSave={zone.canSave}
        saveDisabledReason={zone.saveDisabledReason}
        saveBusy={zone.saveBusy}
        savedPlanId={zone.savedPlanId}
        saveError={zone.saveError}
        onSavePlan={() => void zone.saveAsPlan()}
        seeds={zone.seeds}
        activeSeed={zone.activeSeed}
        onSelectSeed={zone.selectSeed}
        showOverlays={zone.showOverlays}
        onShowOverlaysChange={zone.setShowOverlays}
      />
      <CandleChart
        candles={candles}
        mainIndicators={[]}
        subIndicator="off"
        positionZone={zone.overlay ?? undefined}
        onZoneDrag={zone.onZoneDrag}
        onZoneDragEnd={zone.onZoneDragEnd}
        resetKey={`panel:${interval}`}
      />
    </div>
  );
}

export function Harness() {
  const candles = useSyntheticCandles();
  const entry = Number(candles[candles.length - 1]?.close ?? 100);
  const stop = DIR === 'LONG' ? entry * 0.98 : entry * 1.02;
  const target = DIR === 'LONG' ? entry * 1.04 : entry * 0.96;
  // 金额按 100 单位 × 入场价估算，只为验证标签格式（-x.x%（-y.yy USDT））
  const model = buildPositionZone({
    direction: DIR,
    entry,
    stop,
    target,
    expectedLoss: entry * 2,
    expectedProfit: entry * 4,
    currency: 'USDT',
  });
  // P1 样式覆盖场景：localStorage → loadStyleOverrides 校验解析 → colors 注入
  const styleColors = useMemo(() => {
    if (params.get('style') !== '1') return undefined;
    const layer = loadStyleOverrides()['position-zone'];
    return { down: layer?.stopZone?.color, up: layer?.targetZone?.color, entry: layer?.entryLine?.color };
  }, []);
  const [diag, setDiag] = useState('');
  useEffect(() => {
    if (params.get('diag') == null) return;
    const timer = setTimeout(() => {
      const debug = (window as unknown as { __chartDebug?: { range: () => unknown } }).__chartDebug;
      const canvases = Array.from(document.querySelectorAll('canvas')).map((c) => ({
        w: c.width,
        h: c.height,
        painted: (() => {
          try {
            const ctx = c.getContext('2d');
            if (!ctx) return 'no-ctx';
            const data = ctx.getImageData(0, 0, Math.min(c.width, 400), Math.min(c.height, 80)).data;
            let ink = 0;
            for (let i = 3; i < data.length; i += 4) if (data[i] > 0) ink += 1;
            return ink;
          } catch {
            return 'err';
          }
        })(),
      }));
      setDiag(JSON.stringify({ range: debug?.range?.() ?? null, canvases }));
    }, 1500);
    return () => clearTimeout(timer);
  }, []);
  if (!model) {
    return <div>invalid zone</div>;
  }
  return (
    <div data-testid="position-zone-harness" style={{ width: 1180, height: 560 }}>
      {styleColors ? (
        <div style={{ fontSize: 12 }} data-testid="p1-style-colors">
          {JSON.stringify(styleColors)}
        </div>
      ) : null}
      <CandleChart
        candles={candles}
        mainIndicators={[]}
        subIndicator="off"
        positionZone={
          WITH_ZONE ? { model, anchorSec: null, colors: styleColors } : undefined
        }
        resetKey={`harness:${DIR}`}
      />
      {diag ? (
        <pre id="harness-diag" style={{ fontSize: 10, whiteSpace: 'pre-wrap' }}>
          {diag}
        </pre>
      ) : null}
    </div>
  );
}

/** 修复 2 取证：既有对象行（无颜色列）与策略仓位行（colorOnly）并排渲染。 */
export function ModalHarness() {
  const [captured, setCaptured] = useState<Record<string, Record<string, unknown>>>({});
  const studyRows: ObjectStyleRow[] = [
    { key: 'orderBlock', label: '订单块', lineStyle: 'dashed', lineWidth: 1, labelSize: 'small' },
    { key: 'fvg', label: '缺口', lineStyle: 'dotted', lineWidth: 1, labelSize: 'small' },
  ];
  const zoneRows: ObjectStyleRow[] = [
    { key: 'stopZone', label: '止损区', color: '#b34c45', colorOnly: true, lineStyle: 'dashed', lineWidth: 1, labelSize: 'small' },
    { key: 'targetZone', label: '止盈区', color: '#2c8150', colorOnly: true, lineStyle: 'dashed', lineWidth: 1, labelSize: 'small' },
    { key: 'entryLine', label: '入场线', color: '#3d5645', colorOnly: true, lineStyle: 'dashed', lineWidth: 1, labelSize: 'small' },
  ];
  const studyChange = (key: string, patch: ObjectStyleOverride) =>
    setCaptured((prev) => ({ ...prev, study: { ...(prev.study ?? {}), [key]: patch } }));
  const zoneChange = (key: string, patch: ObjectStyleOverride) =>
    setCaptured((prev) => ({ ...prev, zone: { ...(prev.zone ?? {}), [key]: patch } }));
  return (
    <div data-testid="modal-harness" style={{ padding: 12 }}>
      <LanguageProvider>
        <StudyConfigModal
          name="超级趋势特殊形态策略"
          params={[]}
          values={{}}
          onChange={() => undefined}
          onReset={() => undefined}
          onClose={() => undefined}
          testIdPrefix="study-config"
          initialTab="style"
          objectStyleRows={studyRows}
          onObjectStyleChange={studyChange}
        />
        <StudyConfigModal
          name="策略仓位"
          params={[]}
          values={{}}
          onChange={() => undefined}
          onReset={() => undefined}
          onClose={() => undefined}
          testIdPrefix="zone-config"
          initialTab="style"
          objectStyleRows={zoneRows}
          onObjectStyleChange={zoneChange}
        />
        {/* 修复 3-2 取证：参数行 title = 显示名（key） */}
        <StudyConfigModal
          name="参数行 title 取证"
          params={[{ key: 'n', type: 'int', default: 5, min: 2, max: 50, labels: { zh: '周期数', en: 'Period' } }]}
          values={{ n: '5' }}
          onChange={() => undefined}
          onReset={() => undefined}
          onClose={() => undefined}
          testIdPrefix="param-row"
          objectStyleRows={[]}
        />
        <div data-testid="modal-capture" style={{ fontSize: 12 }}>
          {JSON.stringify(captured)}
        </div>
      </LanguageProvider>
    </div>
  );
}

createRoot(document.getElementById('position-zone-root')!).render(
  <StrictMode>
    {MODAL_MODE ? (
      <ModalHarness />
    ) : PANEL_MODE ? (
      <LanguageProvider>
        <MemoryRouter>
          <PanelHarness />
        </MemoryRouter>
      </LanguageProvider>
    ) : (
      <Harness />
    )}
  </StrictMode>,
);
