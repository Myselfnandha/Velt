import React, { useMemo, useState } from 'react';
import type { ChatItem } from '@/types';
import { Input } from '@/components/ui/input';
import { Bookmark, Forward, Search, Send, X } from 'lucide-react';

interface ChatForwardModalProps {
  chats: ChatItem[];
  sourceChatId: string | number;
  forwarding: boolean;
  onSelectTarget: (targetChatId: string | number, targetName: string) => void;
  onClose: () => void;
}

export const ChatForwardModal: React.FC<ChatForwardModalProps> = ({
  chats,
  sourceChatId,
  forwarding,
  onSelectTarget,
  onClose,
}) => {
  const [query, setQuery] = useState('');

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return chats
      .filter((c) => {
        if (!q) return true;
        return (
          c.name.toLowerCase().includes(q) ||
          Boolean(c.username && c.username.toLowerCase().includes(q))
        );
      })
      .slice(0, 60);
  }, [chats, query]);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Forward message to chat"
      className="absolute inset-0 z-30 bg-background/95 backdrop-blur-md rounded-xl flex flex-col p-2.5 gap-2 border border-border/70 animate-in fade-in duration-150"
    >
      <div className="flex items-center justify-between gap-2 pb-1 border-b border-border/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
          <Forward className="w-3.5 h-3.5 text-primary" />
          <span>Forward Message</span>
        </div>
        <button
          type="button"
          onClick={onClose}
          disabled={forwarding}
          className="p-1 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted cursor-pointer"
          aria-label="Cancel forward"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      </div>

      <div className="relative shrink-0">
        <Search className="w-3 h-3 absolute left-2 top-1/2 -translate-y-1/2 text-muted-foreground" />
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search chat to forward..."
          className="pl-7 h-7 text-xs bg-background/80"
          autoFocus
        />
      </div>

      <button
        type="button"
        disabled={forwarding}
        onClick={() => onSelectTarget('me', 'Saved Messages')}
        className="w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-lg bg-sky-500/10 hover:bg-sky-500/20 border border-sky-500/30 text-xs font-medium text-sky-600 dark:text-sky-400 transition-colors cursor-pointer shrink-0"
      >
        <span className="flex items-center gap-2">
          <Bookmark className="w-3.5 h-3.5" />
          <span>Saved Messages (Personal Cloud)</span>
        </span>
        <Send className="w-3 h-3" />
      </button>

      <div className="flex-1 min-h-0 overflow-y-auto space-y-1 pr-0.5 scrollbar-thin">
        {filtered.map((c) => (
          <button
            key={String(c.id)}
            type="button"
            disabled={forwarding}
            onClick={() => onSelectTarget(c.id, c.name)}
            className="w-full flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg hover:bg-accent/60 text-left transition-colors cursor-pointer disabled:opacity-50"
          >
            <div className="min-w-0">
              <div className="text-xs font-medium text-foreground truncate">
                {c.name}
                {String(c.id) === String(sourceChatId) && (
                  <span className="ml-1 text-[9px] text-muted-foreground">(current)</span>
                )}
              </div>
              <div className="text-[10px] text-muted-foreground truncate">
                {c.username ? `@${c.username}` : c.type.replace('_', ' ')}
              </div>
            </div>
            <Send className="w-3 h-3 text-muted-foreground shrink-0" />
          </button>
        ))}
        {filtered.length === 0 && (
          <div className="py-6 text-center text-xs text-muted-foreground">No matching chats.</div>
        )}
      </div>
    </div>
  );
};
