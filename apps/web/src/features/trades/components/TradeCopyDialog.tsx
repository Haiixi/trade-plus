import { useState } from 'react';

import { apiErrorText } from '../../../shared/http/errors';
import { useI18n } from '../../../shared/i18n';
import { copyTradeTask } from '../api';
import type { CopyTradeTaskResult, TradeTaskView } from '../types';
import '../trades.css';

type Props = {
  task: TradeTaskView;
  onClose: () => void;
  /** 至少成功复制一个后通知父级刷新列表。 */
  onCopied: (count: number) => void;
};

const INTERVALS = ['1m', '5m', '15m', '1h', '4h', '1d', '1w', '1M', '1y'];

/** 把逗号 / 中文逗号 / 换行 / 空白分隔的标的拆成去重列表。 */
function parseInstruments(raw: string): string[] {
  const parts = raw.split(/[,，\n\r\s]+/).map((s) => s.trim()).filter(Boolean);
  return Array.from(new Set(parts));
}

/**
 * 复制交易（T11）：沿用源交易的账户 / 策略 / 执行方式 / 金额，复制到多个标的。
 * 目标与原交易不能同标的同周期；逐条执行，结果按标的展示。
 */
export function TradeCopyDialog({ task, onClose, onCopied }: Props) {
  const { lang, t } = useI18n();
  const [instrumentsRaw, setInstrumentsRaw] = useState('');
  const [interval, setInterval] = useState(task.interval || '1d');
  const [amount, setAmount] = useState(task.amount || '');
  const [namePrefix, setNamePrefix] = useState(task.name || '');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CopyTradeTaskResult | null>(null);

  async function submit() {
    const instrumentIds = parseInstruments(instrumentsRaw);
    if (instrumentIds.length === 0) {
      setError(t('trades_copy_instruments_required'));
      return;
    }
    setPending(true);
    setError(null);
    setResult(null);
    try {
      const res = await copyTradeTask(task.publicId, {
        instrumentIds,
        interval,
        amount: amount.trim() || undefined,
        namePrefix: namePrefix.trim() || undefined,
      });
      setResult(res);
      const ok = res.items.filter((item) => item.task != null).length;
      if (ok > 0) onCopied(ok);
    } catch (err) {
      setError(apiErrorText(err, lang));
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="modal-backdrop is-open" role="presentation" onClick={onClose}>
      <div
        className="modal"
        role="dialog"
        aria-labelledby="trade-copy-title"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="trade-copy-title">{t('trades_copy_title')}</h2>
        <p className="small muted">
          {t('trades_copy_hint')}
        </p>
        <div className="field">
          <label htmlFor="trade-copy-instruments">{t('trades_copy_instruments')}</label>
          <textarea
            id="trade-copy-instruments"
            className="input mono"
            rows={3}
            value={instrumentsRaw}
            placeholder="BINANCE:SWAP:ETH-USDT, BINANCE:SWAP:SOL-USDT"
            onChange={(e) => setInstrumentsRaw(e.target.value)}
          />
        </div>
        <div className="form-grid">
          <div className="field">
            <label htmlFor="trade-copy-interval">{t('trades_field_interval')}</label>
            <select
              id="trade-copy-interval"
              className="select"
              value={interval}
              onChange={(e) => setInterval(e.target.value)}
            >
              {INTERVALS.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="trade-copy-amount">{t('trades_field_amount')}</label>
            <input
              id="trade-copy-amount"
              className="input mono"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </div>
          <div className="field field-span-2">
            <label htmlFor="trade-copy-name">{t('trades_copy_name_prefix')}</label>
            <input
              id="trade-copy-name"
              className="input"
              value={namePrefix}
              maxLength={40}
              onChange={(e) => setNamePrefix(e.target.value)}
            />
          </div>
        </div>
        {error ? (
          <p className="field-error" role="alert">
            {error}
          </p>
        ) : null}
        {result ? (
          <ul className="small" style={{ margin: '8px 0', paddingLeft: 18 }}>
            {result.items.map((item) => (
              <li key={item.instrumentId} className={item.task ? 'success' : 'field-error'}>
                {item.instrumentId}：
                {item.task
                  ? t('trades_copy_item_ok')
                  : item.errorZh || t('trades_copy_item_failed')}
              </li>
            ))}
          </ul>
        ) : null}
        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={pending}>
            {result ? t('close') : t('cancel')}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={pending}
            onClick={() => void submit()}
          >
            {pending ? t('trades_submitting') : t('trades_copy_confirm')}
          </button>
        </div>
      </div>
    </div>
  );
}
