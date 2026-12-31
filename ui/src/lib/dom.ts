import { pause } from "./format";

export const hasOpenDialog = () => document.querySelector("dialog[open]") !== null;

/** Waits until no dialog is open, so another one does not cover it. */
export async function dialogsClosed() {
  // One that was just asked for is only on the page a moment later.
  for (await pause(0); hasOpenDialog(); await pause(1000));
}

/** Put on a button that gets the focus once it is shown, also when its dialog is opened again. */
export const focusFirst = {
  "data-focus": true,
  ref: (element: HTMLElement | null) => element?.focus(),
};

export const focusSoon = (id: string) => { setTimeout(() => document.getElementById(id)?.focus()); };
