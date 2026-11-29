import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { FacePanel } from "./panels/FacePanel";
import { GatewayPanel } from "./panels/GatewayPanel";
import { OverviewPanel } from "./panels/OverviewPanel";
import { PlaygroundPanel } from "./panels/PlaygroundPanel";
import { RegistryPanel } from "./panels/RegistryPanel";
import { SettingsPanel } from "./panels/SettingsPanel";
import { TrainPanel } from "./panels/TrainPanel";
import { VisionPanel } from "./panels/VisionPanel";
import { SettingsProvider } from "./state/SettingsContext";

export function App() {
  return (
    <SettingsProvider>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<OverviewPanel />} />
          <Route path="gateway" element={<GatewayPanel />} />
          <Route path="playground" element={<PlaygroundPanel />} />
          <Route path="face" element={<FacePanel />} />
          <Route path="vision" element={<VisionPanel />} />
          <Route path="train" element={<TrainPanel />} />
          <Route path="registry" element={<RegistryPanel />} />
          <Route path="settings" element={<SettingsPanel />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </SettingsProvider>
  );
}
