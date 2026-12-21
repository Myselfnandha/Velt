import React from 'react';
import type { ChatInfo, ChatItem } from '@/types';
import type { TelegramTargetInfo } from '@/lib/linkUtils';
import { RichMessageText } from '@/components/chat/RichMessageText';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import {
  CheckCheck,
  Film,
  FileText,
  Image,
  Link2,
  LogIn,
  LogOut,
  Mic,
  Music,
  ShieldCheck,
  Users,
  X,
} from 'lucide-react';

export type ChatMediaFilterType = 'all' | 'video' | 'photo' | 'document' | 'audio' | 'voice' | 'link';

interface ChatInfoDrawerProps {
  chat: ChatItem;
  chatInfo: ChatInfo | null;
  loadingInfo: boolean;
  mediaFilter: ChatMediaFilterType;
  joiningOrLeaving: boolean;
  onSelectMediaFilter: (filter: ChatMediaFilterType) => void;
  onMarkRead: () => void;
  onJoinOrLeave: (join: boolean) => void;
  onOpenTargetChat?: (target: string, meta?: TelegramTargetInfo) => Promise<boolean> | void;
  onClose: () => void;
}

const MEDIA_FILTERS: { id: ChatMediaFilterType; label: string; icon: React.ReactNode }[] = [
  { id: 'all', label: 'All', icon: null },
  { id: 'video', label: 'Videos', icon: <Film className="w-2.5 h-2.5" /> },
  { id: 'photo', label: 'Photos', icon: <Image className="w-2.5 h-2.5" /> },
  { id: 'document', label: 'Files', icon: <FileText className="w-2.5 h-2.5" /> },
  { id: 'audio', label: 'Music', icon: <Music className="w-2.5 h-2.5" /> },
  { id: 'voice', label: 'Voice', icon: <Mic className="w-2.5 h-2.5" /> },
  { id: 'link', label: 'Links', icon: <Link2 className="w-2.5 h-2.5" /> },
];

export const ChatInfoDrawer: React.FC<ChatInfoDrawerProps> = ({
  chat,
  chatInfo,
  loadingInfo,
  mediaFilter,
  joiningOrLeaving,
  onSelectMediaFilter,
  onMarkRead,
  onJoinOrLeave,
  onOpenTargetChat,
  onClose,
}) => {
  const isChannelOrGroup = chat.type === 'channel' || chat.type === 'supergroup' || chat.type === 'group';
  const participants = chatInfo?.participants_count;
  const isLeft = Boolean(chatInfo?.left);

  return (
    <div className="p-2 rounded-lg border border-border/60 bg-background/85 backdrop-blur-sm space-y-2 shrink-0 animate-in fade-in duration-150">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 space-y-0.5">
          <div className="flex items-center gap-1 flex-wrap">
            <span className="text-[11px] font-semibold text-foreground truncate">{chatInfo?.name || chat.name}</span>
            {chatInfo?.verified && <ShieldCheck className="w-3 h-3 text-sky-500 shrink-0" />}
            {chatInfo?.scam && (
              <Badge variant="destructive" className="text-[9px] h-3.5 px-1">SCAM</Badge>
            )}
          </div>
          <div className="flex items-center gap-2 text-[10px] text-muted-foreground flex-wrap">
            {(chatInfo?.username || chat.username) && (
              <span className="font-mono text-sky-500">@{chatInfo?.username || chat.username}</span>
            )}
            {typeof participants === 'number' && participants > 0 && (
              <span className="inline-flex items-center gap-0.5">
                <Users className="w-2.5 h-2.5" />
                {participants.toLocaleString()}
              </span>
            )}
            {chatInfo?.slowmode_seconds ? (
              <span>Slowmode {chatInfo.slowmode_seconds}s</span>
            ) : null}
          </div>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="p-0.5 rounded text-muted-foreground hover:text-foreground cursor-pointer"
          aria-label="Close chat info"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      </div>

      {loadingInfo ? (
        <div className="w-full h-1 rounded-full bg-muted overflow-hidden">
          <div className="h-full bg-primary rounded-full tg-progress-indeterminate" />
        </div>
      ) : chatInfo?.about ? (
        <p className="text-[10px] text-muted-foreground leading-relaxed whitespace-pre-wrap break-words max-h-16 overflow-y-auto scrollbar-thin">
          <RichMessageText
            text={chatInfo.about}
            currentChat={chat}
            onOpenTargetChat={onOpenTargetChat}
          />
        </p>
      ) : null}

      <div className="flex items-center gap-1.5 flex-wrap">
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={onMarkRead}
          className="h-6 px-2 text-[10px] gap-1 cursor-pointer"
        >
          <CheckCheck className="w-3 h-3" />
          <span>Mark Read</span>
        </Button>
        {isChannelOrGroup && (
          <Button
            type="button"
            size="sm"
            variant={isLeft ? 'default' : 'outline'}
            disabled={joiningOrLeaving}
            onClick={() => onJoinOrLeave(isLeft)}
            className="h-6 px-2 text-[10px] gap-1 cursor-pointer"
          >
            {isLeft ? <LogIn className="w-3 h-3" /> : <LogOut className="w-3 h-3" />}
            <span>{isLeft ? 'Join' : 'Leave'}</span>
          </Button>
        )}
      </div>

      <div className="pt-1 border-t border-border/50 space-y-1">
        <div className="text-[9px] uppercase tracking-wider font-semibold text-muted-foreground">Shared Media</div>
        <div className="flex items-center gap-1 flex-wrap">
          {MEDIA_FILTERS.map((mf) => (
            <button
              key={mf.id}
              type="button"
              onClick={() => onSelectMediaFilter(mf.id)}
              className={`px-1.5 py-0.5 rounded-md text-[10px] flex items-center gap-1 cursor-pointer transition-colors ${
                mediaFilter === mf.id
                  ? 'bg-primary text-primary-foreground font-semibold'
                  : 'bg-muted/60 text-muted-foreground hover:text-foreground hover:bg-muted'
              }`}
            >
              {mf.icon}
              <span>{mf.label}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
};
