"use client";

import { useState } from "react";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Label } from "@/components/ui/label";
import { CheckCircle2 } from "lucide-react";

interface ResolveDialogProps {
  isOpen: boolean;
  onClose: () => void;
  onConfirm: (resolutionType: string, note: string) => void;
  isPending: boolean;
}

export function ResolveDialog({ isOpen, onClose, onConfirm, isPending }: ResolveDialogProps) {
  const [resolutionType, setResolutionType] = useState("source_a_wins");
  const [note, setNote] = useState("");

  const handleResolve = () => {
    onConfirm(resolutionType, note);
    setNote("");
  };

  return (
    <Dialog open={isOpen} onOpenChange={onClose}>
      <DialogContent className="sm:max-w-[425px]">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <CheckCircle2 className="h-5 w-5 text-brand" />
            <span>Resolve Conflict</span>
          </DialogTitle>
        </DialogHeader>

        <div className="space-y-4 py-4 select-none">
          <div className="space-y-2">
            <Label htmlFor="resolution-type" className="text-xs font-semibold text-muted-foreground">
              Resolution Strategy
            </Label>
            <Select value={resolutionType} onValueChange={setResolutionType}>
              <SelectTrigger id="resolution-type" className="w-full">
                <SelectValue placeholder="Select strategy" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="source_a_wins">Use Source A Version</SelectItem>
                <SelectItem value="source_b_wins">Use Source B Version</SelectItem>
                <SelectItem value="merged">Create Merged Version</SelectItem>
                <SelectItem value="manual_override">Manual Override</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div className="space-y-2">
            <Label htmlFor="resolution-note" className="text-xs font-semibold text-muted-foreground">
              Justification Note
            </Label>
            <Textarea
              id="resolution-note"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="Explain why this resolution is correct..."
              rows={4}
              className="resize-none"
            />
          </div>
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={isPending}>
            Cancel
          </Button>
          <Button onClick={handleResolve} disabled={isPending || !note.trim()}>
            {isPending ? "Resolving..." : "Confirm Resolution"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
