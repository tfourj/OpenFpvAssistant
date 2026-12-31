import { useSyncExternalStore } from "react";

export interface Store<T> {
  get: () => T;
  set: (change: Partial<T>) => void;
  use: () => T;
}

const resets: (() => void)[] = [];

/** Holds state that several parts of the page share, also outside of React. */
export function createStore<T extends object>(initial: T): Store<T> {
  let state = initial;
  const listeners = new Set<() => void>();
  const get = () => state;
  const set = (change: Partial<T>) => {
    state = { ...state, ...change };
    listeners.forEach(listener => listener());
  };
  const subscribe = (listener: () => void) => {
    listeners.add(listener);
    return () => { listeners.delete(listener); };
  };
  resets.push(() => set(initial));
  return { get, set, use: () => useSyncExternalStore(subscribe, get) };
}

/** Puts every store back to how it started, for tests. */
export const resetStores = () => resets.forEach(reset => reset());
