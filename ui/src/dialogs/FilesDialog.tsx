import { useRef, useState } from "react";
import { Problem } from "../components/common";
import { Dialog } from "../components/Dialog";
import { post } from "../lib/api";
import { megabytes } from "../lib/format";
import { downloadFiles, files, sendInstaller } from "../state/files";

function Downloading({ size }: { size: number }) {
  const [cancelled, setCancelled] = useState(false);
  const cancel = () => {
    setCancelled(true);
    post("assistant/cancel").catch(() => {});
  };
  return (
    <>
      <progress />
      <p>Downloading, {megabytes(size)}</p>
      <button disabled={cancelled} onClick={cancel}>Cancel</button>
    </>
  );
}

function Choose({ error }: { error?: string }) {
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const download = async () => {
    setBusy(true);
    await downloadFiles();
    setBusy(false);
  };
  const chosen = (file: File | undefined) => { if (file) sendInstaller(file); };
  return (
    <>
      <p>
        Firmware, sign in and activation need two files from DJI Assistant 2 (Consumer Drones Series). They come from
        its macOS installer, also on Windows and Linux, and are only read, never run.
      </p>
      <Problem text={error} />
      <button className="main" disabled={busy} onClick={download}>Get from DJI</button>
      <button disabled={busy} onClick={() => input.current?.click()}>Choose .pkg file</button>
      <input ref={input} type="file" accept=".pkg" hidden onChange={event => chosen(event.target.files?.[0])} />
    </>
  );
}

export function FilesDialog() {
  const { open, job, sending } = files.use();
  const body = () => {
    if (sending) return <><progress /><p>Reading {sending}</p></>;
    if (job?.state === "running") return <Downloading size={job.size ?? 0} />;
    return <Choose error={job?.error} />;
  };
  return (
    <Dialog id="files" open={open} onClose={() => files.set({ open: false })} title="Files from DJI needed">
      <div id="files-body" className="steps" aria-live="polite">{body()}</div>
    </Dialog>
  );
}
