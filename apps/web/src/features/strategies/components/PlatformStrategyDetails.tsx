import type { ChartParamSpec } from '../../markets/chartStudiesApi';
import { useI18n } from '../../../shared/i18n';
import { platformStrategyDetailFor } from '../platformStrategyDetails';
import type { StrategyDetail, StrategySummary } from '../types';

type Props = {
  summary: StrategySummary;
  detail: StrategyDetail | null;
  loading: boolean;
};

function formatParamRange(param: ChartParamSpec, lang: 'zh' | 'en'): string {
  if (param.min == null || param.max == null) return '—';
  const step = param.step != null ? (lang === 'zh' ? `，步长 ${param.step}` : `, step ${param.step}`) : '';
  return `${param.min} – ${param.max}${step}`;
}

export function PlatformStrategyDetails({ summary, detail, loading }: Props) {
  const { t, lang } = useI18n();
  const copy = platformStrategyDetailFor(summary.builtinKey);
  const current = detail ?? summary;
  const params = detail?.params ?? [];
  const L = (zh: string, en: string) => (lang === 'zh' ? zh : en);
  const executionMode = detail ? detail.execution?.mode ?? '—' : loading ? '…' : '—';
  const subscriptionCount = detail ? String(detail.subscriptions?.length ?? 0) : loading ? '…' : '—';
  const groupText = summary.strategyGroup
    ? `${summary.strategyGroup}${summary.timeframeRole ? ` · ${summary.timeframeRole}` : ''}`
    : L('独立（不进入策略组）', 'Independent (not in a strategy group)');
  const isSlotTemplate =
    summary.timeframeRole === 'MTF' ||
    summary.timeframeRole === 'HTF' ||
    summary.builtinKey === 'TREND_SMC_MTF' ||
    summary.builtinKey === 'TREND_SMC_HTF';
  const usesAutoHtf = (summary.builtinKey ?? '').startsWith('TREND_SMC');
  const intervalFact = usesAutoHtf
    ? isSlotTemplate
      ? {
          label: L('模板默认周期', 'Template default interval'),
          value: summary.interval
            ? `${summary.interval} · ${L('仅槽位模板默认值，实际随交易/订阅', 'slot template default only; actual interval follows trade/subscription')}`
            : L('仅槽位模板，实际随交易/订阅', 'slot template only; actual interval follows trade/subscription'),
        }
      : {
          label: L('执行周期', 'Execution interval'),
          value: L('由交易/订阅选择（非固定）', 'Chosen by trade/subscription (not fixed)'),
        }
    : {
        label: L('周期', 'Interval'),
        value: summary.interval ?? L('未固定（按订阅/回测周期）', 'Not fixed (subscription/backtest)'),
      };

  const facts: { label: string; value: string }[] = [
    {
      label: L('定位', 'Role / Purpose'),
      value: copy?.category[lang] ?? L('平台内置策略', 'Platform built-in strategy'),
    },
    { label: L('策略角色', 'Strategy Role'), value: current.strategyRole ?? '—' },
    intervalFact,
    { label: L('策略组 / 周期角色', 'Group / Timeframe'), value: groupText },
    { label: L('执行配置', 'Execution'), value: executionMode },
    { label: L('订阅数', 'Subscriptions'), value: subscriptionCount },
    { label: L('内置键', 'Builtin key'), value: summary.builtinKey ?? '—' },
  ];

  return (
    <div data-testid="platform-strategy-details" style={{ padding: '0 16px 12px' }}>
      <p className="small muted" style={{ margin: '0 0 10px' }} data-testid="platform-strategy-summary">
        {copy?.summary[lang] ??
          L(
            '平台内置策略，只读展示；参数与源码来自后端平台库。',
            'Platform built-in strategy. Read-only; parameters and source come from the backend platform library.',
          )}
      </p>

      {usesAutoHtf ? (
        <div className="platform-htf-note small" data-testid="platform-htf-note">
          {L(
            '实际执行周期在新建交易/订阅时选择；策略内 HTF 按执行周期自动换算：1m→5m、5m→15m、15m→1h、1h→4h、4h→1d、1d→1w。例如选择 5m 执行时 HTF 为 15m，不会固定成 4h。',
            'The execution interval is chosen when creating a trade or subscription. HTF is derived from it: 1m→5m, 5m→15m, 15m→1h, 1h→4h, 4h→1d, 1d→1w. A 5m trade uses 15m HTF, not a fixed 4h.',
          )}
        </div>
      ) : null}

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))',
          gap: '8px 12px',
          marginBottom: 12,
        }}
        data-testid="platform-strategy-facts"
      >
        {facts.map((fact) => (
          <div key={fact.label}>
            <div className="small muted">{fact.label}</div>
            <div className="small" style={{ fontWeight: 600, wordBreak: 'break-word' }}>
              {fact.value}
            </div>
          </div>
        ))}
      </div>

      {copy ? (
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))',
            gap: 12,
            marginBottom: 12,
          }}
        >
          <div>
            <div className="eyebrow">{L('规则要点', 'Rules')}</div>
            <ul className="small" style={{ margin: '4px 0 0', paddingLeft: 18 }}>
              {copy.rules.map((rule, index) => (
                <li key={index} style={{ marginBottom: 4 }}>
                  {rule[lang]}
                </li>
              ))}
            </ul>
          </div>
          <div>
            <div className="eyebrow">{L('出入场与风控', 'Entry / Stop / Target')}</div>
            <dl
              className="small"
              style={{
                margin: '4px 0 0',
                display: 'grid',
                gridTemplateColumns: '56px 1fr',
                gap: '4px 8px',
              }}
            >
              <dt className="muted">{L('入场', 'Entry')}</dt>
              <dd style={{ margin: 0 }}>{copy.entry[lang]}</dd>
              <dt className="muted">{L('止损', 'Stop')}</dt>
              <dd style={{ margin: 0 }}>{copy.stopLoss[lang]}</dd>
              <dt className="muted">{L('止盈', 'Target')}</dt>
              <dd style={{ margin: 0 }}>{copy.takeProfit[lang]}</dd>
            </dl>
          </div>
        </div>
      ) : null}

      {copy?.notes.length ? (
        <div style={{ marginBottom: 12 }} data-testid="platform-strategy-notes">
          <div className="eyebrow">{L('补充说明', 'Notes')}</div>
          <ul className="small" style={{ margin: '4px 0 0', paddingLeft: 18 }}>
            {copy.notes.map((note, index) => (
              <li key={index} style={{ marginBottom: 4 }}>
                {note[lang]}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <div data-testid="platform-strategy-param-details">
        <div className="eyebrow">{L('参数说明', 'Parameters')}</div>
        {loading && !detail ? (
          <p className="small muted" style={{ margin: '4px 0 0' }}>
            {t('loading_general')}
          </p>
        ) : params.length > 0 ? (
          <div style={{ overflowX: 'auto', marginTop: 4 }}>
            <table
              className="small"
              style={{ width: '100%', borderCollapse: 'collapse' }}
              data-testid="platform-strategy-param-table"
            >
              <thead>
                <tr>
                  <th align="left" style={{ padding: '4px 8px 4px 0', borderBottom: '1px solid var(--border-soft)' }}>
                    {L('参数', 'Parameter')}
                  </th>
                  <th align="left" style={{ padding: '4px 8px', borderBottom: '1px solid var(--border-soft)' }}>
                    {L('默认值', 'Default')}
                  </th>
                  <th align="left" style={{ padding: '4px 8px', borderBottom: '1px solid var(--border-soft)' }}>
                    {L('范围', 'Range')}
                  </th>
                  <th align="left" style={{ padding: '4px 0 4px 8px', borderBottom: '1px solid var(--border-soft)' }}>
                    {L('说明', 'Description')}
                  </th>
                </tr>
              </thead>
              <tbody>
                {params.map((param) => (
                  <tr key={param.key}>
                    <td style={{ padding: '4px 8px 4px 0', borderBottom: '1px solid var(--border-soft)', verticalAlign: 'top' }}>
                      <strong>{param.labels?.[lang] ?? param.key}</strong>
                      <div className="muted mono">{param.key}</div>
                    </td>
                    <td style={{ padding: '4px 8px', borderBottom: '1px solid var(--border-soft)', verticalAlign: 'top' }}>
                      {String(param.default)}
                    </td>
                    <td style={{ padding: '4px 8px', borderBottom: '1px solid var(--border-soft)', verticalAlign: 'top' }}>
                      {formatParamRange(param, lang)}
                    </td>
                    <td style={{ padding: '4px 0 4px 8px', borderBottom: '1px solid var(--border-soft)', verticalAlign: 'top' }}>
                      {param.tooltip?.[lang] ?? param.labels?.[lang] ?? param.key}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="small muted" style={{ margin: '4px 0 0' }}>
            {L(
              '该模板沿用脚本默认常量，未暴露可调参数；具体规则与固定阈值见上方说明。',
              'This template uses fixed script defaults and exposes no configurable parameters; see the details above.',
            )}
          </p>
        )}
      </div>
    </div>
  );
}
