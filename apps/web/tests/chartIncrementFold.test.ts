import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import {
  applyPatch,
  applySnapshot,
  isGap,
} from '../src/features/markets/chartStudyState.ts';
import type { ChartStudySessionState } from '../src/features/markets/chartStudyState.ts';
import type {
  ChartPatchFrame,
  ChartStudyPoint,
  ChartStudySnapshot,
} from '../src/features/markets/chartStudiesApi.ts';

/**
 * 收盘合批折叠（E5）夹具回放：Java 侧真实服务（建会话 → 通知 → 抓真实 chart.patch）
 * 把「初始快照 / 按序补丁 / 最终服务端快照 / 固定起点全新会话快照」写到夹具目录，
 * 本文件用真实的 chartStudyState 状态机归并后逐值对照。没有夹具参数时跳过
 * （供仓库根 `node --test` 汇总命令跑空转）。
 *
 * 用法：node --experimental-strip-types apps/web/tests/chartIncrementFold.test.ts <夹具目录>
 */

type Meta = {
  case: string;
  expected: {
    patchCount: number;
    candleCount: number;
    studyStatus: Record<string, 'ready' | 'warmingUp'>;
    statusOpCount: number;
  };
  reference?: {
    instanceId: string;
    csv: string;
    seriesIds: string[];
    windowFrom: string;
    windowTo: string;
    windowRowCount: number;
  };
};

function loadJson<T>(file: string): T {
  return JSON.parse(readFileSync(file, 'utf8')) as T;
}

/** 与 applySnapshot 相同的结构对齐（排序 + 键控），不改任何取值。
 * 注意 applySnapshot 的 decl 是整段快照 series 对象（内嵌旧 points 副本），比较时剥掉。 */
function comparable(state: ChartStudySessionState) {
  return {
    asOf: state.asOf,
    candles: state.candles,
    studies: Object.values(state.studies)
      .map((inst) => ({
        instanceId: inst.instanceId,
        studyStatus: inst.studyStatus,
        params: inst.params,
        series: Object.entries(inst.series)
          .map(([seriesId, s]) => {
            const decl = { ...s.decl };
            delete (decl as Record<string, unknown>).points;
            return { id: seriesId, decl, points: s.points };
          })
          .sort((a, b) => (a.id < b.id ? -1 : 1)),
        fills: inst.fills,
        events: Object.values(inst.events).sort((a, b) => (a.id < b.id ? -1 : 1)),
      }))
      .sort((a, b) => (a.instanceId < b.instanceId ? -1 : 1)),
  };
}

function parseCsv(text: string): Map<string, Map<string, string>> {
  const lines = text.trim().split(/\r?\n/);
  const header = lines[0].split(',');
  const rows = new Map<string, Map<string, string>>();
  for (let i = 1; i < lines.length; i++) {
    const cells = lines[i].split(',');
    const row = new Map<string, string>();
    header.forEach((h, idx) => row.set(h, cells[idx] ?? ''));
    rows.set(row.get('openTime')!, row);
  }
  return rows;
}

/** 空 ⇄ null 视为同 na；数值按 1e-9 绝对容差（与 E3 修正核对一致）。 */
function sameValue(pointV: string | null | undefined, csvCell: string): boolean {
  const a = pointV == null || pointV === '' ? null : pointV;
  const b = csvCell === '' ? null : csvCell;
  if (a === null && b === null) return true;
  if (a === null || b === null) return false;
  const fa = Number(a);
  const fb = Number(b);
  if (!Number.isFinite(fa) || !Number.isFinite(fb)) return a === b;
  return Math.abs(fa - fb) <= 1e-9;
}

test('fold fixtures: merged client state equals final and fresh-start snapshots', (t) => {
  const fixtureDir = process.argv[2];
  if (!fixtureDir) {
    t.skip('no fixture directory argument (run via the Java harness)');
    return;
  }
  const initial = loadJson<ChartStudySnapshot>(path.join(fixtureDir, 'initial-snapshot.json'));
  const finalSnapshot = loadJson<ChartStudySnapshot>(path.join(fixtureDir, 'final-snapshot.json'));
  const freshSnapshot = loadJson<ChartStudySnapshot>(path.join(fixtureDir, 'fresh-snapshot.json'));
  const meta = loadJson<Meta>(path.join(fixtureDir, 'meta.json'));
  const patches = loadJson<ChartPatchFrame[]>(path.join(fixtureDir, 'patches.json'));

  // ---- 按序归并（快照 + 按序补丁 == 断线重连「快照加重放补丁」的同一路径） ----
  let state = applySnapshot(null, initial);
  assert.equal(state.sessionId, initial.sessionId);
  for (const frame of patches) {
    assert.equal(
      isGap(frame, state),
      false,
      `patch ${frame.revision} replayed in order must not be a gap`,
    );
    const r = applyPatch(state, frame);
    assert.equal(r.outcome, 'applied', `patch ${frame.revision} must apply`);
    state = r.state!;
  }
  assert.equal(patches.length, meta.expected.patchCount, 'patch count');

  // ---- 蜡烛：数量与逐根内容严格等于两份服务端快照 ----
  assert.equal(state.candles.length, meta.expected.candleCount, 'merged candle count');
  assert.equal(finalSnapshot.candles.length, meta.expected.candleCount, 'final snapshot candle count');
  assert.equal(freshSnapshot.candles.length, meta.expected.candleCount, 'fresh snapshot candle count');
  const merged = comparable(state);
  const finalState = applySnapshot(null, finalSnapshot);
  const freshState = applySnapshot(null, freshSnapshot);
  const finalComparable = comparable(finalState);
  const freshComparable = comparable(freshState);
  assert.deepEqual(merged.candles, finalComparable.candles, 'merged candles == final snapshot candles');
  assert.deepEqual(merged.candles, freshComparable.candles, 'merged candles == fixed-start fresh candles');

  // ---- studies：状态、序列点/段 id、填色声明、事件逐值相等 ----
  assert.deepEqual(merged.studies, finalComparable.studies, 'merged studies == final snapshot studies');
  assert.deepEqual(merged.studies, freshComparable.studies, 'merged studies == fixed-start fresh studies');
  for (const [instanceId, status] of Object.entries(meta.expected.studyStatus)) {
    assert.equal(state.studies[instanceId].studyStatus, status, `merged studyStatus ${instanceId}`);
    assert.equal(finalState.studies[instanceId].studyStatus, status, `final snapshot status ${instanceId}`);
    assert.equal(freshState.studies[instanceId].studyStatus, status, `fresh snapshot status ${instanceId}`);
  }

  // ---- asOf 与补丁链一致 ----
  assert.equal(state.asOf, finalSnapshot.asOf, 'merged asOf == final snapshot asOf');
  assert.equal(state.asOf, freshSnapshot.asOf, 'merged asOf == fresh snapshot asOf');

  // ---- 补丁原文重放（重复帧 revision <= 已应用）被忽略，终态不变 ----
  const beforeDup = comparable(state);
  const dup = applyPatch(state, patches[patches.length - 1]);
  assert.equal(dup.outcome, 'ignored', 'duplicate patch (revision <= applied) ignored');
  assert.deepEqual(comparable(dup.state!), beforeDup, 'state unchanged after duplicate patch');

  // ---- 修正后 Pine 参考（E3 reference_run.csv）：窗口内曲线值、蜡烛与事件逐行核对 ----
  if (meta.reference) {
    const ref = meta.reference;
    const csv = parseCsv(readFileSync(path.join(fixtureDir, ref.csv), 'utf8'));
    const mergedStudy = state.studies[ref.instanceId];
    const freshStudy = freshState.studies[ref.instanceId];
    let checked = 0;
    for (const [t, row] of csv) {
      if (t < ref.windowFrom || t > ref.windowTo) continue;
      checked += 1;
      for (const seriesId of ref.seriesIds) {
        const label = `${seriesId}@${t}`;
        const freshPoint: ChartStudyPoint | undefined = freshStudy.series[seriesId]?.points.find(
          (p) => p.t === t,
        );
        assert.ok(freshPoint, `fresh series point missing: ${label}`);
        assert.ok(
          sameValue(freshPoint.v, row.get(seriesId) ?? ''),
          `fresh ${label}: ${freshPoint.v} vs csv ${row.get(seriesId)}`,
        );
        const mergedPoint = mergedStudy.series[seriesId]?.points.find((p) => p.t === t);
        assert.ok(mergedPoint, `merged series point missing: ${label}`);
        assert.ok(sameValue(mergedPoint.v, row.get(seriesId) ?? ''), `merged ${label} vs csv`);
      }
      // 蜡烛逐值（数值按 1e-9 容差比较：数据库 DECIMAL 列会规整小数位，字符串尾零可能不同）
      const candle = state.candles.find((c) => c.openTime === t);
      assert.ok(candle, `candle missing at ${t}`);
      for (const field of ['open', 'high', 'low', 'close', 'volume'] as const) {
        assert.ok(
          sameValue(candle[field], row.get(field) ?? ''),
          `candle ${field}@${t}: ${candle[field]} vs csv ${row.get(field)}`,
        );
      }
      // 事件： kinds 集合一致；同根 order 0..n-1
      const csvKinds = (row.get('events') ?? '')
        .split(';')
        .filter((s) => s !== '')
        .sort();
      for (const side of [mergedStudy, freshStudy]) {
        const at = Object.values(side.events).filter((e) => e.anchorTime === t);
        assert.deepEqual(
          at.map((e) => e.kind).sort(),
          csvKinds,
          `event kinds at ${t}`,
        );
        const orders = at.map((e) => e.order).sort((a, b) => a - b);
        assert.deepEqual(orders, at.map((_, i) => i), `event orders 0..n-1 at ${t}`);
      }
    }
    assert.equal(checked, ref.windowRowCount, 'checked reference window rows');
  }
});
