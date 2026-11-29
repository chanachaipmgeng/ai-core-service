import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { AuditPanel } from "./panels/AuditPanel";
import { FacePanel } from "./panels/FacePanel";
import { GatewayPanel } from "./panels/GatewayPanel";
import { MediaPanel } from "./panels/MediaPanel";
import { OverviewPanel } from "./panels/OverviewPanel";
import { PlaygroundPanel } from "./panels/PlaygroundPanel";
import { ProjectsPanel } from "./panels/ProjectsPanel";
import { RegistryPanel } from "./panels/RegistryPanel";
import { SettingsPanel } from "./panels/SettingsPanel";
import { TrainPanel } from "./panels/TrainPanel";
import { UsagePanel } from "./panels/UsagePanel";
import { VisionPanel } from "./panels/VisionPanel";
import { SettingsProvider } from "./state/SettingsContext";

export function App() {
  return (
    <SettingsProvider>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<OverviewPanel />} />
          <Route path="projects" element={<ProjectsPanel />} />
          <Route path="gateway" element={<GatewayPanel />} />
          <Route path="playground" element={<PlaygroundPanel />} />
          <Route path="face" element={<FacePanel />} />
          <Route path="vision" element={<VisionPanel />} />
          <Route path="train" element={<TrainPanel />} />
          <Route path="media" element={<MediaPanel />} />
          <Route path="registry" element={<RegistryPanel />} />
          <Route path="usage" element={<UsagePanel />} />
          <Route path="audit" element={<AuditPanel />} />
          <Route path="settings" element={<SettingsPanel />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </SettingsProvider>
  );
}
