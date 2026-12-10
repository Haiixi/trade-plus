import { useState } from 'react';
import { useI18n } from '../../../shared/i18n';
import type { AccountOptions } from '../types';

/**
 * 「平台出口 IP」展示与一键复制（需求 §3.7 / 任务 A）：
 * - egressIps 为空时提示联系管理员，不给空的复制按钮；
 * - 复制成功短暂显示「已复制」，失败时静默（IP 本身就在旁边可见、可手动复制）。
 */
export function EgressIps({ options }: { options: AccountOptions }) {
  const { t } = useI18n();
  const [copied, setCopied] = useState(false);

  const ips = options.egressIps.filter((ip) => ip.trim().length > 0);

  async function copyAll() {
    try {
      await navigator.clipboard.writeText(ips.join(','));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      /* 剪贴板不可用（非安全上下文等）：IP 已在界面上可见，忽略 */
    }
  }

  return (
    <div className="acct-section">
      <p className="acct-section-title">{t('accounts_egress_title')}</p>
      {ips.length === 0 ? (
        <p className="small muted" style={{ margin: 0 }}>
          {t('accounts_egress_empty')}
        </p>
      ) : (
        <>
          <p className="small muted" style={{ margin: 0 }}>
            {t('accounts_egress_hint')}
          </p>
          <div className="acct-ip-row">
            {ips.map((ip) => (
              <span key={ip} className="acct-ip-chip">
                {ip}
              </span>
            ))}
            <button type="button" className="btn btn-sm" onClick={() => void copyAll()}>
              {copied ? t('copied') : t('copy')}
            </button>
          </div>
        </>
      )}
    </div>
  );
}
