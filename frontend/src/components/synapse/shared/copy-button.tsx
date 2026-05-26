"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Copy, Check } from "lucide-react";
import { toast } from "sonner";

interface CopyButtonProps {
  value: string;
  className?: string;
  variant?: "ghost" | "outline" | "secondary" | "link" | "default";
  size?: "default" | "sm" | "lg" | "icon";
  showText?: boolean;
}

export function CopyButton({
  value,
  className,
  variant = "ghost",
  size = "icon",
  showText = false,
}: CopyButtonProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async (e: React.MouseEvent) => {
    e.preventDefault();
    e.stopPropagation();
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      toast.success("Copied to clipboard");
      setTimeout(() => setCopied(false), 2000);
    } catch {
      toast.error("Failed to copy to clipboard");
    }
  };

  return (
    <Button
      variant={variant}
      size={size}
      onClick={handleCopy}
      className={cn(
        "h-8 text-muted-foreground hover:text-foreground transition-all duration-200",
        showText && "w-auto px-3 gap-1.5",
        copied && "text-emerald-500 hover:text-emerald-500",
        className
      )}
    >
      {copied ? (
        <Check className="h-3.5 w-3.5 shrink-0 animate-scale-up" />
      ) : (
        <Copy className="h-3.5 w-3.5 shrink-0" />
      )}
      {showText && <span>{copied ? "Copied" : "Copy"}</span>}
    </Button>
  );
}
