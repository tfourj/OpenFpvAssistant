import { isAirUnit, nameOf } from "../lib/format";

export const Spinner = () => <span className="spinner" />;

export const Problem = ({ text }: { text: string | null | undefined }) =>
  text ? <p className="error">{text}</p> : null;

/** A list of names and values. */
export const Details = ({ rows }: { rows: [string, React.ReactNode][] }) => (
  <dl>
    {rows.map(([label, value]) => (
      <div key={label}>
        <dt>{label}</dt>
        <dd>{value}</dd>
      </div>
    ))}
  </dl>
);

const Goggles = () => (
  <svg viewBox="0 0 92 92" fill="none" stroke="#fff" strokeWidth="4" strokeLinejoin="round" aria-hidden="true">
    <path d="M22 34h48a6 6 0 0 1 6 6v14a8 8 0 0 1-8 8H56l-6-7h-8l-6 7H24a8 8 0 0 1-8-8V40a6 6 0 0 1 6-6Z" />
    <path d="M30 34v-5h32v5M27 44h10M55 44h10" strokeLinecap="round" />
  </svg>
);

const AirUnit = () => (
  <svg viewBox="0 0 92 92" fill="none" stroke="#fff" strokeWidth="4" strokeLinejoin="round" aria-hidden="true">
    <path d="M46 24l24 11v24L46 70 22 59V35Z" />
    <path d="M22 35l24 11 24-11M46 46v24M30 47v9M37 50v9" strokeLinecap="round" />
  </svg>
);

interface CardProps {
  product: string;
  state?: string;
  away?: boolean;
  onOpen: () => void;
}

export const Card = ({ product, state, away, onOpen }: CardProps) => (
  <button className={away ? "card away" : "card"} onClick={onOpen}>
    {isAirUnit(product) ? <AirUnit /> : <Goggles />}
    <span>{nameOf(product)}</span>
    {state && <small>{state}</small>}
    {!away && <Spinner />}
  </button>
);
