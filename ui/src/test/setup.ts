import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";
import { resetStores } from "../lib/store";

// The test page has dialogs, but may not open them.
const dialog = HTMLDialogElement.prototype;
dialog.showModal ??= function (this: HTMLDialogElement) { this.open = true; };
dialog.close ??= function (this: HTMLDialogElement) {
  this.open = false;
  this.dispatchEvent(new Event("close"));
};

afterEach(() => {
  cleanup();
  resetStores();
  vi.unstubAllGlobals();
});
