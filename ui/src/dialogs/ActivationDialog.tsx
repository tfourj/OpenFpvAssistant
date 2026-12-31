import { useState } from "react";
import { Details, Problem } from "../components/common";
import { Dialog } from "../components/Dialog";
import { nameOf } from "../lib/format";
import type { ActivationCheck } from "../lib/types";
import { account, nameOfAccount } from "../state/account";
import { activation, closeActivation, openActivation, signInToActivate, startActivation } from "../state/activation";

const Orb = ({ busy }: { busy: boolean }) => (
  <svg id="orb" className={busy ? "busy" : ""} viewBox="0 0 168 144" fill="#3b5f83" aria-hidden="true">
    <circle cx="84" cy="72" r="62" opacity=".25" /><circle cx="84" cy="72" r="44" opacity=".55" />
    <circle cx="84" cy="72" r="28" fill="#5d8bb8" />
    <g fill="#5d8bb8">
      <circle cx="14" cy="66" r="10" /><circle cx="122" cy="27" r="7" />
      <circle cx="110" cy="132" r="6" />
    </g>
  </svg>
);

function Confirm({ found }: { found: ActivationCheck }) {
  const accounts = account.use();
  const [started, setStarted] = useState(false);
  const start = () => {
    setStarted(true);
    startActivation(found);
  };
  return (
    <>
      <Details rows={[
        ["Serial number", `ends in ${found.serial_end}`],
        ["Firmware", found.package ?? "Not reported"],
        ["DJI account", nameOfAccount(accounts, found.source)],
      ]} />
      {!found.tried && <p>Nobody has tried an activation with this app on this device yet.</p>}
      <p>
        This sends the serial number, firmware version and your user ID to DJI and links the device to this account.
        It probably cannot be undone.
      </p>
      <button className="main" disabled={started} onClick={start}>Start Activation</button>
    </>
  );
}

function Body() {
  const { device, step } = activation.use();
  switch (step.kind) {
    case "reading": return <p>{step.text}</p>;
    case "account": return (
      <>
        <p>Activation needs your DJI account.</p>
        <button className="main" onClick={signInToActivate}>Sign in</button>
      </>
    );
    case "confirm": return <Confirm key={step.found.id} found={step.found} />;
    case "running": return <><p>{step.text}</p><p>Keep the device connected.</p></>;
    case "done": return (
      <>
        <p>The device reports that it is activated.</p>
        <button className="main" onClick={closeActivation}>Done</button>
      </>
    );
    case "failed": return (
      <>
        <Problem text={step.text} />
        {step.again && device && (
          <button className="main" onClick={() => openActivation(device)}>Try again</button>
        )}
      </>
    );
  }
}

export function ActivationDialog() {
  const { open, device, step } = activation.use();
  const name = device ? nameOf(device.product) : "";
  const titles = {
    reading: `Activate ${name}`, account: `Activate ${name}`, confirm: `Activate ${name}`,
    running: "Activating…", done: "Activated",
    failed: step.kind === "failed" ? step.title + (step.again ? ` ${name}` : "") : "",
  };
  const busy = step.kind === "reading" || step.kind === "running";
  return (
    <Dialog
      id="activation" open={open} onClose={closeActivation} title={titles[step.kind]} before={<Orb busy={busy} />}
    >
      <div id="activation-body" className="steps" aria-live="polite"><Body /></div>
    </Dialog>
  );
}
