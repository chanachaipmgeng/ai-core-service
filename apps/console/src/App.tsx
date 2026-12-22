import { Navigate, Route, Routes } from "react-router-dom";
import { AdaptersPanel } from "./panels/AdaptersPanel";
import { AuditPanel } from "./panels/AuditPanel";
import { FacePanel } from "./panels/FacePanel";
import { GatewayPanel } from "./panels/GatewayPanel";
import { GuardrailsPanel } from "./panels/GuardrailsPanel";
import { ImagesPanel } from "./panels/ImagesPanel";
import { JobsPanel } from "./panels/JobsPanel";
import { MediaPanel } from "./panels/MediaPanel";
import { OcrPanel } from "./panels/OcrPanel";
import { OverviewPanel } from "./panels/OverviewPanel";
import { PlaygroundPanel } from "./panels/PlaygroundPanel";
import { ProjectsPanel } from "./panels/ProjectsPanel";
import { RagPanel } from "./panels/RagPanel";
import { RegistryPanel } from "./panels/RegistryPanel";
import { SettingsPanel } from "./panels/SettingsPanel";
import { ProviderKeysPanel } from "./panels/ProviderKeysPanel";
import { StreamsPanel } from "./panels/StreamsPanel";
import { TrainPanel } from "./panels/TrainPanel";
import { UsagePanel } from "./panels/UsagePanel";
import { VisionPanel } from "./panels/VisionPanel";
import { OpsShell } from "./shell/OpsShell";
import { SettingsProvider } from "./state/SettingsContext";
import { ThemeProvider } from "./state/ThemeContext";

export function App() {
  return (
    <ThemeProvider>
      <SettingsProvider>
        <Routes>
          <Route element={<OpsShell />}>
            <Route index element={<OverviewPanel />} />
            <Route path="projects" element={<ProjectsPanel />} />
            <Route path="provider-keys" element={<ProviderKeysPanel />} />
            <Route path="gateway" element={<GatewayPanel />} />
            <Route path="playground" element={<PlaygroundPanel />} />
            <Route path="face" element={<FacePanel />} />
            <Route path="vision" element={<VisionPanel />} />
            <Route path="train" element={<TrainPanel />} />
            <Route path="media" element={<MediaPanel />} />
            <Route path="registry" element={<RegistryPanel />} />
            <Route path="jobs" element={<JobsPanel />} />
            <Route path="ocr" element={<OcrPanel />} />
            <Route path="images" element={<ImagesPanel />} />
            <Route path="rag" element={<RagPanel />} />
            <Route path="streams" element={<StreamsPanel />} />
            <Route path="guardrails" element={<GuardrailsPanel />} />
            <Route path="adapters" element={<AdaptersPanel />} />
            <Route path="usage" element={<UsagePanel />} />
            <Route path="audit" element={<AuditPanel />} />
            <Route path="settings" element={<SettingsPanel />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </SettingsProvider>
    </ThemeProvider>
  );
}
