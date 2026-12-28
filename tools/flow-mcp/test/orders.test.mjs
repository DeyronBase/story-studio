// The answers of Flow about pictures, as its page got them on 28.12.2026 (ids and addresses replaced, no tokens).
import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { picturesIn, promptOfOrder, refusalIn, sameOrder } from "../dist/match.js";

const ID = "11111111-2222-4333-8444-555555555555";
const picture = (state, address) => [ID, "p", "w", null, null,
  [[1798452067, 1], null, null, null, null, null, [], null, [state], 1, address ?? null],
  [[null, 1, null, null, null, null, null, "A red  apple", 36, "", null, "", null, address ?? null, 3]]];
const answer = (call, data) => `)]}'\n\n99\n${JSON.stringify([["wrb.fr", call, JSON.stringify(data), null, null, null, "generic"]])}\n`;

describe("Flow's answers about a picture", () => {
  test("ordered, drawn, ready", () => {
    const [ordered] = picturesIn(answer("Z9cAtf", [[picture(6)], [["w"]]]));
    assert.equal(ordered.id, ID);
    assert.equal(ordered.address, undefined);
    assert.ok(sameOrder(ordered.prompt, "A red apple"));
    const [ready] = picturesIn(answer("AnyNewName", [[picture(3, "https://x.test/a")], 136]));
    assert.equal(ready.address, "https://x.test/a");
  });
  test("failed", () => assert.ok(picturesIn(answer("iFxMud", [[picture(4)]]))[0].error));
  test("several in one answer, and none", () => {
    const other = picture(2); other[0] = ID.replace("1", "2");
    assert.equal(picturesIn(answer("iFxMud", [[picture(2), other]])).length, 2);
    assert.deepEqual(picturesIn(answer("ngNC2", ["x"])), []);
    assert.deepEqual(picturesIn("<html>"), []);
  });
  test("the prompt of the page's order", () => {
    const order = [[[null, null, null, 1, 3, "BELUGA", null, [], [[["A red apple"]]]]]];
    const post = new URLSearchParams({ "f.req": JSON.stringify([[["Z9cAtf", JSON.stringify(order), null, "generic"]]]) }).toString();
    assert.equal(promptOfOrder(post), "A red apple");
  });
  test("a refusal", () => assert.equal(refusalIn('x "PUBLIC_ERROR_UNSAFE_GENERATION" y'), "PUBLIC_ERROR_UNSAFE_GENERATION"));
});
