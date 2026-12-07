"use client";

// A floating pill-shaped navigation bar. The active tab gets a soft
// "tube light" glow that slides smoothly between tabs (a CSS transition:
// framer-motion did the same for about 40 KB of extra download on every
// page load, see the note on the light below).
// Tabs are icon buttons: they switch the view, they don't open another
// page. A tab's name appears under it on hover and on keyboard focus.

import type { LucideIcon } from "lucide-react";
import { type ReactNode, useLayoutEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";

export interface NavItem {
  name: string;
  panelId: string;
  icon: LucideIcon;
}

export const tabId = (panelId: string) => `tab-${panelId}`;

interface NavBarProps {
  items: NavItem[];
  className?: string;
  /** When set, the page decides which tab is lit (e.g. after opening a Watch Party). */
  activeName?: string;
  /** Called with the tab's name when it's clicked. */
  onSelect?: (name: string) => void;
  /** Extra control at the end of the bar, such as search. Not inside a tab button. */
  trailing?: ReactNode;
}

export function NavBar({ items, className, onSelect, activeName, trailing }: NavBarProps) {
  const [uncontrolled, setUncontrolled] = useState<string | undefined>(items[0]?.name);
  const requested = activeName ?? uncontrolled;
  const active = items.some((item) => item.name === requested) ? requested : items[0]?.name;

  // Where the light sits: measured from the active tab before the screen is
  // drawn, and again when the bar changes size (window resized, tabs added).
  const tablist = useRef<HTMLDivElement>(null);
  const [light, setLight] = useState<{ left: number; width: number } | null>(null);
  useLayoutEffect(() => {
    const list = tablist.current;
    if (!list) return;
    const measure = () => {
      const tab = list.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]');
      setLight(tab ? { left: tab.offsetLeft, width: tab.offsetWidth } : null);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(list);
    return () => observer.disconnect();
  }, [active, items.length]);

  // Nothing to show: render nothing rather than an empty bar.
  if (items.length === 0) return null;

  return (
    <nav aria-label="Main" className={cn("fixed top-4 left-1/2 z-50 -translate-x-1/2", className)}>
      <div className="flex items-center gap-0.5 rounded-full border border-line bg-field/90 px-1 py-1 shadow-lg shadow-black/40 backdrop-blur-xl sm:gap-1">
        <div
          role="tablist"
          aria-label="Sections"
          ref={tablist}
          className="relative flex items-center gap-0.5 sm:gap-1"
          onKeyDown={(event) => {
            const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'));
            const index = tabs.findIndex((tab) => tab === event.target);
            if (index < 0) return;
            let next: number;
            switch (event.key) {
              case "ArrowLeft": next = (index - 1 + tabs.length) % tabs.length; break;
              case "ArrowRight": next = (index + 1) % tabs.length; break;
              case "Home": next = 0; break;
              case "End": next = tabs.length - 1; break;
              default: return;
            }
            event.preventDefault();
            tabs[next].focus();
            tabs[next].click();
          }}
        >
          {/* The light behind the active tab. It slides with a slight
              overshoot (like the old spring), and jumps instead when the
              system asks for less motion. */}
          {light && (
            <div
              aria-hidden
              data-testid="nav-light"
              className="pointer-events-none absolute inset-y-0 left-0 -z-10 rounded-full bg-white/10 transition-[transform,width] duration-300 ease-[cubic-bezier(0.34,1.3,0.64,1)] motion-reduce:transition-none"
              style={{ width: light.width, transform: `translateX(${light.left}px)` }}
            >
              {/* The glowing "tube light" above the active tab */}
              <div className="absolute -top-2 left-1/2 h-1 w-8 -translate-x-1/2 rounded-t-full bg-white">
                <div className="absolute -top-2 -left-2 h-6 w-12 rounded-full bg-white/20 blur-md" />
                <div className="absolute -top-1 h-6 w-8 rounded-full bg-white/20 blur-md" />
                <div className="absolute top-0 left-2 h-4 w-4 rounded-full bg-white/20 blur-sm" />
              </div>
            </div>
          )}
          {items.map((item) => {
            const Icon = item.icon;
            const isActive = active === item.name;
            return (
              <button
                key={item.name}
                type="button"
                aria-label={item.name}
                role="tab"
                id={tabId(item.panelId)}
                aria-selected={isActive}
                aria-controls={item.panelId}
                tabIndex={isActive ? 0 : -1}
                data-testid={`nav-${item.panelId}`}
                onClick={() => {
                  if (activeName === undefined) setUncontrolled(item.name);
                  onSelect?.(item.name);
                }}
                className={cn(
                  "group relative cursor-pointer rounded-full px-2 py-2 transition-colors outline-none min-[400px]:px-2.5 sm:px-3",
                  "text-white/60 hover:text-white focus-visible:ring-2 focus-visible:ring-white",
                  isActive && "text-white",
                )}
              >
                <Icon size={18} strokeWidth={2.5} aria-hidden />
                <span
                  aria-hidden
                  className={cn(
                    "pointer-events-none absolute top-full left-1/2 z-10 mt-2 -translate-x-1/2",
                    "rounded-full bg-field px-2.5 py-1 text-xs font-semibold whitespace-nowrap text-white",
                    "opacity-0 shadow-lg shadow-black/40 ring-1 ring-line transition-opacity",
                    "group-hover:opacity-100 group-focus-visible:opacity-100",
                  )}
                >
                  {item.name}
                </span>
              </button>
            );
          })}
        </div>
        {trailing}
      </div>
    </nav>
  );
}
