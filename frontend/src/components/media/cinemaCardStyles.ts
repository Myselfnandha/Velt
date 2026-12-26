export const CINEMA_CARD_DENSITY_STYLES = {
  fit: {
    body: 'p-1.5 sm:p-2 gap-1',
    title: 'text-xs',
    actionRow: 'gap-1 pt-1',
    actionBtn: 'h-6.5 text-[11px] px-1 flex-1 min-w-0 gap-1 font-medium transition-colors cursor-pointer',
    actionIcon: 'w-3 h-3 shrink-0',
    moreBtn: 'h-6.5 w-6 shrink-0 p-0',
  },
  dense: {
    body: 'p-2 gap-1.5',
    title: 'text-[13px]',
    actionRow: 'gap-1.5 pt-1.5',
    actionBtn: 'h-7 sm:h-7.5 text-xs px-1.5 sm:px-2 flex-1 min-w-0 gap-1 font-medium transition-colors cursor-pointer',
    actionIcon: 'w-3.5 h-3.5 shrink-0',
    moreBtn: 'h-7 sm:h-7.5 w-7 shrink-0 p-0',
  },
  large: {
    body: 'p-2.5 sm:p-3 gap-1.5',
    title: 'text-sm sm:text-[13px]',
    actionRow: 'gap-1.5 pt-1.5',
    actionBtn: 'h-7 sm:h-7.5 text-xs px-2 flex-1 min-w-0 gap-1 font-medium transition-colors cursor-pointer',
    actionIcon: 'w-3.5 h-3.5 shrink-0',
    moreBtn: 'h-7 sm:h-7.5 w-7 sm:w-7.5 shrink-0 p-0',
  },
} as const;
