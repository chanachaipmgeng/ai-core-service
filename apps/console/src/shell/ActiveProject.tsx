import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState,
  type Dispatch,
  type ReactNode,
  type SetStateAction,
} from "react";
import { fillPanelProject } from "./panelProject";

type ActiveProjectValue = { projectId: string };

const ActiveProjectContext = createContext<ActiveProjectValue | null>(null);

/** The shell's selected project. Panels read it and copy it into their own field. */
export function ActiveProjectProvider({ projectId, children }: { projectId: string; children: ReactNode }) {
  const value = useMemo(() => ({ projectId }), [projectId]);
  return <ActiveProjectContext.Provider value={value}>{children}</ActiveProjectContext.Provider>;
}

export function useActiveProjectId(): string {
  return useContext(ActiveProjectContext)?.projectId ?? "";
}

/** Local project field that follows the shell selection. */
export function usePanelProject(fallback = ""): [string, Dispatch<SetStateAction<string>>] {
  const shellId = useActiveProjectId();
  const [value, setValue] = useState(() => fillPanelProject(shellId, fallback));

  useEffect(() => {
    setValue((current) => fillPanelProject(shellId, current));
  }, [shellId]);

  return [value, setValue];
}
