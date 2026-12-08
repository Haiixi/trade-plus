import { useI18n } from '../../../shared/i18n';

/**
 * 「策略仓位」浮窗开关按钮（需求 §16.1）：工具栏与全屏头各渲染一个，点击切换
 * 页面级唯一浮窗（开着 → 关闭，关着 → 打开）。外观沿用既有 picker 按钮风格。
 */
export function PositionZoneToggle({
  summary,
  open,
  windowId,
  onToggle,
}: {
  /** 摘要文案：如「LONG · 盈亏比 2.50」；未生成显示「无」。 */
  summary: string;
  open: boolean;
  /** 关联浮窗的 DOM id（aria-controls）。 */
  windowId: string;
  onToggle: () => void;
}) {
  const { t } = useI18n();
  return (
    <button
      type="button"
      className="btn btn-sm picker-toggle"
      aria-haspopup="dialog"
      aria-expanded={open}
      aria-controls={windowId}
      data-testid="position-zone-toggle"
      onClick={onToggle}
    >
      <span className="muted">{t('pane_position')}</span>
      <span>{summary}</span>
      <span aria-hidden="true">▾</span>
    </button>
  );
}
