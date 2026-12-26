import React from 'react';
import { Calendar, Film, Play } from 'lucide-react';

export interface MediaCardGridProps {
  children: React.ReactNode;
  /** Override responsive grid column/gap classes. */
  className?: string;
}

/**
 * Responsive media card grid container used across Cinema and Sniffer.
 */
export function MediaCardGrid({
  children,
  className = 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3',
}: MediaCardGridProps): React.ReactElement {
  return <div className={className}>{children}</div>;
}

export interface MediaGridCardProps {
  /** Thumbnail image URL. Gracefully hides on load error, revealing fallback. */
  thumbUrl?: string;
  /** Fallback node rendered inside the 16:9 thumbnail frame behind the image. */
  fallback?: React.ReactNode;
  /** Badges rendered in the top-left corner of the thumbnail. */
  topLeftBadges?: React.ReactNode;
  /** Badges rendered in the top-right corner of the thumbnail. */
  topRightBadges?: React.ReactNode;
  /** Badge rendered in the bottom-right corner of the thumbnail (e.g. duration or status). */
  bottomRightBadge?: React.ReactNode;
  /** Custom overlay rendered on hover. If omitted and `onThumbClick` is set, shows a centered play button. */
  hoverOverlay?: React.ReactNode;
  /** Click handler for the default hover play button. */
  onThumbClick?: () => void;
  /** Accessible label for the default hover play button. */
  playLabel?: string;
  /** Tooltip title for the default hover play button. */
  playTitle?: string;
  /** Primary title displayed below the thumbnail. */
  title: string;
  /** Optional tooltip title attribute for the title element (defaults to `title`). */
  titleAttr?: string;
  /** Click handler for the title button. */
  onTitleClick?: () => void;
  /** Optional action rendered to the right of the title (e.g. dismiss button or checkbox). */
  topRightAction?: React.ReactNode;
  /** Left metadata item (e.g. formatted file size). */
  metaLeft?: React.ReactNode;
  /** Right metadata item (e.g. date string, styled with green primary accent when a string). */
  metaRight?: React.ReactNode;
  /** Optional extra metadata node rendered below the meta row (e.g. chat badges). */
  extraMeta?: React.ReactNode;
  /** Bottom button/action row rendered after a subtle top divider. */
  actions?: React.ReactNode;
  /** Visual selection highlight state. */
  selected?: boolean;
  /** Whether card is in multi-selection mode. */
  selectionMode?: boolean;
  /** Optional ARIA role (e.g. 'checkbox' in selection mode). */
  role?: React.AriaRole;
  /** Optional ARIA checked state. */
  ariaChecked?: boolean;
  /** Optional capture-phase click handler (used by Cinema selection mode). */
  onClickCapture?: React.MouseEventHandler<HTMLDivElement>;
  /** Optional inline style (e.g. contentVisibility hints). */
  style?: React.CSSProperties;
  /** Optional extra classes on the outer card wrapper. */
  className?: string;
  /** Optional visual tone preset. */
  tone?: 'default' | 'muted' | 'upgraded';
}

/**
 * Shared dark-themed 16:9 media card matching Cinema and Sniffer design tokens.
 */
export function MediaGridCard({
  thumbUrl,
  fallback,
  topLeftBadges,
  topRightBadges,
  bottomRightBadge,
  hoverOverlay,
  onThumbClick,
  playLabel,
  playTitle,
  title,
  titleAttr,
  onTitleClick,
  topRightAction,
  metaLeft,
  metaRight,
  extraMeta,
  actions,
  selected = false,
  selectionMode = false,
  role,
  ariaChecked,
  onClickCapture,
  style,
  className = '',
  tone = 'default',
}: MediaGridCardProps): React.ReactElement {
  const toneBorderClass = selected
    ? 'border-primary ring-2 ring-primary/40 bg-primary/10'
    : selectionMode
      ? 'border-border/80 bg-background/85 hover:bg-accent/55 hover:border-primary/70 hover:bg-primary/5'
      : tone === 'muted'
        ? 'border-border/40 bg-background/60 hover:bg-accent/40 opacity-65'
        : tone === 'upgraded'
          ? 'border-emerald-500/40 bg-emerald-500/5 hover:bg-accent/40 hover:border-emerald-500/60'
          : 'border-border/60 bg-background/85 hover:bg-accent/55 hover:border-primary/40';

  return (
    <div
      onClickCapture={onClickCapture}
      role={role}
      aria-checked={ariaChecked}
      style={style}
      className={`relative h-full rounded-xl border p-2.5 transition-colors duration-150 ease-out flex flex-col justify-between shadow-xs group ${
        selectionMode ? 'cursor-pointer select-none' : ''
      } ${toneBorderClass} ${className}`.trim()}
    >
      <div className="relative aspect-video rounded-lg overflow-hidden bg-zinc-950 flex items-center justify-center">
        <div className="absolute inset-0 flex items-center justify-center bg-zinc-900 pointer-events-none z-0">
          {fallback ?? <Film className="w-6 h-6 text-zinc-600" />}
        </div>

        {thumbUrl && (
          <img
            key={thumbUrl}
            src={thumbUrl}
            alt=""
            aria-hidden="true"
            loading="lazy"
            decoding="async"
            className="relative z-[1] w-full h-full object-cover transition-transform group-hover:scale-105 duration-300"
            onError={(e) => {
              e.currentTarget.style.display = 'none';
            }}
          />
        )}

        {topLeftBadges && (
          <div className="absolute top-1.5 left-1.5 z-10 flex items-center gap-1 flex-wrap">
            {topLeftBadges}
          </div>
        )}

        {topRightBadges && (
          <div className="absolute top-1.5 right-1.5 z-30 flex items-center gap-1">
            {topRightBadges}
          </div>
        )}

        {bottomRightBadge && (
          <div className="absolute bottom-1.5 right-1.5 z-10">
            {bottomRightBadge}
          </div>
        )}

        {hoverOverlay ??
          (onThumbClick ? (
            <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 transition-opacity flex items-center justify-center z-20 pointer-events-none">
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  onThumbClick();
                }}
                aria-label={playLabel ?? `Play ${title}`}
                title={playTitle ?? `Play ${title}`}
                className="w-9 h-9 rounded-full bg-primary text-primary-foreground flex items-center justify-center shadow-lg group-hover:scale-110 transition-transform cursor-pointer pointer-events-auto"
              >
                <Play className="w-4 h-4 fill-current ml-0.5" />
              </button>
            </div>
          ) : null)}
      </div>

      <div className="pt-2 space-y-1.5 flex-1 flex flex-col justify-between">
        <div>
          <div className="flex items-center justify-between gap-1.5">
            {onTitleClick ? (
              <button
                type="button"
                onClick={onTitleClick}
                className="text-left text-xs font-semibold text-foreground line-clamp-1 hover:text-primary transition-colors cursor-pointer min-w-0 flex-1"
                title={titleAttr ?? title}
              >
                {title}
              </button>
            ) : (
              <div
                className="text-left text-xs font-semibold text-foreground line-clamp-1 min-w-0 flex-1"
                title={titleAttr ?? title}
              >
                {title}
              </div>
            )}
            {topRightAction && <div className="shrink-0 flex items-center">{topRightAction}</div>}
          </div>

          {(metaLeft || metaRight) && (
            <div className="flex items-center justify-between text-[10px] text-muted-foreground font-mono mt-1 gap-1.5">
              <span className="truncate">{metaLeft}</span>
              {typeof metaRight === 'string' ? (
                <span className="flex items-center gap-1 text-primary truncate shrink-0">
                  <Calendar className="w-2.5 h-2.5 shrink-0" />
                  {metaRight}
                </span>
              ) : (
                metaRight
              )}
            </div>
          )}

          {extraMeta}
        </div>

        {actions && (
          <div className="flex items-center gap-1.5 pt-1.5 border-t border-border/40">
            {actions}
          </div>
        )}
      </div>
    </div>
  );
}
