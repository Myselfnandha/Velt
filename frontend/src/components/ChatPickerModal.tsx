import React, { useEffect, useState } from 'react';
import type { ChatItem } from '@/types';
import { api } from '@/services/api';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import {
  AlertCircle,
  Bookmark,
  Bot,
  Check,
  Hash,
  MessageSquare,
  Pin,
  RefreshCw,
  Search,
  User,
  Users,
} from 'lucide-react';

interface ChatPickerModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSelect: (chat: ChatItem) => void;
  selectedChatId?: string | number;
}

export const ChatPickerModal: React.FC<ChatPickerModalProps> = ({
  open,
  onOpenChange,
  onSelect,
  selectedChatId,
}) => {
  const [chats, setChats] = useState<ChatItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState<'all' | 'saved' | 'channel' | 'user' | 'group' | 'bot' | 'contact'>('all');

  const loadChats = async (forceRefresh = false) => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getChats(forceRefresh);
      setChats(data);
    } catch (e: any) {
      setError(e?.message || 'Failed to load Telegram chats.');
    } finally {
      setLoading(false);
    }
  };

  const [wasOpen, setWasOpen] = useState(open);
  if (open && !wasOpen) {
    setWasOpen(true);
    setSearch('');
  } else if (!open && wasOpen) {
    setWasOpen(false);
  }

  useEffect(() => {
    if (!open) return;
    let active = true;
    void (async () => {
      if (!active) return;
      setLoading(true);
      setError(null);
      try {
        const data = await api.getChats(false);
        if (active) setChats(data);
      } catch (e: any) {
        if (active) setError(e?.message || 'Failed to load Telegram chats.');
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [open]);

  const filteredChats = chats.filter((c) => {
    const matchesSearch =
      c.name.toLowerCase().includes(search.toLowerCase()) ||
      (c.username && c.username.toLowerCase().includes(search.toLowerCase()));

    if (!matchesSearch) return false;

    if (filter === 'all') {
      if (search.trim()) return true;
      return c.type !== 'contact' && !c.is_contact;
    }
    if (filter === 'saved') return c.type === 'saved_messages';
    if (filter === 'channel') return c.type === 'channel' || c.type === 'supergroup';
    if (filter === 'user') return c.type === 'user';
    if (filter === 'group') return c.type === 'group' || c.type === 'supergroup';
    if (filter === 'bot') return c.type === 'bot';
    if (filter === 'contact') return c.type === 'contact' || Boolean(c.is_contact);

    return true;
  });

  const getChatIcon = (type: ChatItem['type']) => {
    switch (type) {
      case 'saved_messages':
        return <Bookmark className="w-4 h-4 text-sky-400" />;
      case 'channel':
        return <Hash className="w-4 h-4 text-emerald-400" />;
      case 'supergroup':
      case 'group':
        return <Users className="w-4 h-4 text-violet-400" />;
      case 'bot':
        return <Bot className="w-4 h-4 text-cyan-400" />;
      case 'user':
        return <MessageSquare className="w-4 h-4 text-amber-400" />;
      case 'contact':
        return <User className="w-4 h-4 text-blue-400" />;
      default:
        return <MessageSquare className="w-4 h-4 text-muted-foreground" />;
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg bg-card/95 backdrop-blur-xl border-border p-0 gap-0 overflow-hidden shadow-2xl">
        <DialogHeader className="p-4 pr-12 border-b border-border min-w-0 w-full">
          <div className="flex items-center justify-between gap-2 min-w-0">
            <DialogTitle className="text-base font-semibold flex items-center gap-2 min-w-0">
              <MessageSquare className="w-4 h-4 text-primary shrink-0" />
              <span className="truncate">Select Destination Chat</span>
            </DialogTitle>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => loadChats(true)}
              disabled={loading}
              aria-label="Refresh chats list"
              className="h-8 px-2 text-xs text-muted-foreground hover:text-foreground cursor-pointer shrink-0"
            >
              <RefreshCw className={`w-3.5 h-3.5 mr-1 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
          </div>
          {error && (
            <div className="mt-2 p-2.5 rounded-lg bg-destructive/10 border border-destructive/25 text-xs text-destructive flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 min-w-0 truncate">
                <AlertCircle className="w-3.5 h-3.5 shrink-0" />
                {error}
              </span>
              <Button size="sm" variant="outline" onClick={() => loadChats(true)} className="h-6 text-[11px] px-2 cursor-pointer shrink-0">
                Retry
              </Button>
            </div>
          )}

          <div className="relative mt-3">
            <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <Input
              placeholder="Search chats, channels, groups, bots..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-9 h-9 text-xs"
              autoFocus
            />
          </div>

          <div className="flex items-center gap-1.5 mt-2.5 overflow-x-auto pb-1 scrollbar-none min-w-0 w-full">
            {(
              [
                { id: 'all', label: 'All' },
                { id: 'saved', label: 'Saved Messages' },
                { id: 'channel', label: 'Channels' },
                { id: 'user', label: 'Chats' },
                { id: 'group', label: 'Groups' },
                { id: 'bot', label: 'Bots' },
                { id: 'contact', label: 'Contacts' },
              ] as const
            ).map((tab) => (
              <button
                type="button"
                key={tab.id}
                onClick={() => setFilter(tab.id)}
                aria-pressed={filter === tab.id}
                className={`text-xs px-2.5 py-1 rounded-full whitespace-nowrap shrink-0 transition-colors cursor-pointer ${
                  filter === tab.id
                    ? 'bg-primary text-primary-foreground font-medium'
                    : 'bg-muted/50 text-muted-foreground hover:text-foreground hover:bg-muted'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </DialogHeader>

        <div className="max-h-[360px] overflow-y-auto overflow-x-hidden divide-y divide-border/40 p-1 min-w-0 w-full">
          {loading && chats.length === 0 ? (
            <div className="p-8 text-center text-xs text-muted-foreground">
              <RefreshCw className="w-5 h-5 mx-auto mb-2 animate-spin text-primary" />
              Syncing Telegram dialogs...
            </div>
          ) : filteredChats.length === 0 ? (
            <div className="p-8 text-center text-xs text-muted-foreground">
              No matching chats or channels found.
            </div>
          ) : (
            filteredChats.map((chat) => {
              const isSelected =
                String(chat.id) === String(selectedChatId) ||
                ((selectedChatId === 'me' || selectedChatId === 'self') && chat.type === 'saved_messages') ||
                String(chat.id).replace(/^-100/, '').replace(/^-/, '') === String(selectedChatId).replace(/^-100/, '').replace(/^-/, '');
              return (
                <button
                  key={chat.id}
                  onClick={() => {
                    onSelect(chat);
                    onOpenChange(false);
                  }}
                  className={`w-full text-left p-2.5 rounded-lg flex items-center justify-between gap-3 hover:bg-accent/50 transition-colors cursor-pointer ${
                    isSelected ? 'bg-primary/10 border-l-2 border-primary' : ''
                  }`}
                >
                  <div className="flex items-center gap-3 min-w-0 flex-1">
                    <div className="relative w-8 h-8 rounded-full bg-accent flex items-center justify-center shrink-0 overflow-hidden">
                      {chat.photo_url ? (
                        <img
                          src={chat.photo_url}
                          alt=""
                          className="w-full h-full object-cover"
                          onError={(e) => {
                            (e.currentTarget as HTMLElement).style.display = 'none';
                          }}
                        />
                      ) : (
                        getChatIcon(chat.type)
                      )}
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="text-xs font-semibold text-foreground flex items-center gap-1.5 min-w-0">
                        <span className="truncate">{chat.name}</span>
                        {chat.pinned && <Pin className="w-3 h-3 text-muted-foreground rotate-45" />}
                        {chat.type === 'bot' && (
                          <Badge variant="outline" className="text-[9px] px-1 py-0 h-4 border-cyan-500/40 text-cyan-400 bg-cyan-500/10 font-semibold tracking-wide">
                            BOT
                          </Badge>
                        )}
                      </div>
                      <div className="text-[11px] text-muted-foreground truncate">
                        {chat.username ? `@${chat.username}` : chat.type === 'user' ? 'Direct Chat' : chat.type === 'contact' ? 'Contact' : chat.type.replace('_', ' ')}
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    {chat.unread_count && chat.unread_count > 0 ? (
                      <Badge variant="secondary" className="text-[10px] h-5 px-1.5">
                        {chat.unread_count}
                      </Badge>
                    ) : null}
                    {isSelected && <Check className="w-4 h-4 text-primary" />}
                  </div>
                </button>
              );
            })
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
};
