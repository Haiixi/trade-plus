import { Component, type ErrorInfo, type ReactNode } from 'react';
import { useI18n } from '../../../shared/i18n';

type BoundaryInnerProps = {
  children: ReactNode;
  resetKey?: string;
  title: string;
  desc: string;
  retryLabel: string;
};

type BoundaryState = {
  hasError: boolean;
  errorMessage: string;
  retryCount: number;
};

class ChartErrorBoundaryInner extends Component<BoundaryInnerProps, BoundaryState> {
  state: BoundaryState = {
    hasError: false,
    errorMessage: '',
    retryCount: 0,
  };

  static getDerivedStateFromError(error: Error): Partial<BoundaryState> {
    return {
      hasError: true,
      errorMessage: error?.message || String(error),
    };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('[ChartErrorBoundary] CandleChart render error:', error, info.componentStack);
  }

  componentDidUpdate(prevProps: BoundaryInnerProps) {
    if (this.state.hasError && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false, errorMessage: '' });
    }
  }

  private handleRetry = () => {
    this.setState((prev) => ({
      hasError: false,
      errorMessage: '',
      retryCount: prev.retryCount + 1,
    }));
  };

  render() {
    if (this.state.hasError) {
      return (
        <div
          className="panel panel-flat chart-error-fallback"
          role="alert"
          data-testid="chart-error-boundary"
        >
          <div className="chart-error-fallback-body">
            <strong>{this.props.title}</strong>
            <p className="small muted" style={{ margin: '6px 0 0' }}>
              {this.props.desc}
            </p>
            {this.state.errorMessage ? (
              <p className="small mono muted" style={{ margin: '6px 0 0' }}>
                {this.state.errorMessage}
              </p>
            ) : null}
          </div>
          <button
            type="button"
            className="btn btn-sm btn-primary"
            data-testid="chart-error-retry"
            onClick={this.handleRetry}
          >
            {this.props.retryLabel}
          </button>
        </div>
      );
    }
    return <div key={this.state.retryCount}>{this.props.children}</div>;
  }
}

export function ChartErrorBoundary({
  children,
  resetKey,
}: {
  children: ReactNode;
  resetKey?: string;
}) {
  const { t } = useI18n();
  return (
    <ChartErrorBoundaryInner
      resetKey={resetKey}
      title={t('chart_error_title')}
      desc={t('chart_error_desc')}
      retryLabel={t('chart_error_retry')}
    >
      {children}
    </ChartErrorBoundaryInner>
  );
}
