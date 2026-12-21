import * as React from 'react';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { cn } from 'cn';

export interface InlineSelectOption<T extends string = string> {
  value: T;
  label: string;
}

interface InlineSelectProps<T extends string = string> {
  value: T;
  onValueChange: (value: T) => void;
  options: readonly InlineSelectOption<T>[];
  ariaLabel: string;
  triggerClassName?: string;
}

/** Compact borderless Radix Select control aligned cleanly inside pill wrappers. */
export function InlineSelect<T extends string = string>({
  value,
  onValueChange,
  options,
  ariaLabel,
  triggerClassName,
}: InlineSelectProps<T>): React.ReactElement {
  return (
    <Select value={value} onValueChange={(next) => onValueChange(next as T)}>
      <SelectTrigger
        size="sm"
        aria-label={ariaLabel}
        className={cn(
          'h-auto data-[size=sm]:h-auto border-0 p-0 gap-1 bg-transparent dark:bg-transparent hover:bg-transparent dark:hover:bg-transparent shadow-none text-xs font-medium text-foreground focus-visible:ring-0 cursor-pointer [&_svg]:size-3',
          triggerClassName
        )}
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent position="popper" align="end" className="min-w-[140px]">
        {options.map((opt) => (
          <SelectItem key={opt.value} value={opt.value} className="text-xs cursor-pointer">
            {opt.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
