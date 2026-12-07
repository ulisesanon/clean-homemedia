import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { PasswordForm } from "./PasswordForm";

// Vitest runs in Node here (no browser document), so the form is drawn to
// HTML text and read with regular expressions.
function markup(askCurrent: boolean): string {
  return renderToStaticMarkup(
    createElement(PasswordForm, {
      title: "Change my password",
      askCurrent,
      submitLabel: "Change",
      onSubmit: async () => undefined,
      onCancel: () => undefined,
    }),
  );
}

function inputs(html: string): string[] {
  return html.match(/<input[^>]*>/g) ?? [];
}

describe("PasswordForm", () => {
  it("asks for the current password only when told to", () => {
    expect(inputs(markup(true))).toHaveLength(3);
    expect(inputs(markup(false))).toHaveLength(2);
  });

  it("hides what is typed and labels every field", () => {
    const html = markup(true);
    for (const input of inputs(html)) {
      expect(input).toContain('type="password"');
      const id = input.match(/id="([^"]+)"/)?.[1];
      expect(id).toBeTruthy();
      expect(html).toContain(`for="${id}"`);
    }
  });

  it("tells password managers which field is which", () => {
    const html = markup(true);
    expect(html).toContain('autoComplete="current-password"');
    expect(html.match(/autoComplete="new-password"/g)).toHaveLength(2);
  });
});
