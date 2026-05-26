"use client";

import React, { useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { UploadCloud, File, X, AlertCircle } from "lucide-react";
import { Button } from "@/components/ui/button";

interface FileDropZoneProps {
  onFilesSelected: (files: File[]) => void;
  maxSizeMB?: number;
  accept?: string;
  multiple?: boolean;
  className?: string;
}

export function FileDropZone({
  onFilesSelected,
  maxSizeMB = 10,
  accept = "*",
  multiple = true,
  className,
}: FileDropZoneProps) {
  const [isDragActive, setIsDragActive] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleDrag = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === "dragenter" || e.type === "dragover") {
      setIsDragActive(true);
    } else if (e.type === "dragleave") {
      setIsDragActive(false);
    }
  };

  const validateFiles = (files: FileList): File[] => {
    setError(null);
    const validFiles: File[] = [];
    const maxSizeBytes = maxSizeMB * 1024 * 1024;

    for (let i = 0; i < files.length; i++) {
      const file = files[i];
      if (!file) continue;
      if (file.size > maxSizeBytes) {
        setError(`File ${file.name} exceeds the ${maxSizeMB}MB size limit.`);
        continue;
      }
      validFiles.push(file);
      if (!multiple) break; // If not multiple, stop at first valid file
    }
    return validFiles;
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragActive(false);

    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      const validFiles = validateFiles(e.dataTransfer.files);
      if (validFiles.length > 0) {
        const updated = multiple ? [...selectedFiles, ...validFiles] : validFiles;
        setSelectedFiles(updated);
        onFilesSelected(updated);
      }
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      const validFiles = validateFiles(e.target.files);
      if (validFiles.length > 0) {
        const updated = multiple ? [...selectedFiles, ...validFiles] : validFiles;
        setSelectedFiles(updated);
        onFilesSelected(updated);
      }
    }
  };

  const removeFile = (index: number) => {
    const updated = selectedFiles.filter((_, i) => i !== index);
    setSelectedFiles(updated);
    onFilesSelected(updated);
  };

  const triggerInput = () => {
    fileInputRef.current?.click();
  };

  return (
    <div className={cn("space-y-4 w-full", className)}>
      <div
        onDragEnter={handleDrag}
        onDragOver={handleDrag}
        onDragLeave={handleDrag}
        onDrop={handleDrop}
        onClick={triggerInput}
        className={cn(
          "flex flex-col items-center justify-center border-2 border-dashed rounded-lg p-6 text-center cursor-pointer transition-all duration-200 select-none bg-card/20 min-h-[180px]",
          isDragActive
            ? "border-brand bg-brand/5 scale-[1.01]"
            : "border-zinc-200 dark:border-zinc-800 hover:border-brand/40 hover:bg-secondary/20"
        )}
      >
        <input
          ref={fileInputRef}
          type="file"
          className="hidden"
          accept={accept}
          multiple={multiple}
          onChange={handleFileChange}
        />
        
        <div className="flex h-10 w-10 items-center justify-center rounded-full bg-secondary text-muted-foreground border mb-3 shadow-inner">
          <UploadCloud className="h-5 w-5" />
        </div>

        <p className="text-sm font-semibold text-foreground mb-1">
          Drag & drop files here, or <span className="text-brand hover:underline">browse</span>
        </p>
        <p className="text-xs text-muted-foreground">
          Supports text, pdf, docx, json, csv (max {maxSizeMB}MB)
        </p>
      </div>

      {error && (
        <div className="flex items-start gap-2 text-rose-500 bg-rose-500/5 border border-rose-500/10 rounded-md p-3 text-xs leading-relaxed animate-fade-in-up">
          <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {selectedFiles.length > 0 && (
        <div className="space-y-2 border rounded-md p-3 bg-card max-h-[200px] overflow-y-auto scrollbar-thin animate-fade-in-up">
          <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wider mb-2">
            Selected Files ({selectedFiles.length})
          </p>
          {selectedFiles.map((file, idx) => (
            <div
              key={idx}
              className="flex items-center justify-between gap-3 text-sm p-1.5 rounded hover:bg-secondary/40 transition-colors duration-150"
            >
              <div className="flex items-center gap-2 min-w-0">
                <File className="h-4 w-4 text-muted-foreground shrink-0" />
                <span className="truncate font-medium">{file.name}</span>
                <span className="text-xs text-muted-foreground whitespace-nowrap shrink-0">
                  ({(file.size / 1024).toFixed(1)} KB)
                </span>
              </div>
              <Button
                variant="ghost"
                size="icon"
                className="h-6 w-6 rounded-full hover:bg-rose-500/10 hover:text-rose-500"
                onClick={(e) => {
                  e.stopPropagation();
                  removeFile(idx);
                }}
              >
                <X className="h-3.5 w-3.5" />
              </Button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
