import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AuthProvider, LoginPage, ProtectedRoute } from '../features/auth';
import { AccountPage } from '../features/auth/pages/AccountPage';
import { MarketAnalysisPage } from '../features/markets/pages/MarketAnalysisPage';
import { MarketOverviewPage } from '../features/markets/pages/MarketOverviewPage';
import { StrategiesPage } from '../features/strategies/pages/StrategiesPage';
import { BooksPage } from '../features/books/pages/BooksPage';
import { PaperPage } from '../features/paper/pages/PaperPage';
import { WatchlistsPage } from '../features/watchlists/pages/WatchlistsPage';
import { TasksPage } from '../features/tasks/pages/TasksPage';
import { AgentPage } from '../features/agent/pages/AgentPage';

export default function App() {
  return (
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
            path="/tasks"
            element={
              <ProtectedRoute>
                <TasksPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/agent"
            element={
              <ProtectedRoute>
                <AgentPage />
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
          <Route path="/" element={<Navigate to="/markets/cn-stock" replace />} />
          <Route path="*" element={<Navigate to="/markets/cn-stock" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}
