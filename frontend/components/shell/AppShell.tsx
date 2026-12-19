"use client";

import clsx from "clsx";
import { Menu } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useState } from "react";
import { ActionDialog } from "@/components/actions/ActionDialog";
import { date } from "@/lib/format";
import { useSarStatus } from "@/lib/sar";
import { PersonaSwitcher } from "./PersonaSwitcher";
import { UiProvider } from "./ui-context";

const NAV = [
  { href: "/", label: "Alert queue" },
  { href: "/cases", label: "Cases" },
  { href: "/entities", label: "Customers" },
  { href: "/screening", label: "Screening" },
  { href: "/matching", label: "Record matching" },
  { href: "/model", label: "Model" },
  { href: "/pipeline", label: "Pipeline" },
  { href: "/ontology", label: "Ontology" },
  { href: "/activity", label: "Activity" },
];

function active(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

function TopBar() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const { data: sar } = useSarStatus();
  return (
    <header className="border-b border-rule bg-sheet">
      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center gap-x-6 px-5">
        <Link href="/" className="doc-title flex h-14 shrink-0 items-center text-[18px]">
          AML Investigations
        </Link>
        <nav
          aria-label="Main"
          className="order-last hidden h-11 w-full items-stretch gap-1 border-t border-rule-soft lg:flex xl:order-none xl:h-14 xl:w-auto xl:border-0"
        >
          {NAV.map((n) => (
            <Link
              key={n.href}
              href={n.href}
              aria-current={active(pathname, n.href) ? "page" : undefined}
              className={clsx(
                "flex items-center border-b-2 px-2 text-[14px] whitespace-nowrap",
                active(pathname, n.href)
                  ? "border-ink font-semibold text-ink"
                  : "border-transparent text-ink-2 hover:border-rule hover:text-ink",
              )}
            >
              {n.label}
            </Link>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-4">
          {sar ? (
            <span className="hidden text-[13px] text-muted 2xl:inline" title="SAR deadlines count from this date">
              Business date {date(sar.businessDate)}
            </span>
          ) : null}
          <PersonaSwitcher />
          <button
            type="button"
            className="rounded-[4px] p-1.5 text-ink-2 hover:bg-rule-soft lg:hidden"
            aria-expanded={open}
            aria-controls="mobile-nav"
            aria-label="Menu"
            onClick={() => setOpen((o) => !o)}
          >
            <Menu size={20} />
          </button>
        </div>
      </div>
      {open ? (
        <nav
          id="mobile-nav"
          aria-label="Main"
          className="grid grid-cols-2 gap-1 border-t border-rule px-5 py-2 lg:hidden"
        >
          {NAV.map((n) => (
            <Link
              key={n.href}
              href={n.href}
              onClick={() => setOpen(false)}
              aria-current={active(pathname, n.href) ? "page" : undefined}
              className={clsx(
                "rounded-[4px] px-2 py-1.5 text-[14px]",
                active(pathname, n.href) && "bg-rule-soft font-semibold",
              )}
            >
              {n.label}
            </Link>
          ))}
        </nav>
      ) : null}
    </header>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <UiProvider>
      <div className="flex min-h-dvh flex-col">
        <TopBar />
        <main className="mx-auto w-full max-w-[1600px] flex-1 px-5 py-6">{children}</main>
        <footer className="mx-auto w-full max-w-[1600px] px-5 pb-6 text-[12.5px] text-muted">
          Synthetic data. Foundry-native code running on a local emulator; not deployed to a Foundry stack.
        </footer>
      </div>
      <ActionDialog />
    </UiProvider>
  );
}
