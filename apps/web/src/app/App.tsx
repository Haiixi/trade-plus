import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AuthProvider, LoginPage, ProtectedRoute } from '../features/auth';
import { useAuth } from '../features/auth/AuthContext';
import { LanguageProvider } from '../shared/i18n';
import { AgentWidget } from '../features/agent/components/AgentWidget';
import { AccountPage } from '../features/auth/pages/AccountPage';
import { MarketAnalysisPage } from '../features/markets/pages/MarketAnalysisPage';
import { MarketOverviewPage } from '../features/markets/pages/MarketOverviewPage';
import { IndicatorsPage } from '../features/indicators/pages/IndicatorsPage';
import { StrategiesPage } from '../features/strategies/pages/StrategiesPage';
import { BooksPage } from '../features/books/pages/BooksPage';
import { PaperPage } from '../features/paper/pages/PaperPage';
import { TradesPage } from '../features/trades/pages/TradesPage';
import { PositionPage } from '../features/position/pages/PositionPage';
import { AlertsPage } from '../features/alerts/pages/AlertsPage';
import { lastMarket } from '../features/markets/recentInstruments';
import { WatchlistsPage } from '../features/watchlists/pages/WatchlistsPage';
import { TasksPage } from '../features/tasks/pages/TasksPage';

/** 全局 AI 悬浮窗挂在 App 层：跨路由保持对话状态，仅登录后显示。 */
function AgentWidgetGate() {
  const { user } = useAuth();
  if (!user) return null;
  return <AgentWidget />;
}

export default function App() {
  return (
    <LanguageProvider>
      <AuthProvider>
        <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<Navigate to="/login" replace />} />
          <Route
            path="/markets/:marketId"
            element={
              <ProtectedRoute>
                <MarketOverviewPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/markets/:marketId/:instrumentId"
            element={
              <ProtectedRoute>
                <MarketAnalysisPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/watchlists"
            element={
              <ProtectedRoute>
                <WatchlistsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/watchlists/:groupId"
            element={
              <ProtectedRoute>
                <WatchlistsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/indicators"
            element={
              <ProtectedRoute>
                <IndicatorsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/strategies"
            element={
              <ProtectedRoute>
                <StrategiesPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/books"
            element={
              <ProtectedRoute>
                <BooksPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/paper"
            element={
              <ProtectedRoute>
                <PaperPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/trades"
            element={
              <ProtectedRoute>
                <TradesPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/tasks"
            element={
              <ProtectedRoute>
                <TasksPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/agent"
            element={<Navigate to="/markets/cn-stock" replace />}
          />
          <Route
            path="/position"
            element={
              <ProtectedRoute>
                <PositionPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/alerts"
            element={
              <ProtectedRoute>
                <AlertsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/account"
            element={
              <ProtectedRoute>
                <AccountPage />
              </ProtectedRoute>
            }
          />
          <Route path="/" element={<Navigate to={`/markets/${lastMarket()}`} replace />} />
          <Route path="*" element={<Navigate to={`/markets/${lastMarket()}`} replace />} />
        </Routes>
        <AgentWidgetGate />
        </BrowserRouter>
      </AuthProvider>
    </LanguageProvider>
  );
}
