import { useEffect, useRef, useState, type FormEvent } from "react";
import { Problem } from "../components/common";
import { Dialog } from "../components/Dialog";
import { messageOf, post } from "../lib/api";
import { focusFirst } from "../lib/dom";
import type { Account } from "../lib/types";
import { showAccount, signIn } from "../state/account";

const captchaPage = "https://account.djicdn.com/google_captcha_v2_electron.min.html";

interface Captcha {
  siteKey: string;
  solve: (answer: string) => void;
  fail: (error: Error) => void;
}

/** Shows DJI's own captcha page for the user to solve. */
function CaptchaFrame({ siteKey, solve, fail }: Captcha) {
  const frame = useRef<HTMLIFrameElement>(null);
  const { origin } = new URL(captchaPage);

  useEffect(() => {
    const receive = ({ source, origin: sender, data }: MessageEvent) => {
      if (source !== frame.current?.contentWindow || sender !== origin || data?.type !== "RESULT") return;
      if (data.ok && typeof data.data === "string") return solve(data.data);
      const expired = data.error?.code === "RECAPTCHA_EXPIRED";
      fail(new Error(expired ? "The captcha expired, try again" : "The captcha could not be loaded"));
    };
    addEventListener("message", receive);
    return () => removeEventListener("message", receive);
  }, [origin, solve, fail]);

  const loaded = () => {
    const cfg = { siteKey, region: "us", mode: "embed", language: "en", theme: "dark" };
    frame.current?.contentWindow?.postMessage({ type: "setTheme", theme: "dark" }, origin);
    frame.current?.contentWindow?.postMessage({ type: "init", cfg }, origin);
  };
  return <iframe ref={frame} title="Captcha" src={captchaPage} onLoad={loaded} />;
}

type Reply = Account | { captcha: string };

function SignInForm() {
  const { then } = signIn.use();
  const form = useRef<HTMLFormElement>(null);
  const password = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [captcha, setCaptcha] = useState<Captcha | null>(null);

  // Closing the dialog removes the form, and the answer never comes then.
  const askCaptcha = async (siteKey: string) => {
    try {
      return await new Promise<string>((solve, fail) => setCaptcha({ siteKey, solve, fail }));
    } finally { setCaptcha(null); }
  };

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const values = { account: fields.get("username"), password: fields.get("password") };
    setError(null);
    setBusy(true);
    try {
      let reply = await post<Reply>("account/sign-in", values);
      while ("captcha" in reply) {
        if (!form.current) return;
        const answer = await askCaptcha(reply.captcha);
        reply = await post<Reply>("account/sign-in", { ...values, captcha: answer });
      }
      showAccount(reply);
      signIn.set({ open: false });
      then?.();
    } catch (reason) {
      setError(messageOf(reason));
      setBusy(false);
      // The form may still be hidden behind the captcha.
      setTimeout(() => password.current?.select());
    }
  };

  return (
    <>
      <form ref={form} hidden={captcha !== null} onSubmit={submit}>
        <label>Email<input {...focusFirst} type="text" name="username" autoComplete="username" required /></label>
        <label>
          Password
          <input ref={password} type="password" name="password" autoComplete="current-password" required />
        </label>
        <button className="main" disabled={busy}>Sign in</button>
        <Problem text={error} />
      </form>
      {captcha && <CaptchaFrame {...captcha} />}
    </>
  );
}

export function SignInDialog() {
  const { open } = signIn.use();
  return (
    <Dialog
      id="sign-in" open={open} onClose={() => signIn.set({ open: false })} title="Sign in to your DJI account"
    >
      <div id="sign-in-form"><SignInForm /></div>
    </Dialog>
  );
}
