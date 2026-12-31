import { useState, type FormEvent } from "react";
import { createPortal } from "react-dom";
import { Problem } from "../components/common";
import { Dialog } from "../components/Dialog";
import { messageOf, post } from "../lib/api";
import { focusFirst } from "../lib/dom";
import type { Settings } from "../lib/types";

export interface RequestOption {
  name: "user_agent" | "proxy";
  title: string;
  value: string | null;
  placeholder: string;
  note?: string;
}

interface Props {
  option: RequestOption | null;
  onSaved: (settings: Settings) => void;
  onClose: () => void;
}

function RequestForm({ option, onSaved }: { option: RequestOption; onSaved: Props["onSaved"] }) {
  const [value, setValue] = useState(option.value ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setBusy(true);
    try { onSaved(await post<Settings>(`settings/${option.name}`, { value })); }
    catch (reason) { setError(messageOf(reason)); }
    setBusy(false);
  };
  return (
    <form onSubmit={submit}>
      <input
        {...focusFirst}
        type="text"
        value={value}
        placeholder={option.placeholder}
        aria-label={option.title}
        autoComplete="off"
        spellCheck={false}
        onChange={event => setValue(event.target.value)}
      />
      {option.note && <span className="muted">{option.note}</span>}
      <button className="main" disabled={busy}>Save</button>
      <Problem text={error} />
    </form>
  );
}

/** Asks for a value that goes with all web requests. An empty one removes it. */
export const RequestDialog = ({ option, onSaved, onClose }: Props) => createPortal(
  <Dialog id="request" open={option !== null} onClose={onClose} title={option?.title ?? ""}>
    <div id="request-form">{option && <RequestForm option={option} onSaved={onSaved} />}</div>
  </Dialog>, document.body);
