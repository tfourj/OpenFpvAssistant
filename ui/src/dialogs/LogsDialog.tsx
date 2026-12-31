import { memo, useCallback, useEffect, useLayoutEffect, useRef, useState, type MouseEvent } from "react";
import { Dialog } from "../components/Dialog";
import { get, post } from "../lib/api";
import type { LogEntry } from "../lib/types";

const MAX_LINES = 2000;

function isBeside({ clientX: x, clientY: y, currentTarget }: MouseEvent) {
  const box = currentTarget.getBoundingClientRect();
  return x < box.left || x > box.right || y < box.top || y > box.bottom;
}

const Line = memo(({ entry: { time, kind, text } }: { entry: LogEntry }) => {
  const date = new Date(time * 1000);
  const clock = date.toLocaleTimeString("en-GB") + "." + String(date.getMilliseconds()).padStart(3, "0");
  return (
    <div className={kind === "error" ? "bad" : ""}>
      <time>{clock}</time>
      <span className="kind">{` ${kind.padEnd(5)} `}</span>
      {text}
    </div>
  );
});

function CopyButton({ text }: { text: () => string }) {
  const [label, setLabel] = useState("Copy");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text());
      setLabel("Copied");
    } catch { setLabel("Could not copy"); }
    setTimeout(() => setLabel("Copy"), 1500);
  };
  return <button id="copy-logs" onClick={copy}>{label}</button>;
}

/** Reads new entries every second while the logs are open. */
function useEntries(open: boolean) {
  const [entries, setEntries] = useState<LogEntry[]>([]);
  const [file, setFile] = useState<string | null>(null);
  const last = useRef(0);

  const load = useCallback(async () => {
    try {
      const reply = await get<{ entries: LogEntry[]; file: string | null }>(`logs/${last.current}`);
      setFile(reply.file);
      // A second request may have added some of these in the meantime.
      const fresh = reply.entries.filter(entry => entry.id > last.current);
      if (!fresh.length) return;
      last.current = fresh.at(-1)!.id;
      setEntries(old => [...old, ...fresh].slice(-MAX_LINES));
    } catch { /* The app was closed, the entries so far stay readable. */ }
  }, []);

  useEffect(() => {
    if (!open) return;
    let timer: ReturnType<typeof setTimeout>;
    let current = true;
    const repeat = async () => {
      await load();
      if (current) timer = setTimeout(repeat, 1000);
    };
    repeat();
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [open, load]);

  const clear = async () => {
    try {
      await post("logs/clear");
      setEntries([]);
    } catch { /* Nothing was cleared. */ }
  };
  return { entries, file, clear };
}

function Entries({ entries }: { entries: LogEntry[] }) {
  const list = useRef<HTMLDivElement>(null);
  // Keeps the place of someone reading older entries.
  const atEnd = useRef(true);
  const scrolled = () => {
    const { scrollHeight, scrollTop, clientHeight } = list.current!;
    atEnd.current = scrollHeight - scrollTop - clientHeight < 40;
  };
  useLayoutEffect(() => {
    if (atEnd.current && list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [entries]);
  return (
    <div id="entries" ref={list} tabIndex={0} role="log" aria-label="Logs" onScroll={scrolled}>
      {entries.map(entry => <Line key={entry.id} entry={entry} />)}
    </div>
  );
}

export function LogsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { entries, file, clear } = useEntries(open);
  // A click beside the logs closes them, but not one that began inside, such as selecting text.
  const pressedBeside = useRef(false);
  const isOutside = (event: MouseEvent) => event.target === event.currentTarget && isBeside(event);
  const allText = () => [...document.getElementById("entries")!.children].map(line => line.textContent).join("\n");
  return (
    <Dialog
      id="logs"
      open={open}
      onClose={onClose}
      onPointerDown={event => { pressedBeside.current = isOutside(event); }}
      onClick={event => { if (pressedBeside.current && isOutside(event)) onClose(); }}
    >
      <div className="head">
        <h2 id="logs-title">Logs</h2>
        <CopyButton text={allText} />
        <button id="clear-logs" onClick={clear}>Clear</button>
      </div>
      <Entries entries={entries} />
      {file && <p id="log-file" className="muted">Saved in {file}</p>}
    </Dialog>
  );
}
