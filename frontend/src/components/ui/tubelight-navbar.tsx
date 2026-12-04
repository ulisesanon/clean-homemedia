"use client";

// A floating pill-shaped navigation bar. The active tab gets a soft
// "tube light" glow that slides smoothly between tabs (framer-motion).

import { motion } from "framer-motion";
import type { LucideIcon } from "lucide-react";
import { useState } from "react";
import { cn } from "@/lib/utils";

export interface NavItem {
  name: string;
  url: string;
  icon: LucideIcon;
}

interface NavBarProps {
  items: NavItem[];
  className?: string;
  /** Called with the tab's name when it's clicked. */
  onSelect?: (name: string) => void;
  /** The highlighted tab, if the page decides it (e.g. after opening a Watch Party). */
  active?: string;
}

export function NavBar({ items, className, onSelect, active: activeFromPage }: NavBarProps) {
  const [activeTab, setActiveTab] = useState<string | undefined>(items[0]?.name);

  // Nothing to show: render nothing rather than an empty bar.
  if (items.length === 0) return null;
  const wanted = activeFromPage ?? activeTab;
  const active = items.some((item) => item.name === wanted) ? wanted : items[0].name;

  return (
    <nav
      aria-label="Main"
      className={cn("fixed top-4 left-1/2 z-50 -translate-x-1/2", className)}
    >
      <div className="flex items-center gap-1 rounded-full border border-white/10 bg-white/5 px-1 py-1 shadow-lg shadow-black/40 backdrop-blur-xl">
        {items.map((item) => {
          const Icon = item.icon;
          const isActive = active === item.name;
          return (
            <a
              key={item.name}
              href={item.url}
              onClick={() => {
                setActiveTab(item.name);
                onSelect?.(item.name);
              }}
              aria-current={isActive ? "page" : undefined}
              className={cn(
                "relative cursor-pointer rounded-full px-5 py-2 text-sm font-semibold whitespace-nowrap transition-colors outline-none",
                "text-white/60 hover:text-white focus-visible:ring-2 focus-visible:ring-white/60",
                isActive && "text-white",
              )}
            >
              <span className="hidden sm:inline">{item.name}</span>
              <span className="sm:hidden" aria-hidden>
                <Icon size={18} strokeWidth={2.5} />
              </span>
              <span className="sr-only sm:hidden">{item.name}</span>
              {isActive && (
                <motion.div
                  layoutId="tubelight"
                  className="absolute inset-0 -z-10 w-full rounded-full bg-white/10"
                  initial={false}
                  transition={{ type: "spring", stiffness: 300, damping: 30 }}
                >
                  {/* The glowing "tube light" above the active tab */}
                  <div className="absolute -top-2 left-1/2 h-1 w-8 -translate-x-1/2 rounded-t-full bg-white">
                    <div className="absolute -top-2 -left-2 h-6 w-12 rounded-full bg-white/20 blur-md" />
                    <div className="absolute -top-1 h-6 w-8 rounded-full bg-white/20 blur-md" />
                    <div className="absolute top-0 left-2 h-4 w-4 rounded-full bg-white/20 blur-sm" />
                  </div>
                </motion.div>
              )}
            </a>
          );
        })}
      </div>
    </nav>
  );
}
