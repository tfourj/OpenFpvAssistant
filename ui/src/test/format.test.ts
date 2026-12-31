import { expect, test } from "vitest";
import { timeLeft } from "../lib/format";

test("time left", () => {
  const texts = [0.2, 59, 61, 3600, 5400].map(timeLeft);
  expect(texts).toEqual(["1 s left", "59 s left", "2 min left", "1 h 0 min left", "1 h 30 min left"]);
});
