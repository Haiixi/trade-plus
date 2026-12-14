import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError } from '../../shared/http';
import { apiErrorText } from '../../shared/http/errors';
import { readStoredLang } from '../../shared/i18n';
import {
  RENDERER_CAPABILITIES,
  createChartSession,
  fetchChartHistory,
  fetchChartSnapshot,
  newIdempotencyKey,
  releaseChartSession,
  type ChartCandleRow,
  type ChartErrorFrame,
  type ChartPatchFrame,
  type ChartResetFrame,
  type ChartSubscribeFrame,
  fetchChartPreview,
} from './chartStudiesApi';
import {
  applyPatch,
  applySnapshot,
  isGap,
  mergeHistoryPage,
  sessionCandleUpserts,
  type ChartStudySessionState,
} from './chartStudyState';
import type { MarketdataFrame, MarketdataWs } from './ws';

/**
 * 图表会话生命周期：按当前选择创建一个服务端会话，处理 chart.patch /
 * chart.reset / chart.error，断线重连后由 ws 层重发订阅。
 * 请求代次（generation）保证旧请求与旧会话的帧绝不会写入新视图。
 */

export type ChartStudySelection = {
  instanceId: string;
  sourceRef:
    | { kind: 'artifact'; artifactId: string }
    | { kind: 'indicator'; publicId: string };
  params: Record<string, number | boolean | string>;
};

export type ChartStudiesStatus = 'idle' | 'loading' | 'live' | 'error';

export type UseChartStudiesArgs = {
  instrumentId: string;
  interval: string;
  /** K 线模式才启用；分时视图传 false。 */
  enabled: boolean;
  /** 有序的研究选择（artifact 或 v1 自定义指标）。 */
  selections: ChartStudySelection[];
  /** 快照窗口大小（仅创建会话时读取）。 */
  limit: number;
  /**
   * 历史回放截止时间。设置后创建只读历史会话，不订阅实时 WS；
   * 只返回该时间之前已收盘的 K 线，避免未来数据。
   */
  asOf?: string | null;
  /** 页面持有的 WS 连接（连接建立前为 null；历史回放模式可为 null）。 */
  ws: MarketdataWs | null;
  /** 页面 WS 连接的帧回调槽位；本 hook 注册图表帧处理。 */
  frameHandlerRef: { current: ((frame: MarketdataFrame) => void) | null };
  /** 已应用 patch 里的 candle.upsert 行（页面并回自己的 K 线缓存）。 */
  onCandlesUpserted?: (rows: ChartCandleRow[]) => void;
};

export type UseChartStudiesResult = {
  state: ChartStudySessionState | null;
  status: ChartStudiesStatus;
  error: string | null;
  /** 因 reset/error 重建会话的次数。 */
  recreateNonce: number;
  /** 发布窗口之前是否还有可翻的历史（来自最新快照/历史页）。 */
  hasMoreHistory: boolean;
  /** 加载更早的一页历史；返回并入的 bar 数与该页之后是否还有更早数据。 */
  /**
   * 补更早的一页（点/事件/对象）。`override` 用于「点击按钮」这类同步可拿到当前会话的场景：
   * 建会话 effect 的清理会先把 stateRef 置空，闭包里读 ref 可能拿到 null，
   * 而渲染期的 state 一定是这一轮的真实会话。
   */
  requestPreview: (bar: Record<string, string>) => Promise<import('./chartStudiesApi').ChartPreviewResponse | null>;
  clearPreview: () => void;
  preview: import('./chartStudiesApi').ChartPreviewResponse | null;
  loadHistory: (
    pageSize?: number,
    override?: ChartStudySessionState | null,
  ) => Promise<{ loaded: number; hasMore: boolean }>;
};

function errorMessage(err: unknown): string {
  // 界面统一报错取词：不拼 CODE 前缀（语言读存储偏好，hook 内无 lang）
  if (err instanceof ApiError) return apiErrorText(err, readStoredLang());
  if (err instanceof Error) return err.message;
  return '创建图表会话失败';
}

function trackedFrame(sessionId: string, epoch: string, afterRevision: number): ChartSubscribeFrame {
  return { type: 'chart.subscribe', sessionId, epoch, afterRevision };
}

export function useChartStudies(args: UseChartStudiesArgs): UseChartStudiesResult {
  const { instrumentId, interval, enabled, selections, limit, ws, frameHandlerRef } = args;

  // ---- 每次渲染刷新的“最新值”镜像（供异步流程读取） ----
  const selectionsRef = useRef(selections);
  selectionsRef.current = selections;
  const limitRef = useRef(limit);
  limitRef.current = limit;
  const inputsRef = useRef({ instrumentId, interval, enabled, asOf: args.asOf ?? null });
  inputsRef.current = { instrumentId, interval, enabled, asOf: args.asOf ?? null };
  const wsRef = useRef<MarketdataWs | null>(ws);
  wsRef.current = ws;
  const onCandlesRef = useRef(args.onCandlesUpserted);
  onCandlesRef.current = args.onCandlesUpserted;

  const [state, setState] = useState<ChartStudySessionState | null>(null);
  const stateRef = useRef<ChartStudySessionState | null>(null);
  stateRef.current = state;

  const [status, setStatus] = useState<ChartStudiesStatus>('idle');
  const statusRef = useRef<ChartStudiesStatus>('idle');
  const setStatusBoth = useCallback((next: ChartStudiesStatus) => {
    statusRef.current = next;
    setStatus(next);
  }, []);

  const [error, setError] = useState<string | null>(null);
  // 预览层（AC-10）：未收盘 bar 的临时点/事件/对象；收盘 patch、重置、会话重建都会清空。
  const [preview, setPreview] = useState<import('./chartStudiesApi').ChartPreviewResponse | null>(null);
  const previewRef = useRef<import('./chartStudiesApi').ChartPreviewResponse | null>(null);
  /** 部署能力：只提供收盘行情时不提供预览入口（快照 capabilities.currentBarPreview）。 */
  const previewSupportedRef = useRef(true);
  previewRef.current = preview;
  const clearPreview = useCallback(() => {
    previewRef.current = null;
    setPreview(null);
  }, []);
  const [recreateNonce, setRecreateNonce] = useState(0);

  /** 请求代次：cleanup / 重建时递增，旧代次的响应与帧全部作废。 */
  const genRef = useRef(0);
  /** 当前在册会话（同一时刻至多一个）。 */
  const activeSessionRef = useRef<string | null>(null);

  const wsReady = ws != null;
  const selectionSignature = useMemo(() => {
    return selections
      .map((s) => {
        const ref =
          s.sourceRef.kind === 'artifact'
            ? `artifact:${s.sourceRef.artifactId}`
            : `indicator:${s.sourceRef.publicId}`;
        return `${s.instanceId}=${ref}#${JSON.stringify(s.params)}`;
      })
      .join('|');
  }, [selections]);

  const sendSubscribe = useCallback(
    (target: MarketdataWs, frame: ChartSubscribeFrame) => {
      target.setChartSubscription(frame);
      target.sendChart(frame);
    },
    [],
  );

  const releaseSession = useCallback((sessionId: string | null) => {
    if (!sessionId) return;
    void releaseChartSession(sessionId).catch(() => {});
  }, []);

  /** 会话创建：效果体与 reset/error 重建共用。代次过期时丢弃并释放刚建的会话。 */
  const createSession = useCallback(() => {
    const { instrumentId: iid, interval: itv, enabled: en, asOf } = inputsRef.current;
    const conn = wsRef.current;
    const sels = selectionsRef.current;
    const replay = asOf != null && asOf !== '';
    // 历史回放不依赖实时 WS；实时模式仍必须等 WS 连接就绪。
    if (!en || sels.length === 0 || (!conn && !replay)) return;
    const gen = ++genRef.current;
    setStatusBoth('loading');
    setError(null);
    void (async () => {
      try {
        const snapshot = await createChartSession(
          {
            schemaVersion: 2,
            instrumentId: iid,
            interval: itv,
            mode: 'confirmed',
            limit: limitRef.current,
            ...(replay ? { asOf } : {}),
            rendererCapabilities: RENDERER_CAPABILITIES,
            studies: sels.map((s) => ({
              instanceId: s.instanceId,
              sourceRef: s.sourceRef,
              params: s.params,
              paneId: 'main',
            })),
          },
          newIdempotencyKey(),
        );
        // 部署能力声明：只提供收盘行情时不提供预览（AC-10）
        previewSupportedRef.current =
          !replay && snapshot.capabilities?.currentBarPreview !== false;
        if (!previewSupportedRef.current) {
          previewRef.current = null;
          setPreview(null);
        }
        if (gen !== genRef.current) {
          // 过期响应：刚创建的会话立即释放，绝不入图
          releaseSession(snapshot.sessionId);
          return;
        }
        if (activeSessionRef.current && activeSessionRef.current !== snapshot.sessionId) {
          releaseSession(activeSessionRef.current);
        }
        activeSessionRef.current = snapshot.sessionId;
        const next = applySnapshot(null, snapshot);
        stateRef.current = next;
        setState(next);
        if (!replay && wsRef.current) {
          sendSubscribe(wsRef.current, trackedFrame(next.sessionId, next.epoch, next.revision));
        }
        setStatusBoth('live');
        setError(null);
      } catch (err) {
        if (gen !== genRef.current) return;
        setStatusBoth('error');
        setError(errorMessage(err));
      }
    })();
  }, [releaseSession, sendSubscribe, setStatusBoth]);

  /** 快照重同步：gap、reset(action=snapshot)；快照不可读时重建会话。 */
  const resyncSnapshot = useCallback(
    (reason: string) => {
      const current = stateRef.current;
      if (!current) return;
      const gen = genRef.current;
      setStatusBoth('loading');
      void (async () => {
        try {
          const snapshot = await fetchChartSnapshot(current.sessionId);
          if (gen !== genRef.current) return;
          const next = applySnapshot(null, snapshot);
          stateRef.current = next;
          setState(next);
          if (wsRef.current) {
            sendSubscribe(wsRef.current, trackedFrame(next.sessionId, next.epoch, next.revision));
          }
          setStatusBoth('live');
          setError(null);
        } catch (err) {
          if (gen !== genRef.current) return;
          // 快照已不可读（会话不存在/过期）→ 重建会话
          if (err instanceof ApiError && (err.status === 404 || err.status === 410)) {
            setRecreateNonce((n) => n + 1);
            setStatusBoth('loading');
            setError(null);
            createSession();
            return;
          }
          setStatusBoth('error');
          setError(`快照重同步失败（${reason}）: ${errorMessage(err)}`);
        }
      })();
    },
    [createSession, sendSubscribe, setStatusBoth],
  );

  // ---- 图表帧处理（注册进页面 WS 连接的帧槽位） ----
  useEffect(() => {
    frameHandlerRef.current = (frame: MarketdataFrame) => {
      const type = frame.type;
      if (type === 'chart.patch') {
        const patch = frame as unknown as ChartPatchFrame;
        const current = stateRef.current;
        if (!current || patch.sessionId !== current.sessionId) return;
        if (isGap(patch, current)) {
          // 补发缺口：停止应用，取新快照后按新版本重新订阅
          resyncSnapshot('gap');
          return;
        }
        const result = applyPatch(current, patch);
        if (result.outcome !== 'applied' || !result.state) return;
        // 收盘数据一到，上一次预览层整体撤回（AC-10）
        clearPreview();
        stateRef.current = result.state;
        setState(result.state);
        // 更新重发帧的 afterRevision（断线重连后从最新已应用版本续传）
        const conn = wsRef.current;
        if (conn) {
          conn.setChartSubscription(
            trackedFrame(result.state.sessionId, result.state.epoch, result.state.revision),
          );
        }
        const rows = sessionCandleUpserts(patch);
        if (rows.length > 0) onCandlesRef.current?.(rows);
        return;
      }
      if (type === 'chart.reset') {
        const reset = frame as unknown as ChartResetFrame;
        const current = stateRef.current;
        if (!current || reset.sessionId !== current.sessionId) return;
        if (reset.action === 'session') {
          // 会话已被服务端关闭/回收 → 重建。来源被删除/撤权（ARTIFACT_REVOKED）时重建会失败，
          // 用明确文案让用户知道要去掉该研究，而不是看到一个"创建会话失败"的死循环。
          setRecreateNonce((n) => n + 1);
          setStatusBoth('loading');
          setError(
            reset.reason === 'ARTIFACT_REVOKED'
              ? 'ARTIFACT_REVOKED: 研究来源已被删除或撤权，请移除该指标后重试'
              : null,
          );
          createSession();
          return;
        }
        // action=snapshot：applySnapshot 整体替换即完成“清理旧快照”
        resyncSnapshot('reset');
        return;
      }
      if (type === 'chart.error') {
        const errFrame = frame as unknown as ChartErrorFrame;
        const current = stateRef.current;
        if (!current) return;
        if (errFrame.sessionId && errFrame.sessionId !== current.sessionId) return;
        if (errFrame.code === 'NOT_FOUND' || errFrame.code === 'SESSION_EXPIRED') {
          setRecreateNonce((n) => n + 1);
          setStatusBoth('loading');
          setError(null);
          createSession();
          return;
        }
        setStatusBoth('error');
        setError(`${errFrame.code}: ${errFrame.message ?? '图表会话错误'}`);
        return;
      }
      // chart.subscribed / chart.unsubscribed / candle → 无需处理
    };
    return () => {
      frameHandlerRef.current = null;
    };
  }, [clearPreview, createSession, frameHandlerRef, resyncSnapshot, setStatusBoth]);

  // ---- 会话创建/清理主效果 ----
  useEffect(() => {
    const replay = args.asOf != null && args.asOf !== '';
    if (!enabled || selections.length === 0 || (!ws && !replay)) {
      genRef.current += 1;
      if (ws) ws.setChartSubscription(null);
      if (activeSessionRef.current) {
        const sid = activeSessionRef.current;
        activeSessionRef.current = null;
        releaseSession(sid);
      }
      stateRef.current = null;
      setState(null);
      setStatusBoth('idle');
      setError(null);
      return;
    }
    createSession();
    return () => {
      // 本代次作废：退订 + 释放会话 + 清状态
      genRef.current += 1;
      const conn = wsRef.current;
      if (conn) conn.setChartSubscription(null);
      if (activeSessionRef.current) {
        const sid = activeSessionRef.current;
        activeSessionRef.current = null;
        releaseSession(sid);
      }
      stateRef.current = null;
      setState(null);
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps -- 只依赖 wsReady：ws 对象每次重连都换新
  }, [
    args.asOf,
    createSession,
    enabled,
    instrumentId,
    interval,
    releaseSession,
    selectionSignature,
    selections.length,
    setStatusBoth,
    // 依赖「WS 是否可用」这个布尔而不是 ws 对象：WS 对象每次重连都会换新，用对象做依赖会让
    // 重连触发「清理（state 置空）→ 重建会话」的抖动，抖动窗口里 loadHistory 读到 null。
    wsReady,
  ]);

  /** 请求一次未收盘 bar 预览（AC-10）：结果只进预览层，不写回会话；下一次收盘 patch 自动撤回。 */
  const requestPreview = useCallback(
    async (bar: Record<string, string>) => {
      const current = stateRef.current;
      if (!current || current.status !== 'live') return null;
      try {
        if (!previewSupportedRef.current) return null;
      const response = await fetchChartPreview(current.sessionId, bar);
        if (stateRef.current?.sessionId === response.sessionId) {
          previewRef.current = response;
          setPreview(response);
        }
        return response;
      } catch {
        return null;
      }
    },
    [],
  );
  // ---- 历史翻页（AC-07）：只补旧数据，实时侧更新的同 key 记录不被覆盖 ----
  const historyCursorRef = useRef<string | null>(null);
  const historyLoadingRef = useRef(false);

  const loadHistory = useCallback(
    async (
      pageSize = 300,
      override?: ChartStudySessionState | null,
    ): Promise<{ loaded: number; hasMore: boolean }> => {
      // 建会话 effect 的清理会先把 stateRef 置空；点击按钮这类场景渲染期的 state 才是当前会话，
      // 因此允许调用方显式传入，避免读到一个被清空的 ref。
      const current = stateRef.current ?? override ?? null;
      if (!current || current.status !== 'live' || historyLoadingRef.current) {
        return { loaded: 0, hasMore: current?.hasMore === true };
      }
      const beforeExclusive = current.candles[0]?.openTime;
      if (!beforeExclusive) return { loaded: 0, hasMore: false };
      const gen = genRef.current;
      historyLoadingRef.current = true;
      try {
        const page = await fetchChartHistory(current.sessionId, {
          snapshotToken: `${current.sessionId}:${current.epoch}:${current.revision}`,
          ...(historyCursorRef.current
            ? { cursor: historyCursorRef.current }
            : { beforeExclusive }),
          limit: pageSize,
        });
        // 代次/会话变了就丢弃（历史页属于旧会话）
        const latest = stateRef.current;
        if (gen !== genRef.current || !latest || latest.sessionId !== current.sessionId) {
          return { loaded: 0, hasMore: false };
        }
        const merged = mergeHistoryPage(latest, page);
        if (!merged.accepted) {
          return { loaded: 0, hasMore: false };
        }
        historyCursorRef.current = page.nextCursor;
        stateRef.current = merged.state;
        setState(merged.state);
        return { loaded: merged.candlesAdded, hasMore: merged.hasMore };
      } catch (err) {
        if (err instanceof ApiError && err.status === 410) {
          // token 过期：按契约重新拉快照（不静默丢历史）
          setError('快照已过期，正在重新同步');
          resyncSnapshot('history-expired');
        }
        return { loaded: 0, hasMore: false };
      } finally {
        historyLoadingRef.current = false;
      }
    },
    [resyncSnapshot],
  );

  const hasMoreHistory = state?.hasMore === true;

  return { state, status, error, recreateNonce, hasMoreHistory, loadHistory, preview, requestPreview, clearPreview };
}
