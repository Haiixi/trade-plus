import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError } from '../../shared/http';
import { apiErrorText } from '../../shared/http/errors';
import { useI18n, readStoredLang } from '../../shared/i18n';
import { fetchAccounts } from '../paper/api';
import type { AccountSummary } from '../paper/types';
import { calculatePosition, savePlan } from '../position/api';
import type { CalculateBody, CheckView, Plan } from '../position/types';
import {
  anchorToSec,
  buildPositionZone,
  localRr,
  periodForInterval,
  resolveAutoRefresh,
  type PositionZoneOverlay,
  type PositionZoneSeed,
  type ZoneDirection,
  type ZoneDragField,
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

/** 无头验证用的假接口注入（生产恒为 undefined）。 */
export type PositionZoneApiOverrides = {
  calculatePosition?: (body: CalculateBody) => Promise<import('../position/types').CalculationResult>;
  savePlan?: (body: CalculateBody, note?: string) => Promise<Plan>;
  /** 提供时跳过 fetchAccounts（不访问网络）。 */
  accounts?: AccountSummary[];
};

/** 推导数值 → 表单串：10 位有效数字去浮点尾差（100.20000000000001 → 100.2）。 */
function toFieldNumber(v: number): string {
  if (!Number.isFinite(v)) return '';
  return String(Number(v.toPrecision(10)));
}

function toNum(v: string | null | undefined): number | null {
  if (v == null || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

/** 手数显示串：≤6 位有效数字、去尾零（71.42857142 → 71.4286；原值保留在 qty）。 */
function toDisplayQty(v: string | null): string | null {
  if (v == null || v === '') return null;
  const n = Number(v);
  if (!Number.isFinite(n) || n <= 0) return v;
  return String(Number(n.toPrecision(6)));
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
  /** 用户改过方向/价格/账户等之后不再自动跟随（新信号只出提示条）。 */
  const dirtyRef = useRef(false);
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
    setCalcError(null);
    setStaleSignal(null);
    setLastPlanDraft(null);
    setSavedPlanId(null);
    setSaveError(null);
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
      entry: toFieldNumber(seed.entry),
      stop: toFieldNumber(seed.stop),
      target: toFieldNumber(seed.target),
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
    setCalcError(null);
    setLastPlanDraft(null);
    setSavedPlanId(null);
  }, []);

  // ---- 生成：按钮流（读表单）与自动流（读 seed）共用同一套请求体构建 ----
  const runGenerate = useCallback(
    async (input: {
      direction: ZoneDirection;
      entry: number;
      stop: number;
      target: number;
      tier: ZonePeriod;
      leverage: number;
      equity: string;
      accountId: string;
    }) => {
      const { direction, entry, stop, target } = input;
      const valid = [entry, stop, target].every((v) => Number.isFinite(v) && v > 0);
      // 先做本地顺序校验（LONG: stop < entry < target，SHORT 相反），非法直接提示且不画
      const preModel = valid
        ? buildPositionZone({
            direction,
            entry,
            stop,
            target,
            prefixes: { stop: t('zone_stop_prefix'), target: t('zone_target_prefix') },
          })
        : null;
      if (!preModel) {
        setCalcError(t('zone_invalid_prices'));
        setCalc(null);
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
      try {
        if (account) {
          const body: CalculateBody = {
            accountPublicId: account.publicId,
            instrumentId,
            equity: input.equity.trim() || account.cash,
            leverage: input.leverage > 0 ? input.leverage : 2,
            side: direction,
            stopMode: 'PRICE',
            entry: String(entry),
            stop: String(stop),
            target: String(target),
            period: input.tier,
          };
          const res = await (args.overrides?.calculatePosition ?? calculatePosition)(body);
          // 数值必须与接口同参数结果一致：qty / margin / rr 逐字透出，金额与币种进标签
          const model = buildPositionZone({
            direction,
            entry,
            stop,
            target,
            expectedLoss: toNum(res.computed.expectedLoss),
            expectedProfit: toNum(res.computed.expectedProfit),
            rr: toNum(res.computed.rr),
            currency: account.currency,
            prefixes: { stop: t('zone_stop_prefix'), target: t('zone_target_prefix') },
          });
          if (!model) {
            setCalcError(t('zone_invalid_prices'));
            setOverlay(null);
            setCalc(null);
            setLastPlanDraft(null);
            return;
          }
          setCalc({
            qty: res.computed.qty,
            qtyDisplay: toDisplayQty(res.computed.qty),
            notional: res.computed.notional,
            margin: res.computed.margin,
            rr: res.computed.rr,
            allowed: res.verdict.allowed,
            failedChecks: res.verdict.checks.filter((c) => !c.pass),
          });
          setOverlay({ model, anchorSec });
          // 保存为计划必须与 calculate 同请求体：这里原样留存
          setLastPlanDraft({ body, note });
          // 刚刚生成的请求体与面板一致，解除「参数已修改」禁用
          setParamsChangedAfterGenerate(false);
        } else {
          // 无账户：本地 R:R 画区；手数与占用显示为空，也没有可保存的请求体
          setCalc({
            qty: null,
            qtyDisplay: null,
            notional: null,
            margin: null,
            rr: preModel.rrLabel,
            allowed: null,
            failedChecks: [],
          });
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
    await runGenerate({
      direction: current.direction,
      entry: Number(current.entry),
      stop: Number(current.stop),
      target: Number(current.target),
      tier: current.tier,
      leverage: Number(current.leverage) || 2,
      equity: current.equity,
      accountId: current.accountId,
    });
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
    void runGenerate({
      direction: seed?.direction ?? 'LONG',
      entry: seed?.entry ?? Number.NaN,
      stop: seed?.stop ?? Number.NaN,
      target: seed?.target ?? Number.NaN,
      tier: formRef.current.tier,
      leverage: Number(formRef.current.leverage) || 2,
      equity: formRef.current.equity,
      accountId: formRef.current.accountId,
    });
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
    void runGenerate({
      direction: seed.direction,
      entry: seed.entry,
      stop: seed.stop,
      target: seed.target,
      tier: formRef.current.tier,
      leverage: Number(formRef.current.leverage) || 2,
      equity: formRef.current.equity,
      accountId: formRef.current.accountId,
    });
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
        prefixes: { stop: t('zone_stop_prefix'), target: t('zone_target_prefix') },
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
      void runGenerate({
        direction: seed.direction,
        entry: seed.entry,
        stop: seed.stop,
        target: seed.target,
        tier: formRef.current.tier,
        leverage: Number(formRef.current.leverage) || 2,
        equity: formRef.current.equity,
        accountId: formRef.current.accountId,
      });
    },
    [applySeedFields, runGenerate],
  );

  // ---- P2 拖拽联动：拖动中同步输入框（视为手改）；松手用拖后值直接生成 ----
  const onZoneDrag = useCallback(
    (field: ZoneDragField, price: number) => {
      patchForm({ [field]: toFieldNumber(price) } as Partial<PositionZoneForm>);
    },
    [patchForm],
  );
  const onZoneDragEnd = useCallback(
    (field: ZoneDragField, price: number) => {
      patchForm({ [field]: toFieldNumber(price) } as Partial<PositionZoneForm>);
      const base = overlayRef.current?.model;
      if (!base) return;
      const nextEntry = field === 'entry' ? price : base.entry;
      const nextStop = field === 'stop' ? price : base.stop;
      const nextTarget = field === 'target' ? price : base.target;
      const current = formRef.current;
      void runGenerate({
        direction: base.direction,
        entry: nextEntry,
        stop: nextStop,
        target: nextTarget,
        tier: current.tier,
        leverage: Number(current.leverage) || 2,
        equity: current.equity,
        accountId: current.accountId,
      });
    },
    [patchForm, runGenerate],
  );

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
  };
}
