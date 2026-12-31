import { useEffect, useState } from "react";
import { messageOf } from "../lib/api";
import { account, accountNames, changeAccount, nameOfAccount, openSignIn } from "../state/account";
import { Problem } from "./common";
import { Icon } from "./Icon";

const shortNames = { app: "Signed in", assistant: "DJI Assistant 2" };

export function AccountMenu() {
  const { loaded, source, available, names } = account.use();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const clicked = (event: MouseEvent) => {
      if (!(event.target as Element).closest(".menu")) setOpen(false);
    };
    const pressed = (event: KeyboardEvent) => { if (event.key === "Escape") setOpen(false); };
    document.addEventListener("click", clicked);
    document.addEventListener("keydown", pressed);
    return () => {
      document.removeEventListener("click", clicked);
      document.removeEventListener("keydown", pressed);
    };
  }, []);

  if (!loaded) return null;
  const change = async (path: string) => {
    setError(null);
    try {
      await changeAccount(path);
      setOpen(false);
    } catch (reason) { setError(messageOf(reason)); }
  };
  const signIn = () => {
    setOpen(false);
    openSignIn();
  };
  const hasChoice = available.length > 0;
  const signedIn = available.includes("app");
  const label = source ? names[source] ?? shortNames[source] : hasChoice ? "Choose account" : "Sign in";
  return (
    <div className="menu">
      <button
        id="account"
        title={source ? accountNames[source] : ""}
        aria-expanded={hasChoice ? open : undefined}
        onClick={hasChoice ? () => setOpen(!open) : signIn}
      >
        {source && <Icon name={source} />}
        <span>{label}</span>
        {hasChoice && "▾"}
      </button>
      <div id="account-menu" hidden={!open}>
        {available.map(name => (
          <button key={name} className="plain" aria-pressed={name === source} onClick={() => change(`use/${name}`)}>
            <Icon name={name} />
            <span>{nameOfAccount({ names }, name)}</span>
            {names[name] && <small>{accountNames[name]}</small>}
          </button>
        ))}
        <hr />
        <button className="plain" onClick={signIn}>{signedIn ? "Sign in to another account" : "Sign in here"}</button>
        {signedIn && <button className="plain" onClick={() => change("sign-out")}>Sign out</button>}
        <Problem text={error} />
      </div>
    </div>
  );
}
