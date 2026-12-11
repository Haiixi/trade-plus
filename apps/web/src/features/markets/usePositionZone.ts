import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError } from '../../shared/http';
import { apiErrorText } from '../../shared/http/errors';
import { useI18n, readStoredLang } from '../../shared/i18n';
import { fetchAccounts } from '../paper/api';
import type { AccountSummary } from '../paper/types';
import { calculatePosition, savePlan } from '../position/api';
import type { CalculateBody, CalculationResult, CheckView, Plan } from '../position/types';
import {
  anchorToSec,
  buildPositionZone,
  formatQtyDisplay,
  isManualSeed,
  localRr,
  normalizeEquityField,
  periodForInterval,
  roundField,
  recordsBaseline,
  resolveAutoRefresh,
  resolveDirtyAfterReset,
  resolveResetTarget,
  seedDiffersFromForm,
  type PositionZoneOverlay,
  type PositionZoneSeed,
  type ZoneDirection,
  type ZoneDragField,
  type ZoneGenerateTrigger,
  type ZoneGeneratedBaseline,
  type ZonePeriod,
} from './positionZone.ts';

/**
 * 「策略仓位」面板的状态与生成流程（需求 §15.2 P0 + §15.5 P1）：
 * - 表单默认值来自 derivePositionZoneSeed（最近入场信号 / 订单块或 ATR 止损 / 最小 R:R 止盈）；
 * - 「按当前策略生成」调用 /position-plans/calculate 后把模型交给 CandleChart 画区，
 *   无账户时走本地 R:R 也能画区（手数与占用为空）；
 * - P1 自动刷新：新入场信号到达时按 resolveAutoRefresh 决策自动重生成或标记 stale；
 * - P1 保存为计划：用与 calculate 完全相同的请求体调 savePlan（DRAFT）。
 * `overrides` 仅供无头验证注入假接口（不访问网络），生产不传。
 */

const ACCOUNT_STORAGE_KEY = 'tradepulse.positionZone.accountId';
const AUTO_FOLLOW_STORAGE_KEY = 'tradepulse.positionZone.autoFollow';
const SHOW_OVERLAYS_STORAGE_KEY = 'tradepulse.positionZone.showOverlays';
/** ghost 叠加层数量上限。 */
const MAX_GHOST_OVERLAYS = 8;
/** 计划备注前缀（落库 note，产品文案为中文）。 */
const PLAN_NOTE_PREFIX = '策略仓位区：';

export type PositionZoneForm = {
  direction: ZoneDirection;
  entry: string;
  stop: string;
  target: string;
  tier: ZonePeriod;
  leverage: string;
  equity: string;
  accountId: string;
};

/** 「按当前策略生成」后的结果视图（qty/margin/rr 逐字透出接口原始串）。 */
export type ZoneCalcView = {
  qty: string | null;
  /** 手数显示串：≤6 位有效数字去尾零；原值仍在 qty（E2E 经 title 属性对照）。 */
  qtyDisplay: string | null;
  notional: string | null;
  margin: string | null;
  rr: string | null;
  allowed: boolean | null;
  failedChecks: CheckView[];
};

/** 「有新信号」提示条的数据（更新按钮点击后才应用）。 */
export type ZoneStaleSignal = {
  id: string;
  anchorTime: string | null;
  direction: ZoneDirection;
};

/** 详情子视图（需求 §16.3）的懒加载状态：活动点位复用上次结果，非活动点位现算。 */
export type ZoneSeedDetailState = {
  seed: PositionZoneSeed;
  status: 'loading' | 'error' | 'no-account' | 'done';
  result: CalculationResult | null;
  error: string | null;
};

/** 无头验证用的假接口注入（生产恒为 undefined）。 */
export type PositionZoneApiOverrides = {
  calculatePosition?: (body: CalculateBody) => Promise<import('../position/types').CalculationResult>;
  savePlan?: (body: CalculateBody, note?: string) => Promise<Plan>;
  /** 提供时跳过 fetchAccounts（不访问网络）。 */
  accounts?: AccountSummary[];
};

function toNum(v: string | null | undefined): number | null {
  if (v == null || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function readRememberedAccount(): string {
  try {
    return localStorage.getItem(ACCOUNT_STORAGE_KEY) ?? '';
  } catch {
    return '';
  }
}

function rememberAccount(publicId: string): void {
  try {
    localStorage.setItem(ACCOUNT_STORAGE_KEY, publicId);
  } catch {
    /* 隐私模式等写入失败：忽略 */
  }
}

function readShowOverlays(): boolean {
  try {
    return localStorage.getItem(SHOW_OVERLAYS_STORAGE_KEY) !== '0';
  } catch {
    return true;
  }
}

function rememberShowOverlays(on: boolean): void {
  try {
    localStorage.setItem(SHOW_OVERLAYS_STORAGE_KEY, on ? '1' : '0');
  } catch {
    /* 忽略写入失败 */
  }
}

function readAutoFollow(): boolean {
  try {
    return localStorage.getItem(AUTO_FOLLOW_STORAGE_KEY) !== '0';
  } catch {
    return true;
  }
}

function rememberAutoFollow(on: boolean): void {
  try {
    localStorage.setItem(AUTO_FOLLOW_STORAGE_KEY, on ? '1' : '0');
  } catch {
    /* 忽略写入失败 */
  }
}

/**
 * 上下文内已「入账」的信号哨兵：初始化 / 周期标的切换后先置 INIT，首个 seed 到达时
 * 把当时已存在的信号记为已入账（不算「到达」，不自动生成）；此后 seed.signalId 变化
 * 才是「新信号到达」，交由 resolveAutoRefresh 决策。
 */
const APPLIED_SIGNAL_INIT = 'init';

export function usePositionZone(args: {
  instrumentId: string;
  interval: string;
  /** K 线模式才启用（分时视图无 candles 上下文）。 */
  enabled: boolean;
  /** P2 多策略：全部信号来源 seed（升序，最后一个 = 最新信号）；缺省回退单 seed。 */
  seeds?: ReadonlyArray<PositionZoneSeed>;
  /** 兼容旧调用：单 seed（seeds 缺省时作为唯一来源）。 */
  seed?: PositionZoneSeed | null;
  /** 无头验证注入；生产不传。 */
  overrides?: PositionZoneApiOverrides;
}): {
  form: PositionZoneForm;
  patchForm: (patch: Partial<PositionZoneForm>) => void;
  accounts: AccountSummary[];
  calc: ZoneCalcView | null;
  calcError: string | null;
  generating: boolean;
  overlay: PositionZoneOverlay | null;
  generate: () => Promise<void>;
  clear: () => void;
  autoFollow: boolean;
  setAutoFollow: (next: boolean) => void;
  staleSignal: ZoneStaleSignal | null;
  applyStaleSignal: () => void;
  canSave: boolean;
  saveDisabledReason: string | null;
  /** 生成后表单被手改过：结论横幅与一键调整据此标记「数字是修改前的」（§16.5 F2）。 */
  paramsChangedAfterGenerate: boolean;
  saveBusy: boolean;
  savedPlanId: string | null;
  saveError: string | null;
  saveAsPlan: () => Promise<void>;
  /** P2 活动信号来源 seed（默认 = 最新信号；面板点击切换后 = 该 seed）。 */
  activeSeed: PositionZoneSeed | null;
  /** P2 全部信号来源（面板列表）。 */
  seeds: ReadonlyArray<PositionZoneSeed>;
  /** P2 叠加开关与切换。 */
  showOverlays: boolean;
  setShowOverlays: (next: boolean) => void;
  selectSeed: (seed: PositionZoneSeed) => void;
  /** P2 拖拽联动（CandleChart 回调）。 */
  onZoneDrag: (field: ZoneDragField, price: number) => void;
  onZoneDragEnd: (field: ZoneDragField, price: number) => void;
  /** §16.2 生成时基线（重置目标解析用；页面还需自行 resolveResetTarget 出按钮禁用态）。 */
  generatedBaseline: ZoneGeneratedBaseline | null;
  /** §16.2 重置到最近一次生成的点位（二次确认在内部做）。 */
  resetToGenerated: () => Promise<void>;
  /** §16.5 调整建议一键应用：写回表单并立即按新值生成。 */
  applyAdjustment: (patch: Partial<Pick<PositionZoneForm, 'leverage' | 'stop' | 'target'>>) => void;
  /** §16.3/16.5 最近一次计算的完整结果（活动点位的详情与结果解释直接复用）。 */
  calcResult: CalculationResult | null;
  /** §16.3 详情子视图数据（非活动点位懒加载）。 */
  seedDetail: ZoneSeedDetailState | null;
  loadSeedDetail: (seed: PositionZoneSeed) => Promise<void>;
  closeSeedDetail: () => void;
} {
  const { instrumentId, interval, enabled } = args;
  const { t } = useI18n();

  const [form, setForm] = useState<PositionZoneForm>({
    direction: 'LONG',
    entry: '',
    stop: '',
    target: '',
    tier: periodForInterval(interval),
    leverage: '2',
    equity: '',
    accountId: '',
  });
  const [accounts, setAccounts] = useState<AccountSummary[]>([]);
  const [calc, setCalc] = useState<ZoneCalcView | null>(null);
  /** 最近一次计算的完整结果：结果解释与活动点位详情复用（ZoneCalcView 只留了展示字段）。 */
  const [calcResult, setCalcResult] = useState<CalculationResult | null>(null);
  const [calcError, setCalcError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [overlay, setOverlay] = useState<PositionZoneOverlay | null>(null);
  const [autoFollow, setAutoFollowState] = useState<boolean>(readAutoFollow);
  const [staleSignal, setStaleSignal] = useState<ZoneStaleSignal | null>(null);
  const [lastPlanDraft, setLastPlanDraft] = useState<{ body: CalculateBody; note: string } | null>(null);
  /** 生成之后表单被手改过：留存请求体与面板不一致，禁用「保存为计划」直到重新生成。 */
  const [paramsChangedAfterGenerate, setParamsChangedAfterGenerate] = useState(false);
  const [saveBusy, setSaveBusy] = useState(false);
  const [savedPlanId, setSavedPlanId] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  /** §16.2 生成时基线：只在明确生成（按钮 / 自动跟随 / 更新 / 切来源）时记录。 */
  const [generatedBaseline, setGeneratedBaseline] = useState<ZoneGeneratedBaseline | null>(null);
  /** §16.3 详情子视图的懒加载状态（非活动点位现算；活动点位复用 calcResult）。 */
  const [seedDetail, setSeedDetail] = useState<ZoneSeedDetailState | null>(null);

  // ---- P2 信号来源：seeds（升序）→ 活动 seed = 最新信号；其余做 ghost 叠加 ----
  const allSeeds: ReadonlyArray<PositionZoneSeed> = useMemo(
    () => (args.seeds != null ? args.seeds : args.seed != null ? [args.seed] : []),
    [args.seeds, args.seed],
  );
  /** 用户点击面板来源后选中的 seed（signalId 或 studyId）；null = 跟随最新信号。 */
  const [selectedSeedKey, setSelectedSeedKey] = useState<string | null>(null);
  const latestSeed = useMemo<PositionZoneSeed | null>(() => {
    if (allSeeds.length === 0) return null;
    return allSeeds.reduce((latest, seed) =>
      (seed.anchorTime ?? '') >= (latest.anchorTime ?? '') ? seed : latest,
    );
  }, [allSeeds]);
  const activeSeed = useMemo<PositionZoneSeed | null>(() => {
    if (!selectedSeedKey) return latestSeed;
    return allSeeds.find((s) => (s.signalId ?? s.studyId ?? '') === selectedSeedKey) ?? latestSeed;
  }, [allSeeds, selectedSeedKey, latestSeed]);

  // ---- 每次渲染刷新的“最新值”镜像（供低频 effect / 异步流程读取） ----
  // 决策的「新信号」始终对齐最新 seed（不随面板切换而漂移）。
  const seedRef = useRef<PositionZoneSeed | null>(latestSeed);
  seedRef.current = latestSeed;
  const accountsRef = useRef<AccountSummary[]>(accounts);
  accountsRef.current = accounts;
  const formRef = useRef(form);
  formRef.current = form;
  const activeSeedRef = useRef<PositionZoneSeed | null>(activeSeed);
  activeSeedRef.current = activeSeed;
  const calcResultRef = useRef<CalculationResult | null>(calcResult);
  calcResultRef.current = calcResult;
  /** 用户改过方向/价格/账户等之后不再自动跟随（新信号只出提示条）。 */
  const dirtyRef = useRef(false);
  /** 「有新信号」提示条的 ref 镜像（低频回调里读最新值，不读闭包旧值）。 */
  const staleSignalRef = useRef<ZoneStaleSignal | null>(staleSignal);
  staleSignalRef.current = staleSignal;
  /** 最近一次入账的信号 id（INIT 哨兵语义见上方注释）。 */
  const appliedSignalRef = useRef<string | null>(APPLIED_SIGNAL_INIT);
  /** 用户改过权益后不再跟随所选账户的 cash（换账户时重置）。 */
  const equityTouchedRef = useRef(false);
  /** 当前已生成的活动 overlay（拖拽以它为基准模型）。 */
  const overlayRef = useRef<PositionZoneOverlay | null>(null);
  overlayRef.current = overlay;
  /** P2 叠加显示开关（localStorage 持久化，默认开）。 */
  const [showOverlays, setShowOverlaysState] = useState<boolean>(() => readShowOverlays());

  const setAutoFollow = useCallback((next: boolean) => {
    rememberAutoFollow(next);
    setAutoFollowState(next);
  }, []);

  // ---- 账户列表：进入 K 线模式拉一次；默认选记忆的账户，权益跟随其 cash ----
  // overrides.accounts 注入时跳过网络（无头验证）。
  useEffect(() => {
    if (!enabled) return;
    const injected = args.overrides?.accounts;
    if (injected) {
      setAccounts(injected);
      const remembered = readRememberedAccount();
      const picked = injected.find((a) => a.publicId === remembered) ?? injected[0] ?? null;
      if (picked) {
        equityTouchedRef.current = false;
        setForm((prev) => ({ ...prev, accountId: picked.publicId, equity: picked.cash }));
      }
      return;
    }
    let cancelled = false;
    fetchAccounts()
      .then((list) => {
        if (cancelled) return;
        setAccounts(list);
        const remembered = readRememberedAccount();
        const picked = list.find((a) => a.publicId === remembered) ?? list[0] ?? null;
        if (picked) {
          equityTouchedRef.current = false;
          setForm((prev) => ({ ...prev, accountId: picked.publicId, equity: picked.cash }));
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [enabled, args.overrides?.accounts]);

  // ---- 表单补丁：换账户时记住选择并把权益重置为该账户 cash ----
  const patchForm = useCallback((patch: Partial<PositionZoneForm>) => {
    // 面板上的手工修改（方向/价格/账户/权益/杠杆/周期档）都会停用自动跟随，
    // 并使已留存的保存请求体失效（与面板不一致，需重新生成才能保存）
    dirtyRef.current = true;
    setParamsChangedAfterGenerate(true);
    if (patch.equity !== undefined) equityTouchedRef.current = true;
    if (patch.accountId !== undefined) {
      rememberAccount(patch.accountId);
      const picked = accountsRef.current.find((a) => a.publicId === patch.accountId) ?? null;
      if (picked) {
        equityTouchedRef.current = false;
        setForm((prev) => ({ ...prev, ...patch, equity: picked.cash }));
        return;
      }
    }
    setForm((prev) => ({ ...prev, ...patch }));
  }, []);

  // ---- 周期 / 标的切换（resetKey 同源）：清空已画区域与结果、重置自动跟随上下文 ----
  // 必须先于 seedKey effect 声明（同一次提交内先重置哨兵，再让 seedKey effect 重新播种）。
  useEffect(() => {
    setOverlay(null);
    setCalc(null);
    setCalcResult(null);
    setCalcError(null);
    setStaleSignal(null);
    setLastPlanDraft(null);
    setSavedPlanId(null);
    setSaveError(null);
    setGeneratedBaseline(null);
    setSeedDetail(null);
    dirtyRef.current = false;
    appliedSignalRef.current = APPLIED_SIGNAL_INIT;
    setSelectedSeedKey(null);
  }, [instrumentId, interval]);

  // ---- 推导默认值：上下文/锚点变化时播种；信号的应用与覆盖由下面的决策 effect 负责 ----
  const seedKey = `${instrumentId}:${interval}:${latestSeed?.anchorTime ?? ''}:${latestSeed != null ? '1' : '0'}:${enabled ? '1' : '0'}`;
  const seededRef = useRef('');
  const applySeedFields = useCallback((seed: PositionZoneSeed) => {
    setForm((prev) => ({
      ...prev,
      direction: seed.direction,
      entry: roundField(seed.entry),
      stop: roundField(seed.stop),
      target: roundField(seed.target),
    }));
  }, []);
  useEffect(() => {
    if (seededRef.current === seedKey) return;
    seededRef.current = seedKey;
    const seed = seedRef.current;
    if (!seed) return;
    // 只有「上下文初始化哨兵」才直接播种并把既有信号记为已入账（不算到达）；
    // 其余 seedKey 变化（新信号锚点）不在这里覆盖表单——交给决策 effect。
    if (appliedSignalRef.current !== APPLIED_SIGNAL_INIT) return;
    applySeedFields(seed);
    appliedSignalRef.current = seed.signalId;
  }, [seedKey, applySeedFields]);

  // ---- 周期档默认值：图表周期变化时按新周期重推（用户同周期内的修改保留） ----
  useEffect(() => {
    setForm((prev) => ({ ...prev, tier: periodForInterval(interval) }));
  }, [interval]);

  const clear = useCallback(() => {
    setOverlay(null);
    setCalc(null);
    setCalcResult(null);
    setCalcError(null);
    setLastPlanDraft(null);
    setSavedPlanId(null);
  }, []);

  // ---- 生成：按钮流（读表单）与自动流（读 seed）共用同一套请求体构建 ----
  // recordBaseline（§16.2）：仅在「明确生成」时置 true——按钮 / 自动跟随 / 更新 / 切来源；
  // 拖拽松手与重置的重生成不记录，避免覆盖「生成时点位」。
  const runGenerate = useCallback(
    async (
      input: {
        direction: ZoneDirection;
        entry: number;
        stop: number;
        target: number;
        tier: ZonePeriod;
        leverage: number;
        equity: string;
        accountId: string;
      },
      trigger: ZoneGenerateTrigger = 'button',
    ) => {
      const { direction, entry, stop, target } = input;
      const valid = [entry, stop, target].every((v) => Number.isFinite(v) && v > 0);
      // 先做本地顺序校验（LONG: stop < entry < target，SHORT 相反），非法直接提示且不画
      const preModel = valid
        ? buildPositionZone({
            direction,
            entry,
            stop,
            target,
            prefixes: { stop: t('zone_stop_prefix'), target: t('zone_target_prefix'), rr: t('zone_rr') },
          })
        : null;
      if (!preModel) {
        setCalcError(t('zone_invalid_prices'));
        setCalc(null);
        setCalcResult(null);
        setOverlay(null);
        setLastPlanDraft(null);
        return;
      }
      const account = accountsRef.current.find((a) => a.publicId === input.accountId) ?? null;
      const anchorSec = anchorToSec(seedRef.current?.anchorTime);
      const note = `${PLAN_NOTE_PREFIX}${seedRef.current?.signalName ?? t('zone_note_manual')}`;
      setGenerating(true);
      setSaveError(null);
      setSavedPlanId(null);
      // 生成成功后的统一收尾：留存完整结果（详情/结果解释复用）+ 按触发类型记录「生成时基线」
      const recordSuccess = (res: CalculationResult | null) => {
        setCalcResult(res);
        if (recordsBaseline(trigger)) {
          setGeneratedBaseline({
            direction,
            entry: roundField(entry),
            stop: roundField(stop),
            target: roundField(target),
            leverage: roundField(input.leverage),
            dirty: dirtyRef.current,
          });
        }
      };
      try {
        if (account) {
          const activeSeed = activeSeedRef.current;
          const activeStop = activeSeed?.derivation.stop;
          // 只有当前表单就是策略 seed 原始点位时才走 ZONE，由后端 ZoneStopResolver 统一加 buffer。
          // 用户拖动/手改，或 seed 已更新但表单还是旧点位时，一律走 PRICE，避免后端悄悄改掉止损。
          const zoneStop =
            !dirtyRef.current &&
            activeStop?.kind === 'orderBlock' &&
            activeSeed != null &&
            !seedDiffersFromForm(activeSeed, {
              entry: String(entry),
              stop: String(stop),
              target: String(target),
            })
              ? activeStop
              : null;
          const body: CalculateBody = {
            accountPublicId: account.publicId,
            instrumentId,
            equity: normalizeEquityField(input.equity) || account.cash,
            leverage: input.leverage > 0 ? input.leverage : 2,
            side: direction,
            // 区域止损必须走 ZONE，由后端 ZoneStopResolver 统一加 buffer；
            // 手动/拖动后没有区域来源时才走 PRICE。
            stopMode: zoneStop ? 'ZONE' : 'PRICE',
            entry: String(entry),
            stop: String(stop),
            ...(zoneStop
              ? {
                  zoneTop: String(zoneStop.top),
                  zoneBottom: String(zoneStop.bottom),
                  ...(zoneStop.atr != null ? { atr: String(zoneStop.atr) } : {}),
                }
              : {}),
            target: String(target),
            period: input.tier,
          };
          const res = await (args.overrides?.calculatePosition ?? calculatePosition)(body);
          // 数值必须与接口同参数结果一致：qty / margin / rr 逐字透出，金额与币种进标签。
          // 区域止损以后端返回的 input.stop 为准（包含 tickSize/ATR/高度 buffer）。
          const resolvedStop = toNum(res.input.stop) ?? stop;
          const resolvedTarget = toNum(res.input.target) ?? target;
          const model = buildPositionZone({
            direction,
            entry,
            stop: resolvedStop,
            target: resolvedTarget,
            expectedLoss: toNum(res.computed.expectedLoss),
            expectedProfit: toNum(res.computed.expectedProfit),
            rr: toNum(res.computed.rr),
            currency: account.currency,
            prefixes: { stop: t('zone_stop_prefix'), target: t('zone_target_prefix'), rr: t('zone_rr') },
          });
          if (!model) {
            setCalcError(t('zone_invalid_prices'));
            setOverlay(null);
            setCalc(null);
            setCalcResult(null);
            setLastPlanDraft(null);
            return;
          }
          setCalc({
            qty: res.computed.qty,
            qtyDisplay: formatQtyDisplay(res.computed.qty),
            notional: res.computed.notional,
            margin: res.computed.margin,
            rr: res.computed.rr,
            allowed: res.verdict.allowed,
            failedChecks: res.verdict.checks.filter((c) => !c.pass),
          });
          recordSuccess(res);
          setOverlay({ model, anchorSec });
          // 保存为计划必须与 calculate 同请求体：这里原样留存
          setLastPlanDraft({ body, note });
          // 刚刚生成的请求体与面板一致，解除「参数已修改」禁用
          setParamsChangedAfterGenerate(false);
        } else {
          // 无账户：本地盈亏比画区；手数与占用显示为空，也没有可保存的请求体。
          // rr 只放数值串（面板已有「盈亏比」标签，rrLabel 会重复前缀）
          setCalc({
            qty: null,
            qtyDisplay: null,
            notional: null,
            margin: null,
            rr: localRr(entry, stop, target)?.toFixed(2) ?? null,
            allowed: null,
            failedChecks: [],
          });
          recordSuccess(null);
          setOverlay({ model: preModel, anchorSec });
          setLastPlanDraft(null);
          setParamsChangedAfterGenerate(false);
        }
      } catch (err) {
        setCalcError(err instanceof ApiError ? apiErrorText(err, readStoredLang()) : t('zone_calc_failed'));
      } finally {
        setGenerating(false);
      }
    },
    [instrumentId, t, args.overrides?.calculatePosition],
  );

  const generate = useCallback(async () => {
    const current = formRef.current;
    await runGenerate(
      {
        direction: current.direction,
        entry: Number(current.entry),
        stop: Number(current.stop),
        target: Number(current.target),
        tier: current.tier,
        leverage: Number(current.leverage) || 2,
        equity: current.equity,
        accountId: current.accountId,
      },
      'button',
    );
  }, [runGenerate]);

  // ---- P1 自动刷新：决策收敛在 resolveAutoRefresh（纯函数），effect 只执行结果 ----
  const seedSignalId = latestSeed?.signalId ?? null;
  useEffect(() => {
    if (!enabled) return;
    const seed = seedRef.current;
    const latest = seed?.signalId ?? null;
    if (!latest) return;
    const decision = resolveAutoRefresh({
      autoFollow,
      dirty: dirtyRef.current,
      latestSignalId: latest,
      appliedSignalId: appliedSignalRef.current,
    });
    if (decision === 'none') return;
    if (decision === 'mark-stale') {
      setStaleSignal({ id: latest, anchorTime: seed?.anchorTime ?? null, direction: seed?.direction ?? 'LONG' });
      return;
    }
    // regenerate：覆盖字段并自动生成（用户未手改过，等价于替用户点了一次生成）
    appliedSignalRef.current = latest;
    dirtyRef.current = false;
    setSelectedSeedKey(latest);
    setStaleSignal(null);
    if (seed) applySeedFields(seed);
    void runGenerate(
      {
        direction: seed?.direction ?? 'LONG',
        entry: seed?.entry ?? Number.NaN,
        stop: seed?.stop ?? Number.NaN,
        target: seed?.target ?? Number.NaN,
        tier: formRef.current.tier,
        leverage: Number(formRef.current.leverage) || 2,
        equity: formRef.current.equity,
        accountId: formRef.current.accountId,
      },
      'autofollow',
    );
  }, [seedSignalId, autoFollow, enabled, applySeedFields, runGenerate]);

  // 提示条上的「更新」：用当前 seed 覆盖手改值并生成
  const applyStaleSignal = useCallback(() => {
    const seed = seedRef.current;
    const stale = staleSignal;
    if (!seed || !stale) return;
    appliedSignalRef.current = stale.id;
    dirtyRef.current = false;
    setSelectedSeedKey(stale.id);
    setStaleSignal(null);
    applySeedFields(seed);
    void runGenerate(
      {
        direction: seed.direction,
        entry: seed.entry,
        stop: seed.stop,
        target: seed.target,
        tier: formRef.current.tier,
        leverage: Number(formRef.current.leverage) || 2,
        equity: formRef.current.equity,
        accountId: formRef.current.accountId,
      },
      'stale-update',
    );
  }, [staleSignal, applySeedFields, runGenerate]);

  // ---- P1 保存为计划：与 calculate 完全相同的请求体（DRAFT） ----
  const canSave = !!lastPlanDraft && !!formRef.current.accountId && !paramsChangedAfterGenerate;
  const saveDisabledReason = !form.accountId
    ? t('zone_save_need_account')
    : !lastPlanDraft
      ? t('zone_save_need_generate')
      : paramsChangedAfterGenerate
        ? t('zone_save_need_regen')
        : null;
  const saveAsPlan = useCallback(async () => {
    const draft = lastPlanDraft;
    if (!draft || !formRef.current.accountId) return;
    setSaveBusy(true);
    setSaveError(null);
    try {
      const plan = await (args.overrides?.savePlan ?? savePlan)(draft.body, draft.note);
      setSavedPlanId(plan.publicId);
    } catch (err) {
      setSaveError(err instanceof ApiError ? apiErrorText(err, readStoredLang()) : t('zone_save_failed'));
    } finally {
      setSaveBusy(false);
    }
  }, [lastPlanDraft, t, args.overrides?.savePlan]);

  // ---- P2 叠加层：非活动的 seed → 本地推导的只读 ghost（无金额、本地 R:R、上限 8） ----
  const ghostOverlays = useMemo<ReadonlyArray<PositionZoneOverlay>>(() => {
    if (allSeeds.length <= 1) return [];
    const ghosts = allSeeds
      .filter((seed) => seed !== activeSeed)
      .slice(-MAX_GHOST_OVERLAYS);
    const out: PositionZoneOverlay[] = [];
    for (const seed of ghosts) {
      const model = buildPositionZone({
        direction: seed.direction,
        entry: seed.entry,
        stop: seed.stop,
        target: seed.target,
        rr: localRr(seed.entry, seed.stop, seed.target),
        prefixes: { stop: t('zone_stop_prefix'), target: t('zone_target_prefix'), rr: t('zone_rr') },
      });
      if (!model) continue;
      const source = seed.signalName ?? seed.studyId ?? t('zone_note_manual');
      const side = seed.direction === 'LONG' ? t('zone_side_long') : t('zone_side_short');
      out.push({
        model,
        anchorSec: anchorToSec(seed.anchorTime),
        ghost: true,
        label: `${source} · ${side}`,
      });
    }
    return out;
  }, [allSeeds, activeSeed, t]);

  const setShowOverlays = useCallback((next: boolean) => {
    rememberShowOverlays(next);
    setShowOverlaysState(next);
  }, []);

  // 顶层 overlay 携带叠加层（叠加开关关闭时不携带）
  const overlayWithGhosts = useMemo<PositionZoneOverlay | null>(() => {
    if (!overlay) return null;
    if (!showOverlays || ghostOverlays.length === 0) return overlay;
    return { ...overlay, overlays: ghostOverlays };
  }, [overlay, showOverlays, ghostOverlays]);

  // ---- P2 面板切换活动来源：播种该 seed 并直接生成 ----
  const selectSeed = useCallback(
    (seed: PositionZoneSeed) => {
      appliedSignalRef.current = seed.signalId;
      dirtyRef.current = false;
      setSelectedSeedKey(seed.signalId ?? seed.studyId ?? null);
      setStaleSignal(null);
      applySeedFields(seed);
      void runGenerate(
        {
          direction: seed.direction,
          entry: seed.entry,
          stop: seed.stop,
          target: seed.target,
          tier: formRef.current.tier,
          leverage: Number(formRef.current.leverage) || 2,
          equity: formRef.current.equity,
          accountId: formRef.current.accountId,
        },
        'select-source',
      );
    },
    [applySeedFields, runGenerate],
  );

  // ---- P2 拖拽联动：拖动中同步输入框（视为手改）；松手用拖后值直接生成 ----
  const onZoneDrag = useCallback(
    (field: ZoneDragField, price: number) => {
      patchForm({ [field]: roundField(price) } as Partial<PositionZoneForm>);
    },
    [patchForm],
  );
  const onZoneDragEnd = useCallback(
    (field: ZoneDragField, price: number) => {
      patchForm({ [field]: roundField(price) } as Partial<PositionZoneForm>);
      const base = overlayRef.current?.model;
      if (!base) return;
      const nextEntry = field === 'entry' ? price : base.entry;
      const nextStop = field === 'stop' ? price : base.stop;
      const nextTarget = field === 'target' ? price : base.target;
      const current = formRef.current;
      void runGenerate(
        {
          direction: base.direction,
          entry: nextEntry,
          stop: nextStop,
          target: nextTarget,
          tier: current.tier,
          leverage: Number(current.leverage) || 2,
          equity: current.equity,
          accountId: current.accountId,
        },
        'drag-end',
      );
    },
    [patchForm, runGenerate],
  );

  // ---- §16.2 重置：恢复到最近一次生成的点位（无基线 → 活动 seed 默认值） ----
  const resetToGenerated = useCallback(async () => {
    const current = formRef.current;
    const plan = resolveResetTarget({ form: current, baseline: generatedBaseline, seed: activeSeedRef.current });
    if (!plan.changed) return;
    // 二次确认（全站惯例 window.confirm）；取消不产生任何改变
    if (!window.confirm(t('zone_reset_confirm'))) return;
    if (plan.source === 'generated' && generatedBaseline) {
      // 写回表单并按生成时数值重新生成（图上区域与校验结果同步恢复）；不覆盖基线
      const merged: PositionZoneForm = {
        ...current,
        direction: plan.target.direction,
        entry: plan.target.entry,
        stop: plan.target.stop,
        target: plan.target.target,
        leverage: plan.target.leverage,
      };
      formRef.current = merged;
      setForm(merged);
      await runGenerate(
        {
          direction: merged.direction,
          entry: Number(merged.entry),
          stop: Number(merged.stop),
          target: Number(merged.target),
          tier: merged.tier,
          leverage: Number(merged.leverage) || 2,
          equity: merged.equity,
          accountId: merged.accountId,
        },
        'reset',
      );
      // 恢复基线记录的「用户手改过」语义；若还有待处理的新信号提示条，保持 dirty——
      // 用户还没接纳新信号，提示条继续有效（点「更新」后才恢复自动跟随）
      dirtyRef.current = resolveDirtyAfterReset({
        baselineDirty: generatedBaseline.dirty,
        hasStale: staleSignalRef.current != null,
      });
    } else {
      // 无基线：只恢复表单默认值（方向 / 价格取活动 seed，杠杆默认 2），不触发生成。
      // 表单与活动 seed 一致 = 已接纳该信号：清掉提示条、记为已入账，避免矛盾态
      setForm((prev) => ({
        ...prev,
        direction: plan.target.direction,
        entry: plan.target.entry,
        stop: plan.target.stop,
        target: plan.target.target,
        leverage: plan.target.leverage,
      }));
      const seed = activeSeedRef.current;
      if (seed?.signalId) appliedSignalRef.current = seed.signalId;
      setStaleSignal(null);
      dirtyRef.current = false;
    }
  }, [generatedBaseline, t, runGenerate]);

  // ---- §16.5 调整建议一键应用：写回表单并立即按新值生成（同步 ref 避免读到旧表单） ----
  const applyAdjustment = useCallback(
    (patch: Partial<Pick<PositionZoneForm, 'leverage' | 'stop' | 'target'>>) => {
      const merged = { ...formRef.current, ...patch };
      formRef.current = merged;
      setForm(merged);
      void runGenerate(
        {
          direction: merged.direction,
          entry: Number(merged.entry),
          stop: Number(merged.stop),
          target: Number(merged.target),
          tier: merged.tier,
          leverage: Number(merged.leverage) || 2,
          equity: merged.equity,
          accountId: merged.accountId,
        },
        'adjust',
      );
    },
    [runGenerate],
  );

  // ---- §16.3 详情懒加载：活动点位复用最近一次计算结果，非活动点位按 seed 现算 ----
  const detailReqRef = useRef(0);
  const loadSeedDetail = useCallback(
    async (seed: PositionZoneSeed) => {
      const req = ++detailReqRef.current;
      // 活动点位：直接复用最近一次生成的计算结果（同参数，无需再请求）；
      // 手动点位（manualFormSeed 构造，修复 N5）同样复用，不额外发请求
      if ((seed === activeSeedRef.current || isManualSeed(seed)) && calcResultRef.current) {
        setSeedDetail({ seed, status: 'done', result: calcResultRef.current, error: null });
        return;
      }
      const account = accountsRef.current.find((a) => a.publicId === formRef.current.accountId) ?? null;
      if (!account) {
        setSeedDetail({ seed, status: 'no-account', result: null, error: null });
        return;
      }
      setSeedDetail({ seed, status: 'loading', result: null, error: null });
      const current = formRef.current;
      const body: CalculateBody = {
        accountPublicId: account.publicId,
        instrumentId,
        equity: normalizeEquityField(current.equity) || account.cash,
        leverage: Number(current.leverage) || 2,
        side: seed.direction,
        stopMode: 'PRICE',
        entry: String(seed.entry),
        stop: String(seed.stop),
        target: String(seed.target),
        period: current.tier,
      };
      try {
        const res = await (args.overrides?.calculatePosition ?? calculatePosition)(body);
        if (detailReqRef.current !== req) return;
        setSeedDetail({ seed, status: 'done', result: res, error: null });
      } catch (err) {
        if (detailReqRef.current !== req) return;
        setSeedDetail({
          seed,
          status: 'error',
          result: null,
          error: err instanceof ApiError ? apiErrorText(err, readStoredLang()) : t('zone_calc_failed'),
        });
      }
    },
    [instrumentId, t, args.overrides?.calculatePosition],
  );
  const closeSeedDetail = useCallback(() => setSeedDetail(null), []);

  return {
    form,
    patchForm,
    accounts,
    calc,
    calcError,
    generating,
    overlay: overlayWithGhosts,
    generate,
    clear,
    autoFollow,
    setAutoFollow,
    staleSignal,
    applyStaleSignal,
    canSave,
    saveDisabledReason,
    paramsChangedAfterGenerate,
    saveBusy,
    savedPlanId,
    saveError,
    saveAsPlan,
    activeSeed,
    seeds: allSeeds,
    showOverlays,
    setShowOverlays,
    selectSeed,
    onZoneDrag,
    onZoneDragEnd,
    generatedBaseline,
    resetToGenerated,
    applyAdjustment,
    calcResult,
    seedDetail,
    loadSeedDetail,
    closeSeedDetail,
  };
}
