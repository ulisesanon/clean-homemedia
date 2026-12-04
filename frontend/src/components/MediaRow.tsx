"use client";

// A titled, horizontally scrolling row of cards ("Continue Watching", ...).

import type { ReactNode } from "react";

export function MediaRow({ title, children, testId }: { title: string; children: ReactNode; testId?: string }) {
  return (
    <section className="space-y-3" aria-label={title} data-testid={testId}>
      <h2 className="text-xl font-bold tracking-tight text-white">{title}</h2>
      <div className="-mx-2 flex snap-x gap-4 overflow-x-auto px-2 pt-2 pb-4">{children}</div>
    </section>
  );
}

export function RowItem({ children, wide }: { children: ReactNode; wide?: boolean }) {
  return <div className={wide ? "w-64 shrink-0 snap-start" : "w-36 shrink-0 snap-start sm:w-44"}>{children}</div>;
}
