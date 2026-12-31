import { get, post } from "../lib/api";
import { createStore } from "../lib/store";
import type { Account, AccountSource } from "../lib/types";

export const accountNames: Record<AccountSource, string> = {
  app: "Signed in here", assistant: "From DJI Assistant 2",
};

export const account = createStore({
  loaded: false, source: null as AccountSource | null, available: [] as AccountSource[], names: {} as Account["names"],
});

export const signIn = createStore({ open: false, then: undefined as (() => void) | undefined });

export const showAccount = ({ source, available, names }: Account) =>
  account.set({ loaded: true, source, available, names });

export async function loadAccount() {
  try { showAccount(await get<Account>("account")); }
  catch { account.set({ loaded: true }); }
}

export const changeAccount = async (path: string) => showAccount(await post<Account>(`account/${path}`));

export const openSignIn = (then?: () => void) => signIn.set({ open: true, then });

/** The shortened email of an account, or where it comes from. */
export const nameOfAccount = ({ names }: { names: Account["names"] }, source: AccountSource) =>
  names[source] ?? accountNames[source];
