import { useState } from "react";
import { Problem, Spinner } from "../components/common";
import { Dialog } from "../components/Dialog";
import { focusFirst } from "../lib/dom";
import type { LinuxAccess } from "../lib/types";
import { access, allowAccess, closeAccess } from "../state/access";

function Manual({ command }: { command: string }) {
  const [label, setLabel] = useState("Copy command");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(command);
      setLabel("Copied");
    } catch { setLabel("Could not copy"); }
    setTimeout(() => setLabel("Copy command"), 1500);
  };
  return (
    <>
      <p>Run this in a terminal, then reconnect the device:</p>
      <code className="command">{command}</code>
      <button {...focusFirst} onClick={copy}>{label}</button>
      <button onClick={() => access.set({ step: "ask", error: null })}>Back</button>
    </>
  );
}

function Ask() {
  const { busy, error } = access.use();
  return (
    <>
      <p>
        Linux does not let this app open DJI devices yet. Allow adds a udev rule for them, and the system may ask for
        your password.
      </p>
      <Problem text={error} />
      <button {...focusFirst} className="main" disabled={busy} onClick={allowAccess}>{busy && <Spinner />}Allow</button>
      <button disabled={busy} onClick={() => access.set({ step: "manual" })}>Do it manually</button>
      <button disabled={busy} onClick={closeAccess}>Not now</button>
    </>
  );
}

function body(step: "ask" | "manual" | "reconnect", current: LinuxAccess | null) {
  if (step === "reconnect") return <p>Reconnect the device.</p>;
  return step === "manual" ? <Manual command={current?.command ?? ""} /> : <Ask />;
}

export function AccessDialog() {
  const { open, step, current } = access.use();
  return (
    <Dialog id="access" open={open} onClose={closeAccess} title="Allow USB access?">
      <div id="access-body" className="steps" aria-live="polite">{body(step, current)}</div>
    </Dialog>
  );
}
