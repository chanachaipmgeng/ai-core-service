import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  defaultSettings,
  loadSettings,
  saveSettings,
  type ConsoleSettings,
} from "../services/settings";

type Ctx = {
  settings: ConsoleSettings;
  setSettings: (next: ConsoleSettings) => void;
  update: (patch: Partial<ConsoleSettings>) => void;
  reset: () => void;
};

const SettingsContext = createContext<Ctx | null>(null);

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [settings, setSettingsState] = useState<ConsoleSettings>(() => loadSettings());

  const setSettings = useCallback((next: ConsoleSettings) => {
    setSettingsState(next);
    saveSettings(next);
  }, []);

  const update = useCallback((patch: Partial<ConsoleSettings>) => {
    setSettingsState((prev) => {
      const next = {
        ...prev,
        ...patch,
        urls: { ...prev.urls, ...(patch.urls || {}) },
      };
      saveSettings(next);
      return next;
    });
  }, []);

  const reset = useCallback(() => {
    const next = defaultSettings();
    setSettingsState(next);
    saveSettings(next);
  }, []);

  const value = useMemo(
    () => ({ settings, setSettings, update, reset }),
    [settings, setSettings, update, reset],
  );
  return <SettingsContext.Provider value={value}>{children}</SettingsContext.Provider>;
}

export function useSettings(): Ctx {
  const ctx = useContext(SettingsContext);
  if (!ctx) throw new Error("useSettings outside provider");
  return ctx;
}
