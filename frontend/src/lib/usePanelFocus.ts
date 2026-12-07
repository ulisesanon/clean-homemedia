// Keyboard and screen-reader care for the panels that open on the page
// (a title's details, a show, a sample poster, the player), WCAG 2.4.3:
//
// - When the panel opens, focus moves into it, so the next Tab is inside the
//   panel and a screen reader announces it (the page also scrolls to it).
// - Escape closes it (when onClose is given and focus is inside it).
// - When it closes, focus goes back to whatever opened it (the poster you
//   pressed), so you don't land at the top of the page.
//
// These panels sit in the page rather than over it, and the rest of the page
// stays usable while one is open, so focus is not trapped inside (that is
// only right for a modal dialog, like the search box in TaskbarSearch).

import { type KeyboardEvent, useEffect, useRef } from "react";

type Options = {
  // Moves focus into the panel again when this changes (say, a different title
  // opened in the same panel).
  focusKey?: unknown;
  // Escape closes the panel. Off for the player: there Escape leaves full screen.
  onClose?: () => void;
  // False skips moving focus in (e.g. while the player sits docked in a corner).
  enabled?: boolean;
};

export function usePanelFocus<T extends HTMLElement>({ focusKey, onClose, enabled = true }: Options = {}) {
  const ref = useRef<T>(null);
  const opener = useRef<HTMLElement | null>(null);

  // Give focus back to the opener when the panel goes.
  useEffect(() => {
    return () => {
      const target = opener.current;
      // Only if focus was lost with the panel (it was inside it): never take
      // focus away from something you moved to yourself, like another tab.
      const lost = document.activeElement === null || document.activeElement === document.body;
      // Still on the page and visible (not on a tab that's now hidden).
      if (lost && target?.isConnected && target.getClientRects().length > 0) target.focus();
    };
  }, []);

  // Remember what opened the panel (or opened something new in it). Not on
  // `enabled` changes: docking the player and bringing it back must keep
  // the Play button as the place to return to, not the tab you clicked.
  useEffect(() => {
    const active = document.activeElement;
    if (active instanceof HTMLElement && active !== document.body && !ref.current?.contains(active)) {
      opener.current = active;
    }
  }, [focusKey]);

  // Move focus in (again when the player is brought back from the corner).
  // preventScroll: the page already scrolls smoothly to the panel.
  useEffect(() => {
    if (enabled) ref.current?.focus({ preventScroll: true });
  }, [focusKey, enabled]);

  const onKeyDown = (event: KeyboardEvent<T>) => {
    if (event.key === "Escape" && onClose && !event.defaultPrevented) {
      event.preventDefault();
      onClose();
    }
  };

  // tabIndex -1: the panel can take focus from code but isn't a Tab stop.
  return { ref, onKeyDown, tabIndex: -1 };
}
