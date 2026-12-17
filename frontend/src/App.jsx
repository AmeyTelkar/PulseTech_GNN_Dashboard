import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import { Toaster } from 'react-hot-toast';
import useAuthStore from './store/authStore';
import Sidebar from './components/layout/Sidebar';
import TopBar from './components/layout/TopBar';
import LoginPage from './pages/LoginPage';
import UploadHub from './pages/UploadHub';
import Demographics from './pages/Demographics';
import ADRAnalysis from './pages/ADRAnalysis';
import SignalDetection from './pages/SignalDetection';
import GNNNetworkView from './pages/GNNNetworkView';
import OutcomesSeverity from './pages/OutcomesSeverity';
import ReportBuilder from './pages/ReportBuilder';
import CleanedDatasets from './pages/CleanedDatasets';
import GnnCleanedRecords from './pages/GnnCleanedRecords';
import RawFiles from './pages/RawFiles';
import PulseTechCopilot from './components/PulseTechCopilot';

function ProtectedRoute({ children }) {
  const { isAuthenticated } = useAuthStore();
  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
  }
  return children;
}

function DashboardLayout({ children }) {
  return (
    <div className="flex flex-col h-screen overflow-hidden">
      <div className="flex flex-1 overflow-hidden">
        <Sidebar />
        <div className="flex-1 flex flex-col overflow-hidden">
          <TopBar />
          <main className="flex-1 overflow-y-auto p-6 bg-surface-dark">
            <div className="max-w-[1600px] mx-auto">
              {children}
            </div>
          </main>
          <div className="h-7 bg-surface-card/50 border-t border-surface-border flex items-center justify-between px-4">
            <p className="text-[10px] text-gray-500 tracking-wide select-none">
              &copy; 2026 PulseTech (ANC-031) &middot; Indian Copyright Reg. SW-2026024546 (SW-26162/2026-CO) &middot; MIT Vishwaprayag University
            </p>
            <p className="text-[10px] text-gray-600 tracking-wide select-none font-mono">
              MIT (Code) &middot; CC BY 4.0 (Data) &middot; Verify: copyright.gov.in
            </p>
          </div>
        </div>
      </div>
      <PulseTechCopilot />
    </div>
  );
}

function App() {
  const { isAuthenticated } = useAuthStore();

  return (
    <Router>
      <Routes>
        <Route
          path="/login"
          element={isAuthenticated ? <Navigate to="/upload" replace /> : <LoginPage />}
        />
        <Route path="/" element={<ProtectedRoute><DashboardLayout><UploadHub /></DashboardLayout></ProtectedRoute>} />
        <Route path="/upload" element={<ProtectedRoute><DashboardLayout><UploadHub /></DashboardLayout></ProtectedRoute>} />
        <Route path="/demographics" element={<ProtectedRoute><DashboardLayout><Demographics /></DashboardLayout></ProtectedRoute>} />
        <Route path="/adr-analysis" element={<ProtectedRoute><DashboardLayout><ADRAnalysis /></DashboardLayout></ProtectedRoute>} />
        <Route path="/signals" element={<ProtectedRoute><DashboardLayout><SignalDetection /></DashboardLayout></ProtectedRoute>} />
        <Route path="/gnn" element={<ProtectedRoute><DashboardLayout><GNNNetworkView /></DashboardLayout></ProtectedRoute>} />
        <Route path="/outcomes" element={<ProtectedRoute><DashboardLayout><OutcomesSeverity /></DashboardLayout></ProtectedRoute>} />
        <Route path="/reports" element={<ProtectedRoute><DashboardLayout><ReportBuilder /></DashboardLayout></ProtectedRoute>} />
        <Route path="/cleaned-datasets" element={<ProtectedRoute><DashboardLayout><CleanedDatasets /></DashboardLayout></ProtectedRoute>} />
        <Route path="/gnn-cleaned-records" element={<ProtectedRoute><DashboardLayout><GnnCleanedRecords /></DashboardLayout></ProtectedRoute>} />
        <Route path="/raw-files" element={<ProtectedRoute><DashboardLayout><RawFiles /></DashboardLayout></ProtectedRoute>} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>

      <Toaster
        position="top-right"
        toastOptions={{
          style: {
            background: '#1a1a2e',
            color: '#e5e7eb',
            border: '1px solid #2d2d4a',
          },
          success: { iconTheme: { primary: '#10b981', secondary: '#1a1a2e' } },
          error: { iconTheme: { primary: '#ef4444', secondary: '#1a1a2e' } },
        }}
      />
    </Router>
  );
}

export default App;
