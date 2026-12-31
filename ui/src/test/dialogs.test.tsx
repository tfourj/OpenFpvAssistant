import { act, render, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";
import { App } from "../App";
import { files, openFiles } from "../state/files";
import { checkRelease } from "../state/release";
import { serve, settings } from "./app";

const openDialogs = () => [...document.querySelectorAll("dialog[open]")].map(dialog => dialog.id);

test("a new version is only told about once no other dialog is open", async () => {
  serve({ "GET assistant": { ready: false }, "GET settings": settings, "GET release": { version: "v9.0.0" } });
  render(<App />);
  await act(async () => {
    openFiles();
    checkRelease();
    await new Promise(done => setTimeout(done, 50));
  });
  expect(openDialogs()).toEqual(["files"]);
  act(() => files.set({ open: false }));
  await waitFor(() => expect(openDialogs()).toEqual(["release"]), { timeout: 2000 });
});
