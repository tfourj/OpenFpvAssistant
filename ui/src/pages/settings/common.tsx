import { useState, type ReactNode } from "react";
import { Problem } from "../../components/common";
import { post } from "../../lib/api";
import type { Settings } from "../../lib/types";

export type ValueState = "good" | "bad";

export const Value = ({ text, state }: { text: string; state?: ValueState }) => (
  <span className="value" data-state={state}>{text}</span>
);

interface RowProps {
  name: string;
  value: string;
  state?: ValueState;
  title?: string;
  children?: ReactNode;
}

export const Row = ({ name, value, state, title, children }: RowProps) => (
  <li className="row" title={title}>
    <span className="grow">{name}</span>
    <Value text={value} state={state} />
    {children}
  </li>
);

export const ErrorRow = ({ text }: { text: string }) => <li><Problem text={text} /></li>;

interface ChoiceProps {
  text: string;
  /** Values and what their buttons say, in this order. */
  choices: [string, string][];
  chosen: string;
  /** Saves the choice and returns the one that counts now. */
  onChoose: (value: string) => Promise<string>;
}

export function ChoiceRow({ text, choices, chosen, onChoose }: ChoiceProps) {
  const [current, setCurrent] = useState(chosen);
  const [busy, setBusy] = useState(false);
  const choose = async (value: string) => {
    setBusy(true);
    try { setCurrent(await onChoose(value)); }
    catch { /* The old choice stays. */ }
    setBusy(false);
  };
  return (
    <li className="row">
      <span className="grow">{text}</span>
      <span className="choices" role="group" aria-label={text}>
        {choices.map(([value, name]) => (
          <button key={value} aria-pressed={value === current} disabled={busy} onClick={() => choose(value)}>
            {name}
          </button>
        ))}
      </span>
    </li>
  );
}

interface OptionProps {
  name: string;
  text: string;
  on: boolean;
  onChanged?: (settings: Settings) => void;
}

export function OptionRow({ name, text, on, onChanged }: OptionProps) {
  const [checked, setChecked] = useState(on);
  const [busy, setBusy] = useState(false);
  const change = async (wanted: boolean) => {
    setChecked(wanted);
    setBusy(true);
    try { onChanged?.(await post<Settings>(`settings/${name}/${wanted ? "on" : "off"}`)); }
    catch { setChecked(!wanted); }
    setBusy(false);
  };
  return (
    <li>
      <label className="switch">
        {text}
        <input type="checkbox" checked={checked} disabled={busy} onChange={event => change(event.target.checked)} />
      </label>
    </li>
  );
}
