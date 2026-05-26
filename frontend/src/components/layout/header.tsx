"use client";

import Link from "next/link";

import { Button } from "@/components/ui";
import { ThemeToggle } from "@/components/theme";
import { LanguageSwitcherCompact } from "@/components/language-switcher";
import { APP_NAME, ROUTES } from "@/lib/constants";
import { Menu, Sparkles } from "lucide-react";
import { useSidebarStore } from "@/stores";
import { Breadcrumb } from "./breadcrumb";

export function Header() {
  const { toggle } = useSidebarStore();

  return (
    <header className="bg-card/80 supports-[backdrop-filter]:bg-card/50 sticky top-0 z-40 w-full border-b backdrop-blur h-12 flex items-center shrink-0">
      <div className="flex w-full items-center justify-between px-4 sm:px-6">
        <div className="flex items-center gap-3 min-w-0">
          {/* Hamburger menu for mobile/tablet */}
          <Button
            variant="ghost"
            size="sm"
            className="h-8 w-8 p-0 lg:hidden hover:bg-secondary"
            onClick={toggle}
          >
            <Menu className="h-4.5 w-4.5" />
            <span className="sr-only">Toggle menu</span>
          </Button>

          {/* Logo only on mobile */}
          <div className="lg:hidden flex items-center gap-1.5 font-bold tracking-tight">
            <Sparkles className="h-4.5 w-4.5 text-brand" />
            <Link href={ROUTES.SYNAPSE_HOME} className="text-sm font-extrabold tracking-tight">
              {APP_NAME}
            </Link>
          </div>

          {/* Breadcrumb on desktop */}
          <div className="hidden lg:block min-w-0">
            <Breadcrumb />
          </div>
        </div>

        {/* Global Controls */}
        <div className="flex items-center gap-3 shrink-0">
          <LanguageSwitcherCompact />
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}
