import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./hooks/useAuth";
import { CrmPipeline } from "./pages/CrmPipeline";
import { Inbox } from "./pages/Inbox";
import { LeadDetail } from "./pages/LeadDetail";
import { Login } from "./pages/Login";
import { MissionForm } from "./pages/MissionForm";
import { Outreach } from "./pages/Outreach";
import { Register } from "./pages/Register";
import { ResultsDashboard } from "./pages/ResultsDashboard";
import { Settings } from "./pages/Settings";

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  if (loading) return null;
  if (!user) return <Navigate to="/login" replace />;
  return <>{children}</>;
}

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route
        path="/"
        element={
          <ProtectedRoute>
            <MissionForm />
          </ProtectedRoute>
        }
      />
      <Route
        path="/results/:missionRunId"
        element={
          <ProtectedRoute>
            <ResultsDashboard />
          </ProtectedRoute>
        }
      />
      <Route
        path="/leads/:leadId"
        element={
          <ProtectedRoute>
            <LeadDetail />
          </ProtectedRoute>
        }
      />
      <Route
        path="/pipeline"
        element={
          <ProtectedRoute>
            <CrmPipeline />
          </ProtectedRoute>
        }
      />
      <Route
        path="/outreach"
        element={
          <ProtectedRoute>
            <Outreach />
          </ProtectedRoute>
        }
      />
      <Route
        path="/inbox"
        element={
          <ProtectedRoute>
            <Inbox />
          </ProtectedRoute>
        }
      />
      <Route
        path="/settings"
        element={
          <ProtectedRoute>
            <Settings />
          </ProtectedRoute>
        }
      />
    </Routes>
  );
}
