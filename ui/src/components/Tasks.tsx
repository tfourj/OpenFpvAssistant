import { useEffect } from "react";
import { changeDownloads, isActive, showTasks, tasks, type Task } from "../state/tasks";
import type { JobState } from "../lib/types";
import { Spinner } from "./common";
import { Icon, type IconName } from "./Icon";

const marks: Partial<Record<JobState, IconName>> = {
  done: "done", failed: "failed", stopped: "close", waiting: "waiting",
};

function Mark({ state }: { state: JobState }) {
  const drawn = marks[state];
  return <span className="mark" data-state={state}>{drawn ? <Icon name={drawn} /> : <Spinner />}</span>;
}

const TaskRow = ({ title, detail, state, percent, cancel }: Task) => (
  <li>
    <Mark state={state} />
    <div>
      <b>{title}</b>
      <small>{detail}</small>
      {state === "running" && percent != null && <progress max={100} value={percent} aria-label={title} />}
    </div>
    {cancel && (
      <button className="quiet" aria-label={`Cancel: ${title}`} onClick={cancel}><Icon name="close" /></button>
    )}
  </li>
);

/** The running tasks in the corner. */
export function Tasks() {
  const { list, downloads, open } = tasks.use();

  useEffect(() => {
    const clicked = (event: MouseEvent) => {
      const target = event.target as Element;
      // A cancelled task may already have left the page.
      if (target.isConnected && !target.closest("#tasks")) showTasks(false);
    };
    const pressed = (event: KeyboardEvent) => { if (event.key === "Escape") showTasks(false); };
    document.addEventListener("click", clicked);
    document.addEventListener("keydown", pressed);
    return () => {
      document.removeEventListener("click", clicked);
      document.removeEventListener("keydown", pressed);
    };
  }, []);

  const active = list.filter(isActive);
  const main = active.find(task => task.state !== "waiting") ?? active[0]
    ?? list.find(task => task.state === "failed") ?? list.at(-1);
  if (!main) return null;
  const ending = { failed: " failed", stopped: " cancelled" }[main.state as string] ?? "";
  const hasPercent = main.state === "running" && main.percent != null;
  return (
    <div id="tasks">
      <section id="task-panel" className="panel" aria-label="Running tasks" hidden={!open}>
        <div className="head">
          <h2>Tasks</h2>
          {downloads.some(download => !isActive(download)) && (
            <button id="clear-tasks" className="end" onClick={() => changeDownloads("clear")}>Clear finished</button>
          )}
        </div>
        <ul id="task-list">{list.map(task => <TaskRow {...task} key={task.key} />)}</ul>
      </section>
      <button id="task-toggle" aria-expanded={open} aria-controls="task-panel" onClick={() => showTasks(!open)}>
        <Mark state={main.state} />
        <span id="task-title" role="status">{main.title + ending}</span>
        <span id="task-percent">{hasPercent && `${main.percent}%`}</span>
        <span id="task-count">{active.length > 1 && active.length}</span>
      </button>
    </div>
  );
}
