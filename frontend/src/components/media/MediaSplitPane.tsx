import React, { useEffect, useImperativeHandle, useRef } from 'react';

export interface MediaSplitPaneProps {
  /** Header content rendered at the top of the left selector pane. */
  leftHeader: React.ReactNode;
  /** Scrollable list items rendered inside the left selector pane. */
  leftItems: React.ReactNode;
  /** Main content rendered inside the right pane. */
  rightContent: React.ReactNode;
  /** Whenever this value changes, the right pane scrollTop resets to 0. */
  resetScrollKey?: string | number | null;
  /** Optional class name on the outer split container. */
  className?: string;
  /** Optional width classes for the left pane on desktop. Defaults to 'lg:w-64 xl:w-72 2xl:w-80'. */
  leftWidthClassName?: string;
  /** Optional extra classes for the left pane container. */
  leftClassName?: string;
  /** Optional extra classes for the right pane container. */
  rightClassName?: string;
  /** Optional extra classes for the scrollable inner list in the left pane. */
  leftListClassName?: string;
  /**
   * When true (default), fills available flex parent height on lg+ with independent
   * scrolling on both panes and zero double scrollbars (Cinema mode).
   * When false, uses natural bounded height on desktop (Sniffer mode).
   */
  fillHeight?: boolean;
  /** Optional ref forwarded to the right pane scroll container. */
  rightPaneRef?: React.Ref<HTMLDivElement>;
}

/**
 * Shared responsive 2-pane layout used by Cinema (Movies, Web Series) and Sniffer (Auto Watch).
 * Stacks cleanly on `< lg` and provides independent scrollable panes on `lg+`.
 */
export function MediaSplitPane({
  leftHeader,
  leftItems,
  rightContent,
  resetScrollKey,
  className = '',
  leftWidthClassName = 'lg:w-64 xl:w-72 2xl:w-80',
  leftClassName = '',
  rightClassName = '',
  leftListClassName = '',
  fillHeight = true,
  rightPaneRef,
}: MediaSplitPaneProps): React.ReactElement {
  const internalRightRef = useRef<HTMLDivElement | null>(null);

  useImperativeHandle(rightPaneRef, () => internalRightRef.current as HTMLDivElement, []);

  useEffect(() => {
    if (internalRightRef.current) {
      internalRightRef.current.scrollTop = 0;
    }
  }, [resetScrollKey]);

  const outerClasses = fillHeight
    ? 'flex flex-col lg:flex-row gap-4 lg:gap-3 items-start lg:items-stretch w-full lg:flex-1 lg:min-h-0 lg:overflow-hidden'
    : 'flex flex-col lg:flex-row gap-4 lg:gap-5 items-start w-full min-h-0';

  const leftPaneClasses = fillHeight
    ? `w-full ${leftWidthClassName} shrink-0 flex flex-col lg:h-full lg:min-h-0 lg:overflow-hidden space-y-2 p-3 rounded-2xl border border-border/70 bg-card/90 shadow-xs`
    : `w-full ${leftWidthClassName} shrink-0 flex flex-col min-h-0 space-y-2 p-3 rounded-2xl border border-border/70 bg-card/75 backdrop-blur-md shadow-xs`;

  const leftListClasses = fillHeight
    ? 'space-y-1.5 max-h-[320px] lg:max-h-none lg:flex-1 lg:min-h-0 overflow-y-auto scrollbar-thin pr-1'
    : 'space-y-1.5 max-h-[320px] lg:max-h-[calc(100vh-210px)] overflow-y-auto scrollbar-thin pr-1';

  const rightPaneClasses = fillHeight
    ? 'flex-1 min-w-0 w-full rounded-2xl border border-border/80 bg-card/95 p-4 sm:p-5 shadow-xs space-y-4 lg:h-full lg:min-h-0 lg:overflow-y-auto scrollbar-thin cinema-scroll-smooth'
    : 'flex-1 min-w-0 w-full rounded-2xl border border-border/80 bg-card/85 backdrop-blur-md p-4 sm:p-5 shadow-sm space-y-4 lg:max-h-[calc(100vh-190px)] lg:overflow-y-auto scrollbar-thin';

  return (
    <div className={`${outerClasses} ${className}`.trim()}>
      <div className={`${leftPaneClasses} ${leftClassName}`.trim()}>
        <div className="shrink-0 flex items-center justify-between pb-2 border-b border-border/40 px-1 gap-2">
          {leftHeader}
        </div>
        <div className={`${leftListClasses} ${leftListClassName}`.trim()}>
          {leftItems}
        </div>
      </div>

      <div ref={internalRightRef} className={`${rightPaneClasses} ${rightClassName}`.trim()}>
        {rightContent}
      </div>
    </div>
  );
}
