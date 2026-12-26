import React from 'react';
import { Clapperboard } from 'lucide-react';

export interface MediaCollectionListItemProps {
  /** Whether this collection/show item is currently selected. */
  selected: boolean;
  /** Click handler to select this item. */
  onClick: () => void;
  /** Primary display title (truncated to 1 line). */
  title: string;
  /** Optional tooltip title attribute. */
  titleAttr?: string;
  /** Optional thumbnail URL. Hides gracefully on load error, revealing fallback. */
  thumbUrl?: string;
  /** Fallback node displayed behind the thumbnail (e.g. initials span or icon). */
  fallback?: React.ReactNode;
  /** Metadata fragments rendered with bullet separators before `accentDate`. */
  metaParts?: ReadonlyArray<React.ReactNode>;
  /** Optional date string rendered with green primary accent styling. */
  accentDate?: string | null;
  /** Optional status dot or badge rendered inline beside the title. */
  statusIndicator?: React.ReactNode;
  /** Optional extra content rendered below the metadata row (e.g. chat badges). */
  extra?: React.ReactNode;
  /** Optional extra classes on the button element. */
  className?: string;
}

/**
 * Rounded selector item for the left pane of `MediaSplitPane`.
 * Shows a thumbnail/fallback box, bold truncated title, metadata row with optional
 * green accent date, optional status indicator, and green border/ring/tint when selected.
 */
export function MediaCollectionListItem({
  selected,
  onClick,
  title,
  titleAttr,
  thumbUrl,
  fallback,
  metaParts,
  accentDate,
  statusIndicator,
  extra,
  className = '',
}: MediaCollectionListItemProps): React.ReactElement {
  const validMetaParts = (metaParts ?? []).filter(
    (part) => part !== null && part !== undefined && part !== false && part !== '',
  );

  return (
    <button
      type="button"
      onClick={onClick}
      title={titleAttr ?? title}
      aria-pressed={selected}
      className={`w-full text-left p-2.5 rounded-xl border transition-colors duration-150 ease-out cursor-pointer flex items-center gap-2.5 ${
        selected
          ? 'border-primary bg-primary/10 ring-1 ring-primary/40 text-foreground'
          : 'border-border/60 hover:bg-muted/40 text-muted-foreground hover:text-foreground'
      } ${className}`.trim()}
    >
      <div className="relative w-10 h-10 rounded-lg overflow-hidden bg-zinc-950 border border-border/60 shrink-0 flex items-center justify-center">
        <div className="flex items-center justify-center w-full h-full z-0">
          {fallback ?? <Clapperboard className="w-5 h-5 text-primary/50" />}
        </div>
        {thumbUrl && (
          <img
            key={thumbUrl}
            src={thumbUrl}
            alt=""
            aria-hidden="true"
            loading="lazy"
            decoding="async"
            className="absolute inset-0 z-[1] w-full h-full object-cover"
            onError={(e) => {
              e.currentTarget.style.display = 'none';
            }}
          />
        )}
      </div>

      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1.5 min-w-0">
          <div className="text-xs font-semibold truncate text-foreground leading-snug flex-1 min-w-0">
            {title}
          </div>
          {statusIndicator && <div className="shrink-0 flex items-center">{statusIndicator}</div>}
        </div>

        {(validMetaParts.length > 0 || accentDate) && (
          <div className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[10px] text-muted-foreground mt-0.5 font-mono">
            {validMetaParts.map((part, idx) => (
              <React.Fragment key={idx}>
                {idx > 0 && <span aria-hidden="true">•</span>}
                <span className="whitespace-nowrap">{part}</span>
              </React.Fragment>
            ))}
            {accentDate && (
              <>
                {validMetaParts.length > 0 && <span aria-hidden="true">•</span>}
                <span className="text-primary truncate whitespace-nowrap">{accentDate}</span>
              </>
            )}
          </div>
        )}

        {extra}
      </div>
    </button>
  );
}
