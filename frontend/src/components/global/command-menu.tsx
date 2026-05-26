"use client"

import * as React from "react"
import { useRouter } from "next/navigation"
import {
  User,
  Search,
  LayoutDashboard,
  Plug,
  BarChart,
  GitMerge,
  Network,
  BookOpen,
  Webhook,
  MessageSquare,
  ShieldAlert
} from "lucide-react"

import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
  CommandShortcut,
} from "@/components/ui/command"
import { useSearchSuggestions } from "@/hooks/synapse"

export function CommandMenu() {
  const [open, setOpen] = React.useState(false)
  const [searchVal, setSearchVal] = React.useState("")
  const router = useRouter()

  const suggestionsQuery = useSearchSuggestions(searchVal)
  const suggestions = (suggestionsQuery.data as any)?.suggestions || []

  React.useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.key === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault()
        setOpen((open) => !open)
      }
    }

    document.addEventListener("keydown", down)
    return () => document.removeEventListener("keydown", down)
  }, [])

  const runCommand = React.useCallback((command: () => unknown) => {
    setOpen(false)
    setSearchVal("")
    command()
  }, [])

  return (
    <>
      <CommandDialog open={open} onOpenChange={setOpen}>
        <CommandInput
          placeholder="Type a command or search..."
          value={searchVal}
          onValueChange={setSearchVal}
        />
        <CommandList>
          <CommandEmpty>No results found.</CommandEmpty>
          {suggestions.length > 0 && (
            <>
              <CommandGroup heading="Suggestions">
                {suggestions.map((suggestion: string) => (
                  <CommandItem
                    key={suggestion}
                    value={suggestion}
                    onSelect={() => runCommand(() => router.push(`/synapse/search?q=${encodeURIComponent(suggestion)}`))}
                  >
                    <Search className="mr-2 h-4 w-4" />
                    <span>{suggestion}</span>
                  </CommandItem>
                ))}
              </CommandGroup>
              <CommandSeparator />
            </>
          )}
          <CommandGroup heading="Navigation">
            <CommandItem onSelect={() => runCommand(() => router.push("/synapse"))}>
              <LayoutDashboard className="mr-2 h-4 w-4" />
              <span>Dashboard</span>
            </CommandItem>
            <CommandItem onSelect={() => runCommand(() => router.push("/synapse/search"))}>
              <Search className="mr-2 h-4 w-4" />
              <span>Global Search</span>
            </CommandItem>
            <CommandItem onSelect={() => runCommand(() => router.push("/synapse/graph"))}>
              <Network className="mr-2 h-4 w-4" />
              <span>Knowledge Graph</span>
            </CommandItem>
          </CommandGroup>
          <CommandSeparator />
          <CommandGroup heading="Features">
            <CommandItem onSelect={() => runCommand(() => router.push("/synapse/connectors"))}>
              <Plug className="mr-2 h-4 w-4" />
              <span>Connectors</span>
            </CommandItem>
            <CommandItem onSelect={() => runCommand(() => router.push("/synapse/conflicts"))}>
              <GitMerge className="mr-2 h-4 w-4" />
              <span>Conflicts</span>
            </CommandItem>
            <CommandItem onSelect={() => runCommand(() => router.push("/synapse/analytics"))}>
              <BarChart className="mr-2 h-4 w-4" />
              <span>Analytics</span>
            </CommandItem>
            <CommandItem onSelect={() => runCommand(() => router.push("/synapse/decisions"))}>
              <GitMerge className="mr-2 h-4 w-4" />
              <span>Decisions</span>
            </CommandItem>
          </CommandGroup>
          <CommandSeparator />
          <CommandGroup heading="Management">
            <CommandItem onSelect={() => runCommand(() => router.push("/synapse/documents"))}>
              <BookOpen className="mr-2 h-4 w-4" />
              <span>Documents</span>
            </CommandItem>
            <CommandItem onSelect={() => runCommand(() => router.push("/synapse/webhooks"))}>
              <Webhook className="mr-2 h-4 w-4" />
              <span>Webhooks</span>
            </CommandItem>
            <CommandItem onSelect={() => runCommand(() => router.push("/synapse/conversations"))}>
              <MessageSquare className="mr-2 h-4 w-4" />
              <span>Conversations</span>
            </CommandItem>
          </CommandGroup>
          <CommandSeparator />
          <CommandGroup heading="Settings">
            <CommandItem onSelect={() => runCommand(() => router.push("/synapse/settings"))}>
              <User className="mr-2 h-4 w-4" />
              <span>User Settings</span>
              <CommandShortcut>⌘S</CommandShortcut>
            </CommandItem>
            <CommandItem onSelect={() => runCommand(() => router.push("/synapse/admin"))}>
              <ShieldAlert className="mr-2 h-4 w-4" />
              <span>Admin Panel</span>
            </CommandItem>
          </CommandGroup>
        </CommandList>
      </CommandDialog>
    </>
  )
}
