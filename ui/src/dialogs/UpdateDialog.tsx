import { useState } from "react";
import { Details, Problem } from "../components/common";
import { Dialog } from "../components/Dialog";
import { focusFirst } from "../lib/dom";
import { nameOf } from "../lib/format";
import type { ConnectedDevice, Release, UpdateJob } from "../lib/types";
import {
  answerUpdate, closeUpdate, confirmDowngrade, isLocked, startUpdate, titleOf, update,
} from "../state/update";

function Choose({ device, release: { version, listed } }: { device: ConnectedDevice; release: Release }) {
  const [started, setStarted] = useState(false);
  const start = () => {
    setStarted(true);
    startUpdate(device, version);
  };
  return (
    <>
      <Details rows={[
        ["New version", version],
        ["Installed firmware module", device.firmware ?? "Unknown"],
        ["Serial number", `ends in ${device.serial?.slice(-4)}`],
      ]} />
      {!device.tried && <p>Nobody has tried an update with this app on this device yet.</p>}
      {listed === false && <p>DJI does not offer this version. It may have been removed because of a problem.</p>}
      <p>The files are downloaded if needed and sent first. You are asked again before anything is installed.</p>
      <p>Use a full battery and keep the computer awake.</p>
      <button className="main" disabled={started} onClick={start}>Send to device</button>
    </>
  );
}

function Progress({ job }: { job: UpdateJob }) {
  const [cancelled, setCancelled] = useState(false);
  const cancel = () => {
    setCancelled(true);
    answerUpdate("cancel");
  };
  const step = job.step ?? "Starting";
  return (
    <>
      <p className="step">{job.percent == null ? step : `${step} · ${job.percent}%`}</p>
      <progress max={100} value={job.percent ?? undefined} aria-label={titleOf(job)} />
      {job.phase === "install"
        ? <p>Keep the device on and connected, even if it restarts.</p>
        : <button disabled={cancelled} onClick={cancel}>Cancel</button>}
    </>
  );
}

/** Asks separately before a version is installed that raises the anti-rollback level. */
const Downgrade = ({ job }: { job: UpdateJob }) => (
  <>
    <Problem text={job.warning} />
    <p>The device enforces this and it cannot be undone. Nothing is installed yet.</p>
    <button className="main" onClick={() => confirmDowngrade(job)}>Continue anyway</button>
    <button {...focusFirst} onClick={() => answerUpdate("cancel")}>Cancel</button>
  </>
);

function Confirm({ job }: { job: UpdateJob }) {
  const [answered, setAnswered] = useState(false);
  const answer = (kind: "install" | "cancel") => () => {
    setAnswered(true);
    answerUpdate(kind, kind === "install" ? job.id : undefined);
  };
  return (
    <>
      <p>All files arrived. Nothing is installed yet.</p>
      <p>
        If the installation fails, the device should still start its old version. Once it is done, going back may not
        be possible. Update at your own risk.
      </p>
      <p>The device restarts during the installation. Keep it on and connected.</p>
      <button className="main" disabled={answered} onClick={answer("install")}>Install</button>
      {/* A stray Enter must not install. */}
      <button {...focusFirst} disabled={answered} onClick={answer("cancel")}>Cancel</button>
    </>
  );
}

export function UpdateDialog() {
  const { open, step } = update.use();
  const view = () => {
    switch (step.kind) {
      case "choose": return {
        title: `Update ${nameOf(step.device.product)}`, body: <Choose device={step.device} release={step.release} />,
      };
      case "progress": return { title: titleOf(step.job), body: <Progress key={titleOf(step.job)} job={step.job} /> };
      case "downgrade": return { title: "Downgrade will not be possible", body: <Downgrade job={step.job} /> };
      case "confirm": return { title: `Install ${step.job.version}?`, body: <Confirm job={step.job} /> };
      case "done": return {
        title: "Updated",
        body: (
          <>
            <p>The device reports that the update is done.</p>
            <button className="main" onClick={closeUpdate}>Done</button>
          </>
        ),
      };
      case "failed": return { title: step.title, body: <Problem text={step.text} /> };
    }
  };
  const { title, body } = view();
  return (
    <Dialog id="update" open={open} onClose={closeUpdate} locked={isLocked(step)} title={title}>
      <div id="update-body" className="steps" aria-live="polite">{body}</div>
    </Dialog>
  );
}
