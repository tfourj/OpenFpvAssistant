import { useState } from "react";
import { Problem } from "../components/common";
import { Dialog } from "../components/Dialog";
import { messageOf } from "../lib/api";
import { appVersion } from "../lib/format";
import { closeRelease, openRelease, release, skipRelease } from "../state/release";

function Choices({ version }: { version: string }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const act = (work: (version: string) => Promise<unknown>) => async () => {
    setBusy(true);
    setError(null);
    try {
      await work(version);
      closeRelease();
    } catch (reason) {
      setBusy(false);
      setError(messageOf(reason));
    }
  };
  return (
    <>
      <p>You have {appVersion().split(" ")[0]}</p>
      <button className="main" disabled={busy} onClick={act(openRelease)}>Open on GitHub</button>
      <button disabled={busy} onClick={act(skipRelease)}>Skip this version</button>
      <Problem text={error} />
    </>
  );
}

/** Tells about a newer version of the app. */
export function ReleaseDialog() {
  const { open, found } = release.use();
  const title = found ? `OpenFpvAssistant ${found} is available` : "";
  return (
    <Dialog id="release" open={open} onClose={closeRelease} title={title}>
      <div id="release-body" className="steps">{found && <Choices version={found} />}</div>
    </Dialog>
  );
}
