import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import {
  checkForUpdate,
  installUpdate as installUpdateCommand,
  type UpdateProgress,
} from "../lib/updater";

export type AppUpdatePhase =
  | "idle"
  | "checking"
  | "up_to_date"
  | "available"
  | "downloading"
  | "verifying"
  | "installing"
  | "error"
  | "unavailable";

export interface AppUpdateState {
  phase: AppUpdatePhase;
  currentVersion: string | null;
  version: string | null;
  date: string | null;
  notes: string | null;
  message: string | null;
  progress: UpdateProgress | null;
  dialogOpen: boolean;
  manualCheck: boolean;
}

export interface AppUpdateContextValue {
  state: AppUpdateState;
  checkForUpdates: (manual?: boolean) => Promise<void>;
  installUpdate: () => Promise<void>;
  dismissDialog: () => void;
}

const INITIAL_STATE: AppUpdateState = {
  phase: "idle",
  currentVersion: null,
  version: null,
  date: null,
  notes: null,
  message: null,
  progress: null,
  dialogOpen: false,
  manualCheck: false,
};

const AppUpdateContext = createContext<AppUpdateContextValue | null>(null);

function errorMessage(error: unknown): string {
  if (error instanceof Error) {
    return error.message;
  }
  if (typeof error === "string") {
    return error;
  }
  return "The update could not be completed.";
}

/**
 * Owns the app-update state shared by the launch prompt, the update dialog,
 * and the Settings panel. One launch check runs on mount; the Rust shell
 * throttles it to once per 24 hours and manual checks always run.
 */
export function AppUpdateProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AppUpdateState>(INITIAL_STATE);
  const stateRef = useRef(state);
  stateRef.current = state;
  const busyRef = useRef(false);
  const launchCheckedRef = useRef(false);

  const checkForUpdates = useCallback(async (manual = true) => {
    if (busyRef.current) {
      return;
    }
    busyRef.current = true;
    setState((previous) => ({
      ...previous,
      phase: "checking",
      message: null,
      manualCheck: manual,
    }));
    try {
      const result = await checkForUpdate(manual);
      if (result.status === "available") {
        setState({
          phase: "available",
          currentVersion: result.currentVersion,
          version: result.version,
          date: result.date,
          notes: result.notes,
          message: null,
          progress: null,
          dialogOpen: true,
          manualCheck: manual,
        });
      } else if (result.status === "upToDate") {
        setState((previous) => ({
          ...previous,
          phase: "up_to_date",
          currentVersion: result.currentVersion,
          version: null,
          date: null,
          notes: null,
          progress: null,
          message: "WNDownloader is up to date.",
          dialogOpen: false,
        }));
      } else if (result.status === "throttled") {
        setState((previous) => ({
          ...previous,
          phase: previous.phase === "available" ? previous.phase : "idle",
          currentVersion: result.currentVersion,
        }));
      } else {
        setState((previous) => ({
          ...previous,
          phase: "unavailable",
          currentVersion: result.currentVersion,
          message: result.message,
        }));
      }
    } catch (error) {
      if (manual) {
        setState((previous) => ({
          ...previous,
          phase: "error",
          message: errorMessage(error),
        }));
      } else {
        // Launch checks stay silent (offline launches, browser preview).
        setState((previous) => ({ ...previous, phase: "idle", message: null }));
      }
    } finally {
      busyRef.current = false;
    }
  }, []);

  const installUpdate = useCallback(async () => {
    const version = stateRef.current.version;
    if (!version || busyRef.current) {
      return;
    }
    busyRef.current = true;
    setState((previous) => ({
      ...previous,
      phase: "downloading",
      message: null,
      dialogOpen: true,
      progress: { phase: "downloading", downloaded: 0, total: null },
    }));
    try {
      await installUpdateCommand(version, (progress) => {
        setState((previous) => ({
          ...previous,
          phase:
            progress.phase === "downloading"
              ? "downloading"
              : progress.phase === "verifying"
                ? "verifying"
                : "installing",
          progress,
        }));
      });
      setState((previous) => ({ ...previous, phase: "installing" }));
    } catch (error) {
      setState((previous) => ({
        ...previous,
        phase: "error",
        message: errorMessage(error),
      }));
    } finally {
      busyRef.current = false;
    }
  }, []);

  const dismissDialog = useCallback(() => {
    setState((previous) => ({ ...previous, dialogOpen: false }));
  }, []);

  useEffect(() => {
    if (launchCheckedRef.current) {
      return;
    }
    launchCheckedRef.current = true;
    void checkForUpdates(false);
  }, [checkForUpdates]);

  const value = useMemo<AppUpdateContextValue>(
    () => ({ state, checkForUpdates, installUpdate, dismissDialog }),
    [state, checkForUpdates, installUpdate, dismissDialog],
  );

  return (
    <AppUpdateContext.Provider value={value}>
      {children}
    </AppUpdateContext.Provider>
  );
}

export function useAppUpdate(): AppUpdateContextValue {
  const value = useContext(AppUpdateContext);
  if (!value) {
    throw new Error("useAppUpdate must be used inside AppUpdateProvider");
  }
  return value;
}
