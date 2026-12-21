import React from 'react';
import type { ChatMessage } from '@/types';
import { cleanFileName, formatBytes, formatDuration } from '@/lib/formatters';
import { classifyTelegramTarget, normalizeHref } from '@/lib/linkUtils';
import { Badge } from '@/components/ui/badge';
import {
  BarChart2,
  Check,
  Download,
  ExternalLink,
  FileArchive,
  FileText,
  Film,
  Globe,
  Mic,
  Music,
  Play,
  Sparkles,
  Tv,
  Zap,
} from 'lucide-react';

interface ChatRichMediaProps {
  chatId: string | number;
  msg: ChatMessage;
  dlUrl: string;
  onPlayVideo: (msg: ChatMessage) => void;
  onPlayVlc: (msg: ChatMessage) => void;
  onOpenPhoto: (msg: ChatMessage) => void;
  onDownloadMedia: (e: React.MouseEvent, msgId: number, filename: string) => void;
  onTriggerFdm: (msg: ChatMessage) => void;
  onVotePoll: (msg: ChatMessage, optionId: string) => void;
  onClickInlineButton: (msg: ChatMessage, row: number, col: number, url?: string | null) => void;
}

const getDocIcon = (filename?: string) => {
  const ext = (filename || '').split('.').pop()?.toLowerCase() || '';
  if (['zip', 'rar', '7z', 'tar', 'gz', 'iso'].includes(ext)) {
    return <FileArchive className="w-4 h-4 text-amber-600 dark:text-amber-400 shrink-0" />;
  }
  if (['mp3', 'flac', 'wav', 'ogg', 'm4a', 'opus'].includes(ext)) {
    return <Music className="w-4 h-4 text-rose-600 dark:text-rose-400 shrink-0" />;
  }
  if (['mp4', 'mkv', 'avi', 'mov', 'webm', 'ts'].includes(ext)) {
    return <Film className="w-4 h-4 text-sky-600 dark:text-sky-400 shrink-0" />;
  }
  return <FileText className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />;
};

export const ChatRichMedia: React.FC<ChatRichMediaProps> = ({
  chatId,
  msg,
  dlUrl,
  onPlayVideo,
  onPlayVlc,
  onOpenPhoto,
  onDownloadMedia,
  onTriggerFdm,
  onVotePoll,
  onClickInlineButton,
}) => {
  const media = msg.media;

  return (
    <>
      {/* Video / Round Video Note Attachment */}
      {media?.type === 'video' && (
        <div className="rounded-lg overflow-hidden border border-border/60 bg-zinc-950/90 space-y-1">
          <button
            type="button"
            className={`block w-full relative ${media.is_round ? 'aspect-square max-w-[180px] mx-auto rounded-full my-1.5' : 'aspect-video'} bg-zinc-950 cursor-pointer group/vid overflow-hidden text-left`}
            onClick={() => onPlayVideo(msg)}
            title="Play video in Cinema"
            aria-label={`Play ${cleanFileName(media.file_name)}`}
          >
            <img
              src={media.thumb_url || `/stream/${encodeURIComponent(String(chatId))}/${msg.id}/thumb`}
              alt=""
              loading="lazy"
              className="w-full h-full object-cover group-hover/vid:scale-105 transition-transform"
              onError={(e) => {
                (e.currentTarget as HTMLElement).style.display = 'none';
              }}
            />
            <div className="absolute inset-0 bg-black/35 group-hover/vid:bg-black/50 flex items-center justify-center transition-colors">
              <div className="w-8 h-8 rounded-full bg-primary/90 text-primary-foreground flex items-center justify-center shadow-lg">
                <Play className="w-3.5 h-3.5 fill-current translate-x-0.5" />
              </div>
            </div>
            {media.duration ? (
              <Badge className="absolute bottom-1 right-1 text-[9px] h-4 px-1 bg-black/75 text-white border-0 font-mono">
                {formatDuration(media.duration)}
              </Badge>
            ) : null}
          </button>

          <div className="px-2 py-1 space-y-1">
            <div className="text-[10px] font-medium text-zinc-100 truncate" title={media.file_name}>
              {cleanFileName(media.file_name)}
            </div>
            <div className="flex items-center justify-between gap-1 text-[9px] text-zinc-400">
              <span className="font-mono">{formatBytes(media.file_size)}</span>
              <div className="flex items-center gap-1 flex-wrap">
                <button
                  type="button"
                  onClick={() => onPlayVideo(msg)}
                  className="px-1.5 py-0.5 rounded bg-primary/20 hover:bg-primary/35 text-primary font-semibold flex items-center gap-0.5 cursor-pointer"
                  title="Play in Browser"
                >
                  <Play className="w-2.5 h-2.5 fill-current" />
                  <span>Play</span>
                </button>
                <button
                  type="button"
                  onClick={() => onPlayVlc(msg)}
                  className="px-1.5 py-0.5 rounded bg-amber-500/20 hover:bg-amber-500/35 text-amber-300 font-semibold flex items-center gap-0.5 cursor-pointer"
                  title="Launch in VLC"
                >
                  <Tv className="w-2.5 h-2.5" />
                  <span>VLC</span>
                </button>
                <button
                  type="button"
                  onClick={() => onTriggerFdm(msg)}
                  className="px-1 py-0.5 rounded bg-emerald-500/15 hover:bg-emerald-500/30 text-emerald-300 font-semibold flex items-center gap-0.5 cursor-pointer"
                  title="Send to FDM / Turbo Downloader"
                >
                  <Zap className="w-2.5 h-2.5" />
                  <span>FDM</span>
                </button>
                <a
                  href={dlUrl}
                  download={media.file_name || 'video.mp4'}
                  className="p-0.5 rounded hover:bg-white/10 text-zinc-300"
                  title="Download video"
                  onClick={(e) => onDownloadMedia(e, msg.id, media.file_name || 'video.mp4')}
                >
                  <Download className="w-2.5 h-2.5" />
                </a>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* GIF / Animation */}
      {media?.type === 'gif' && (
        <div className="relative rounded-lg overflow-hidden border border-border/50 bg-zinc-950">
          <video
            src={media.media_url}
            poster={media.thumb_url}
            autoPlay
            loop
            muted
            playsInline
            className="w-full max-h-44 object-contain"
          />
          <span className="absolute top-1 left-1 px-1 py-0.2 rounded bg-black/70 text-[9px] font-mono text-white">
            GIF
          </span>
        </div>
      )}

      {/* Sticker */}
      {media?.type === 'sticker' && (
        <div className="flex items-center justify-center p-1">
          {media.is_video ? (
            <video
              src={media.media_url}
              autoPlay
              loop
              muted
              playsInline
              className="w-28 h-28 object-contain rounded-lg"
            />
          ) : (
            <img
              src={media.media_url || media.thumb_url}
              alt={media.emoji || 'Sticker'}
              loading="lazy"
              className="w-28 h-28 object-contain"
              onError={(e) => {
                (e.currentTarget as HTMLElement).style.display = 'none';
              }}
            />
          )}
          <span className="sr-only">{media.emoji || 'Sticker'}</span>
        </div>
      )}

      {/* Photo */}
      {media?.type === 'photo' && (
        <button
          type="button"
          onClick={() => onOpenPhoto(msg)}
          className="block w-full rounded-lg overflow-hidden border border-border/50 bg-zinc-950 cursor-pointer hover:opacity-95 transition-opacity"
        >
          <img
            src={media.thumb_url || media.media_url || `/stream/${encodeURIComponent(String(chatId))}/${msg.id}/thumb`}
            alt={media.file_name || 'Telegram photo'}
            loading="lazy"
            className="w-full max-h-48 object-cover"
          />
        </button>
      )}

      {/* Voice Note & Audio Track */}
      {(media?.type === 'voice' || media?.type === 'audio') && (
        <div className="p-2 rounded-lg bg-muted/40 border border-border/50 space-y-1.5">
          <div className="flex items-center justify-between gap-2 text-[10px]">
            <div className="flex items-center gap-1.5 min-w-0">
              {media.type === 'voice' ? (
                <Mic className="w-3.5 h-3.5 text-sky-500 shrink-0" />
              ) : (
                <Music className="w-3.5 h-3.5 text-rose-500 shrink-0" />
              )}
              <span className="font-medium truncate">
                {media.title || (media.type === 'voice' ? 'Voice Message' : media.file_name || 'Audio')}
              </span>
            </div>
            <div className="flex items-center gap-1 shrink-0 font-mono text-[9px] text-muted-foreground">
              {media.duration ? <span>{formatDuration(media.duration)}</span> : null}
              <a
                href={dlUrl}
                download={media.file_name || 'audio'}
                onClick={(e) => onDownloadMedia(e, msg.id, media.file_name || `audio_${msg.id}`)}
                className="p-0.5 hover:text-primary"
                title="Download audio"
              >
                <Download className="w-2.5 h-2.5" />
              </a>
            </div>
          </div>
          {media.performer && (
            <div className="text-[9px] text-muted-foreground truncate">{media.performer}</div>
          )}
          <audio controls preload="none" src={media.media_url} className="w-full h-7" />
        </div>
      )}

      {/* Poll */}
      {media?.type === 'poll' && (
        <div className="p-2 rounded-lg bg-muted/35 border border-border/60 space-y-1.5">
          <div className="flex items-start gap-1.5">
            <BarChart2 className="w-3.5 h-3.5 text-primary shrink-0 mt-0.5" />
            <div className="min-w-0 flex-1">
              <div className="text-[11px] font-semibold leading-snug">{media.question}</div>
              <div className="text-[9px] text-muted-foreground">
                {media.quiz ? 'Quiz' : media.multiple_choice ? 'Multiple choice' : 'Poll'}
                {media.closed ? ' • Closed' : ''} • {media.total_voters || 0} votes
              </div>
            </div>
          </div>
          <div className="space-y-1">
            {(media.options || []).map((opt) => {
              const pct = media.total_voters && media.total_voters > 0
                ? Math.round((opt.voters / media.total_voters) * 100)
                : 0;
              return (
                <button
                  key={opt.id}
                  type="button"
                  disabled={Boolean(media.closed)}
                  onClick={() => onVotePoll(msg, opt.id)}
                  className={`w-full relative overflow-hidden rounded-md border text-left px-2 py-1 text-[10px] transition-colors cursor-pointer disabled:cursor-default ${
                    opt.chosen
                      ? 'border-primary/60 bg-primary/10 text-foreground font-semibold'
                      : 'border-border/50 bg-background/60 hover:bg-accent/50 text-foreground'
                  }`}
                >
                  <div
                    className="absolute inset-y-0 left-0 bg-primary/15 transition-all pointer-events-none"
                    style={{ width: `${pct}%` }}
                  />
                  <div className="relative flex items-center justify-between gap-2">
                    <span className="flex items-center gap-1 min-w-0 truncate">
                      {opt.chosen && <Check className="w-2.5 h-2.5 text-primary shrink-0" />}
                      <span className="truncate">{opt.text}</span>
                    </span>
                    <span className="font-mono text-[9px] text-muted-foreground shrink-0">{pct}%</span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Webpage Link Preview */}
      {media?.type === 'webpage' && (() => {
        const safeWebUrl = normalizeHref(media.url, { allowBareDomain: true });
        const content = (
          <>
            {media.site_name && (
              <div className="text-[9px] font-semibold text-sky-600 dark:text-sky-400 flex items-center gap-1 truncate">
                <Globe className="w-2.5 h-2.5 shrink-0" />
                <span className="truncate">{media.site_name}</span>
              </div>
            )}
            {media.title ? (
              <div className="text-[10px] font-semibold truncate">{media.title}</div>
            ) : safeWebUrl ? (
              <div className="text-[10px] font-medium text-sky-600 dark:text-sky-400 truncate">{safeWebUrl}</div>
            ) : null}
            {media.description && (
              <div className="text-[9px] text-muted-foreground line-clamp-2">{media.description}</div>
            )}
          </>
        );
        return safeWebUrl ? (
          <a
            href={safeWebUrl}
            target="_blank"
            rel="noopener noreferrer"
            onClick={(e) => e.stopPropagation()}
            className="block pl-2 border-l-2 border-sky-500/70 bg-muted/30 rounded-r-md p-1.5 space-y-0.5 hover:bg-muted/50 transition-colors cursor-pointer"
          >
            {content}
          </a>
        ) : (
          <div className="block pl-2 border-l-2 border-sky-500/70 bg-muted/30 rounded-r-md p-1.5 space-y-0.5">
            {content}
          </div>
        );
      })()}

      {/* Document Attachment */}
      {media?.type === 'document' && (
        <div className="flex items-center justify-between gap-1.5 p-1.5 rounded-lg bg-muted/40 border border-border/50">
          <div className="flex items-center gap-1.5 min-w-0">
            {getDocIcon(media.file_name)}
            <div className="min-w-0">
              <div className="text-[10px] font-medium truncate" title={media.file_name}>
                {media.file_name || `file_${msg.id}`}
              </div>
              <div className="text-[9px] text-muted-foreground font-mono">
                {formatBytes(media.file_size)}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            <button
              type="button"
              onClick={() => onTriggerFdm(msg)}
              className="p-1 rounded-md bg-background/70 hover:bg-emerald-500/15 text-muted-foreground hover:text-emerald-500 transition-colors cursor-pointer"
              title="Download with FDM"
            >
              <Zap className="w-3 h-3" />
            </button>
            <a
              href={dlUrl}
              download={media.file_name || `file_${msg.id}`}
              onClick={(e) => onDownloadMedia(e, msg.id, media.file_name || `file_${msg.id}`)}
              className="p-1 rounded-md bg-background/70 hover:bg-primary/15 text-muted-foreground hover:text-primary transition-colors"
              title="Download file"
            >
              <Download className="w-3 h-3" />
            </a>
          </div>
        </div>
      )}

      {/* Inline Bot Keyboard */}
      {msg.buttons && msg.buttons.length > 0 && (
        <div className="space-y-1 pt-0.5">
          {msg.buttons.map((row, rIdx) => (
            <div key={rIdx} className="flex items-center gap-1 flex-wrap">
              {row.map((btn) => {
                const safeBtnUrl = btn.url ? normalizeHref(btn.url, { allowBareDomain: false }) : null;
                if (safeBtnUrl) {
                  const tgTarget = classifyTelegramTarget(safeBtnUrl);
                  return (
                    <a
                      key={`${btn.row}_${btn.col}`}
                      href={tgTarget.kind === 'chat' ? tgTarget.externalHref : safeBtnUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      title={safeBtnUrl}
                      onClick={(e) => {
                        e.stopPropagation();
                        if (
                          tgTarget.kind === 'chat' &&
                          !e.metaKey &&
                          !e.ctrlKey &&
                          !e.shiftKey &&
                          !e.altKey &&
                          e.button === 0
                        ) {
                          e.preventDefault();
                          onClickInlineButton(msg, btn.row, btn.col, safeBtnUrl);
                        }
                      }}
                      className="flex-1 min-w-[60px] px-2 py-1 rounded-md bg-background/80 hover:bg-primary/15 border border-border/60 text-[10px] font-medium text-foreground flex items-center justify-center gap-1 cursor-pointer transition-colors no-underline"
                    >
                      <span className="truncate">{btn.text}</span>
                      <ExternalLink className="w-2.5 h-2.5 text-muted-foreground shrink-0" />
                    </a>
                  );
                }

                return (
                  <button
                    key={`${btn.row}_${btn.col}`}
                    type="button"
                    disabled={Boolean(btn.url)}
                    onClick={() => onClickInlineButton(msg, btn.row, btn.col, btn.url)}
                    className="flex-1 min-w-[60px] px-2 py-1 rounded-md bg-background/80 hover:bg-primary/15 border border-border/60 text-[10px] font-medium text-foreground flex items-center justify-center gap-1 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                  >
                    <span className="truncate">{btn.text}</span>
                    {btn.url ? (
                      <ExternalLink className="w-2.5 h-2.5 text-muted-foreground shrink-0" />
                    ) : btn.has_callback ? (
                      <Sparkles className="w-2.5 h-2.5 text-primary/70 shrink-0" />
                    ) : null}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      )}
    </>
  );
};
