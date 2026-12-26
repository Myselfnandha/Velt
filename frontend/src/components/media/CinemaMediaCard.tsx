import React from 'react';
import { Clapperboard } from 'lucide-react';
import { CINEMA_CARD_DENSITY_STYLES } from './cinemaCardStyles';

export type CinemaCardDensity = 'large' | 'dense' | 'fit';

export interface CinemaMediaCardProps {
  thumbUrl?: string;
  fallback?: React.ReactNode;
  topLeftBadges?: React.ReactNode;
  topRightBadges?: React.ReactNode;
  bottomLeftBadge?: React.ReactNode;
  bottomRightBadge?: React.ReactNode;
  /** Optional watch progress percent (0-100) rendered as a bottom bar on thumbnail. */
  progressPercent?: number;
  progressTitle?: string;
  /** Optional custom hover overlay on the thumbnail. */
  hoverOverlay?: React.ReactNode;
  onThumbClick?: () => void;
  thumbAriaLabel?: string;
  onThumbKeyDown?: React.KeyboardEventHandler<HTMLDivElement>;
  title: string;
  titleAttr?: string;
  onTitleClick?: () => void;
  /** Optional extra content rendered directly below the title (e.g. Cinema all-chats badges). */
  extraMeta?: React.ReactNode;
  /** Bottom action row buttons. */
  actions?: React.ReactNode;
  density?: CinemaCardDensity;
  tone?: 'default' | 'muted' | 'upgraded';
  selected?: boolean;
  selectionMode?: boolean;
  dataDateGroup?: string;
  role?: React.AriaRole;
  ariaChecked?: boolean;
  onClickCapture?: React.MouseEventHandler<HTMLDivElement>;
  style?: React.CSSProperties;
  className?: string;
}

/**
 * Unified media card matching CinemaView's exact visual design tokens:
 * edge-to-edge 16:9 thumbnail, gradient/hover overlays, corner badges,
 * optional watch progress bar, and density-aware body/action layout.
 */
export function CinemaMediaCard({
  thumbUrl,
  fallback,
  topLeftBadges,
  topRightBadges,
  bottomLeftBadge,
  bottomRightBadge,
  progressPercent,
  progressTitle,
  hoverOverlay,
  onThumbClick,
  thumbAriaLabel,
  onThumbKeyDown,
  title,
  titleAttr,
  onTitleClick,
  extraMeta,
  actions,
  density = 'dense',
  tone = 'default',
  selected = false,
  selectionMode = false,
  dataDateGroup,
  role,
  ariaChecked,
  onClickCapture,
  style,
  className = '',
}: CinemaMediaCardProps): React.ReactElement {
  const cardDensity = CINEMA_CARD_DENSITY_STYLES[density] ?? CINEMA_CARD_DENSITY_STYLES.dense;

  const toneBorderClass = selected
    ? 'border-primary ring-2 ring-primary/40 bg-primary/10'
    : selectionMode
      ? 'border-border/80 hover:border-primary/70 hover:bg-primary/5'
      : tone === 'muted'
        ? 'border-border/40 bg-card/60 hover:border-border/60 opacity-65'
        : tone === 'upgraded'
          ? 'border-emerald-500/40 bg-emerald-500/5 hover:border-emerald-500/60'
          : 'border-border/70 hover:border-primary/50';

  const isThumbInteractive = Boolean(onThumbClick || onThumbKeyDown);
  const clampedProgress =
    typeof progressPercent === 'number' && progressPercent > 0
      ? Math.min(100, progressPercent)
      : 0;
  const progressColor =
    clampedProgress >= 80
      ? 'bg-emerald-400'
      : clampedProgress >= 40
        ? 'bg-amber-400'
        : 'bg-sky-400';

  return (
    <div
      data-date-group={dataDateGroup}
      onClickCapture={onClickCapture}
      role={role}
      aria-checked={ariaChecked}
      style={{ contain: 'layout style paint', ...style }}
      className={`group relative rounded-2xl border bg-card/95 overflow-hidden shadow-xs transition-colors duration-150 ease-out flex flex-col justify-between cinema-media-card ${
        selectionMode ? 'cursor-pointer select-none' : ''
      } ${toneBorderClass} ${className}`.trim()}
    >
      <div
        role={isThumbInteractive ? 'button' : undefined}
        tabIndex={isThumbInteractive ? 0 : undefined}
        aria-label={
          isThumbInteractive
            ? thumbAriaLabel ?? (selectionMode ? `Toggle selection for ${title}` : `Play ${title}`)
            : undefined
        }
        onKeyDown={onThumbKeyDown}
        onClick={onThumbClick}
        className={`relative aspect-video bg-zinc-950/90 overflow-hidden flex items-center justify-center shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary${
          onThumbClick ? ' cursor-pointer' : ''
        }`}
      >
        <div className="absolute inset-0 flex items-center justify-center bg-gradient-to-br from-zinc-900 via-zinc-950 to-zinc-900 pointer-events-none z-0">
          {fallback ?? <Clapperboard className="w-8 h-8 text-primary/30" />}
        </div>

        {thumbUrl && (
          <img
            key={thumbUrl}
            src={thumbUrl}
            alt=""
            aria-hidden="true"
            loading="lazy"
            decoding="async"
            className="relative z-[1] w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
            onError={(e) => {
              (e.currentTarget as HTMLElement).style.display = 'none';
            }}
          />
        )}

        <div className="absolute inset-0 bg-gradient-to-t from-black/85 via-black/20 to-transparent pointer-events-none z-10" />
        <div className="absolute inset-0 bg-black/50 opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none z-20" />

        {hoverOverlay}

        {(topLeftBadges || topRightBadges) && (
          <div className="absolute top-2.5 left-2.5 right-2.5 flex items-center justify-between gap-1.5 z-40">
            <div className="flex items-center gap-1 flex-wrap min-w-0">
              {topLeftBadges}
            </div>
            {topRightBadges && (
              <div className="flex items-center gap-1 shrink-0">
                {topRightBadges}
              </div>
            )}
          </div>
        )}

        {(bottomLeftBadge || bottomRightBadge) && (
          <div className="absolute bottom-2.5 left-2.5 right-2.5 text-[10px] flex items-center justify-between z-20">
            {bottomLeftBadge ?? <span />}
            {bottomRightBadge}
          </div>
        )}

        {clampedProgress > 0 && (
          <div className="absolute bottom-0 left-0 right-0 h-1.5 bg-black/70 z-20 overflow-hidden">
            <div
              className={`${progressColor} h-full rounded-r transition-[width] duration-150 ease-out`}
              style={{ width: `${Math.max(5, clampedProgress)}%` }}
              title={progressTitle ?? `Watched: ${Math.round(clampedProgress)}%`}
            />
          </div>
        )}
      </div>

      <div className={`${cardDensity.body} flex-1 flex flex-col justify-between`}>
        <div>
          <div className="flex items-center justify-between gap-1.5 min-w-0">
            {onTitleClick ? (
              <button
                type="button"
                className={`text-left ${cardDensity.title} font-semibold text-foreground line-clamp-1 leading-tight hover:text-primary transition-colors cursor-pointer min-w-0 flex-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded-sm`}
                title={titleAttr ?? title}
                onClick={onTitleClick}
              >
                {title}
              </button>
            ) : (
              <div
                className={`text-left ${cardDensity.title} font-semibold text-foreground line-clamp-1 leading-tight min-w-0 flex-1`}
                title={titleAttr ?? title}
              >
                {title}
              </div>
            )}
          </div>
          {extraMeta}
        </div>

        {actions && (
          <div className={`flex items-center ${cardDensity.actionRow} border-t border-border/40`}>
            {actions}
          </div>
        )}
      </div>
    </div>
  );
}
