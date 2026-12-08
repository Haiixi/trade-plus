import { useCallback, useEffect, useState } from 'react';
import { ApiError } from '../../../shared/http';
import { apiErrorText } from '../../../shared/http/errors';
import { ASSET_CLASS_OPTION_LABELS, enumLabel } from '../../../shared/enumLabels';
import { useI18n } from '../../../shared/i18n';
import { fetchInstruments } from '../../markets/api';
import type { AssetClass, Instrument } from '../../markets/types';

type ScreeningPanelProps = {
  onPick: (instrument: Instrument) => void;
};

export function ScreeningPanel({ onPick }: ScreeningPanelProps) {
  const { lang } = useI18n();
  const [assetClass, setAssetClass] = useState<AssetClass>('CN_STOCK');
  const [q, setQ] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  const [items, setItems] = useState<Instrument[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => setDebouncedQ(q.trim()), 300);
    return () => window.clearTimeout(t);
  }, [q]);

  useEffect(() => {
    setQ('');
    setDebouncedQ('');
  }, [assetClass]);

  const search = useCallback(async (queryOverride?: string) => {
    const effectiveQ = typeof queryOverride === 'string' ? queryOverride : debouncedQ;
    setLoading(true);
    setError(null);
    try {
      const res = await fetchInstruments({
        assetClass,
        q: effectiveQ || undefined,
        page: 0,
        size: 50,
      });
      setItems(res.items);
      setTotal(res.total);
    } catch (err) {
      if (err instanceof ApiError) setError(apiErrorText(err, lang));
      else setError('搜索标的失败');
      setItems([]);
      setTotal(0);
    } finally {
      setLoading(false);
    }
  }, [assetClass, debouncedQ, lang]);

  useEffect(() => {
    void search();
  }, [search]);

  return (
    <div className="tab-panel is-active">
      <p className="small muted" style={{ marginBottom: 12 }}>
        搜索标的并选择，将预填资产类别进入新建策略库。标的挂载请到模拟盘「策略订阅」。
      </p>

      <div className="toolbar" style={{ marginBottom: 12 }}>
        <div className="toolbar-group">
          <select
            className="select"
            style={{ width: 'min(140px, 100%)' }}
            value={assetClass}
            onChange={(e) => setAssetClass(e.target.value as AssetClass)}
            aria-label="资产类别"
          >
            <option value="CN_STOCK">{enumLabel(ASSET_CLASS_OPTION_LABELS, 'CN_STOCK', lang)}</option>
            <option value="CRYPTO">{enumLabel(ASSET_CLASS_OPTION_LABELS, 'CRYPTO', lang)}</option>
          </select>
          <input
            className="input"
            style={{ width: 'min(280px, 100%)' }}
            placeholder="搜索代码、名称或交易对"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <button
            type="button"
            className="btn"
            disabled={loading}
            onClick={() => void search(q.trim())}
          >
            搜索
          </button>
        </div>
        <span className="small muted">{loading ? '加载中…' : `${total} 个结果`}</span>
      </div>

      {error && (
        <p className="muted" role="alert" style={{ marginBottom: 12 }}>
          {error}
        </p>
      )}

      <div className="strategy-list">
        {!loading && items.length === 0 && (
          <p className="small muted" style={{ padding: 12 }}>
            无匹配标的。尝试更换关键词或资产类别。
          </p>
        )}
        {items.map((inst) => (
          <button
            key={inst.instrumentId}
            type="button"
            className="strategy-item"
            onClick={() => onPick(inst)}
          >
            <strong>{inst.symbol}</strong>
            <span>{inst.name}</span>
            <span className="small mono muted">{inst.instrumentId}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
