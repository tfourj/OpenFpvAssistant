import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { SignInDialog } from "../dialogs/SignInDialog";
import { account, openSignIn } from "../state/account";
import { serve } from "./app";

const signedIn = { source: "app", available: ["app"], names: { app: "pi•••@example.com" } };

async function submit() {
  await userEvent.type(screen.getByLabelText("Email"), "pilot@example.com");
  await userEvent.type(screen.getByLabelText("Password"), "hunter2");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

test("the password stays while signing in and is gone once the dialog is closed", async () => {
  let answer = (_: unknown) => {};
  serve({ "POST account/sign-in": () => new Promise(resolve => { answer = resolve; }) });
  const then = vi.fn();
  render(<SignInDialog />);
  act(() => openSignIn(then));
  await submit();
  expect(screen.getByLabelText<HTMLInputElement>("Password").value).toBe("hunter2");
  await act(async () => answer(new Error("wrong password")));
  expect(await screen.findByText("wrong password")).toBeTruthy();
  expect(screen.getByLabelText<HTMLInputElement>("Password").value).toBe("hunter2");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
  await act(async () => answer(signedIn));
  await waitFor(() => expect(then).toHaveBeenCalled());
  expect(account.get().source).toBe("app");
  expect(screen.queryByLabelText("Password")).toBeNull();
});

test("a captcha is only accepted from DJI's page", async () => {
  const bodies: Record<string, string>[] = [];
  serve({
    "POST account/sign-in": (body: string) => {
      bodies.push(JSON.parse(body));
      return bodies.length === 1 ? { captcha: "site-key" } : signedIn;
    },
  });
  render(<SignInDialog />);
  act(() => openSignIn());
  await submit();
  const frame = await screen.findByTitle<HTMLIFrameElement>("Captcha");
  const send = (origin: string, data: string) => fireEvent(window, new MessageEvent("message", {
    origin, source: frame.contentWindow, data: { type: "RESULT", ok: true, data },
  }));
  send("https://evil.example", "wrong");
  send("https://account.djicdn.com", "solved");
  await waitFor(() => expect(account.get().source).toBe("app"));
  expect(bodies.map(body => body.captcha)).toEqual([undefined, "solved"]);
  expect(bodies[1].password).toBe("hunter2");
});
