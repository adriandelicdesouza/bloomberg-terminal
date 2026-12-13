import { describe, expect, it, vi } from "vitest";

import { captureKey, type KeyLike } from "./typeToFocus";

const ev = (key: string, over: Partial<KeyLike> = {}): KeyLike => ({
  key,
  ctrlKey: false,
  metaKey: false,
  altKey: false,
  target: { tagName: "BODY" },
  preventDefault: vi.fn(),
  ...over,
});

describe("captureKey", () => {
  it("/ focuses the command line without inserting it", () => {
    const focus = vi.fn();
    const e = ev("/");
    expect(captureKey(e, "", focus)).toBe("");
    expect(focus).toHaveBeenCalledOnce();
    expect(e.preventDefault).toHaveBeenCalled();
  });
  it.each(["a", "?", "7", " "])("printable %j is inserted exactly once", (k) => {
    const focus = vi.fn();
    const e = ev(k);
    expect(captureKey(e, "AB", focus)).toBe("AB" + k);
    expect(focus).toHaveBeenCalledOnce();
    expect(e.preventDefault).toHaveBeenCalled();
  });
  it("ignores keys typed in a field, modified keys and non-printable keys", () => {
    const focus = vi.fn();
    expect(captureKey(ev("a", { target: { tagName: "INPUT" } }), "", focus)).toBeNull();
    expect(captureKey(ev("a", { ctrlKey: true }), "", focus)).toBeNull();
    expect(captureKey(ev("Enter"), "", focus)).toBeNull();
    expect(focus).not.toHaveBeenCalled();
  });
});
