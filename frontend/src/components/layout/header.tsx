"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAuth } from "@/hooks";
import { Button } from "@/components/ui";
import { ThemeToggle } from "@/components/theme";
import { LanguageSwitcherCompact } from "@/components/language-switcher";
import { APP_NAME, ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import { LogOut, Menu } from "lucide-react";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui";
import { useSidebarStore } from "@/stores";
import { synapseNavigation } from "./navigation-config";

export function Header() {
  const { user, isAuthenticated, logout } = useAuth();
  const { toggle } = useSidebarStore();
  const pathname = usePathname();
  const visibleNav = synapseNavigation.filter(
    (item) => !item.adminOnly || user?.role === "admin",
  );

  return (
    <header className="bg-background/95 supports-[backdrop-filter]:bg-background/60 sticky top-0 z-40 w-full border-b backdrop-blur">
      <div className="flex min-h-14 flex-col gap-3 px-3 py-3 sm:px-6">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-1 sm:gap-4">
            <Button variant="ghost" size="sm" className="h-10 w-10 p-0 md:hidden" onClick={toggle}>
              <Menu className="h-5 w-5" />
              <span className="sr-only">Toggle menu</span>
            </Button>

            <Link href={ROUTES.SYNAPSE_HOME} className="text-sm font-bold tracking-tight sm:text-base">
              {APP_NAME}
            </Link>
          </div>

          <div className="flex items-center gap-2 sm:gap-3">
            <LanguageSwitcherCompact />
            <ThemeToggle />
            {isAuthenticated ? (
              <>
                <Button variant="ghost" size="sm" asChild className="h-10 px-2 sm:px-3">
                  <Link href={ROUTES.SYNAPSE_HOME} className="flex items-center gap-2">
                    <Avatar className="h-6 w-6">
                      {user?.avatar_url && (
                        <AvatarImage src={`/api/users/avatar/${user.id}`} alt={user.email} />
                      )}
                      <AvatarFallback className="bg-brand/10 text-brand text-[10px]">
                        {user?.email?.substring(0, 2).toUpperCase() || "U"}
                      </AvatarFallback>
                    </Avatar>
                    <span className="hidden max-w-32 truncate sm:inline">{user?.email}</span>
                  </Link>
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={logout}
                  className="h-10 w-10 p-0 sm:w-auto sm:px-3"
                >
                  <LogOut className="h-4 w-4" />
                  <span className="sr-only sm:not-sr-only sm:ml-2">Logout</span>
                </Button>
              </>
            ) : (
              <>
                <Button variant="ghost" size="sm" asChild className="h-10">
                  <Link href={ROUTES.LOGIN}>Login</Link>
                </Button>
                <Button size="sm" asChild className="h-10">
                  <Link href={ROUTES.REGISTER}>Register</Link>
                </Button>
              </>
            )}
          </div>
        </div>

        <div className="hidden min-w-0 items-center gap-3 overflow-x-auto pb-1 md:flex">
          <nav className="flex items-center gap-1">
            {visibleNav.map((item) => {
              const isActive = pathname?.startsWith(item.href);
              return (
                <Link
                  key={item.name}
                  href={item.href}
                  aria-current={isActive ? "page" : undefined}
                  className={cn(
                    "flex shrink-0 items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
                    isActive
                      ? "bg-brand/12 text-foreground"
                      : "text-muted-foreground hover:bg-secondary/60 hover:text-foreground",
                  )}
                >
                  <item.icon className="h-3.5 w-3.5" />
                  {item.name}
                </Link>
              );
            })}
          </nav>
        </div>
      </div>
    </header>
  );
}
