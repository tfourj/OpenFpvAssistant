import { useCallback, useEffect, useState } from "react";
import { messageOf } from "../lib/api";

type Reload = () => Promise<void>;

/** The parts of the settings page that are shown, by name. */
const sections = new Map<string, Reload>();

/** Loads one part of the settings page. What it showed stays until the new values are there. */
export function useSection<T>(name: string, load: () => Promise<T>) {
  const [state, setState] = useState<{ value?: T; error?: string }>({});
  const run = useCallback(async (action: () => Promise<T>) => {
    try { setState({ value: await action() }); }
    catch (error) { setState({ error: messageOf(error) }); }
  }, []);
  useEffect(() => {
    const reload = () => run(load);
    sections.set(name, reload);
    reload();
    return () => { sections.delete(name); };
  }, [name, load, run]);
  return { ...state, run };
}

/** Updates the status in the background if it is shown. */
export const refreshStatus = async () => { await sections.get("status")?.(); };

/** Loads everything on the settings page again if it is shown. */
export const showSettings = async () => { await Promise.all([...sections.values()].map(reload => reload())); };
