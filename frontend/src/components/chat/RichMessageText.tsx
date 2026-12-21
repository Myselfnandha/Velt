import React, { useState } from 'react';
import type { ChatItem, ChatMessageEntity } from '@/types';
import { safeCopyToClipboard } from '@/lib/clipboard';
import {
  buildRichTextBlocks,
  matchesChatTarget,
  type RichTextToken,
  type TelegramTargetInfo,
  type TextStyleFlags,
} from '@/lib/linkUtils';
import { Check, ChevronDown, ChevronUp, Copy } from 'lucide-react';

interface RichMessageTextProps {
  text: string;
  entities?: ChatMessageEntity[];
  currentChat?: Pick<ChatItem, 'id' | 'canonical_peer_id' | 'username'>;
  onOpenTargetChat?: (target: string, meta?: TelegramTargetInfo) => Promise<boolean> | void;
  onJumpToMessage?: (messageId: number) => void;
  onHashtagClick?: (tag: string) => void;
  onBotCommandClick?: (command: string) => void;
}

const LINK_CLASSES =
  'text-sky-600 dark:text-sky-400 underline decoration-sky-500/45 underline-offset-2 hover:decoration-current break-all cursor-pointer';

const CodeBlock: React.FC<{ text: string; language?: string }> = ({ text, language }) => {
  const [copied, setCopied] = useState(false);

  const handleCopy = async (e: React.MouseEvent) => {
    e.stopPropagation();
    const ok = await safeCopyToClipboard(text);
    if (ok) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    }
  };

  return (
    <div className="my-1 max-w-full min-w-0 rounded-lg border border-border/60 bg-zinc-950/90 text-zinc-100 overflow-hidden text-left">
      <div className="flex items-center justify-between px-2 py-0.5 bg-zinc-900/90 border-b border-white/10 text-[9px] text-zinc-400 font-mono">
        <span>{language || 'code'}</span>
        <button
          type="button"
          onClick={(e) => void handleCopy(e)}
          className="inline-flex items-center gap-1 hover:text-white cursor-pointer"
          title="Copy code block"
        >
          {copied ? <Check className="w-2.5 h-2.5 text-emerald-400" /> : <Copy className="w-2.5 h-2.5" />}
          <span>{copied ? 'Copied' : 'Copy'}</span>
        </button>
      </div>
      <pre className="p-2 max-w-full overflow-x-auto text-[10px] font-mono leading-snug whitespace-pre text-left">
        <code>{text}</code>
      </pre>
    </div>
  );
};

export const RichMessageText: React.FC<RichMessageTextProps> = ({
  text,
  entities,
  currentChat,
  onOpenTargetChat,
  onJumpToMessage,
  onHashtagClick,
  onBotCommandClick,
}) => {
  const [revealedSpoilers, setRevealedSpoilers] = useState<Record<string, boolean>>({});
  const [expandedQuotes, setExpandedQuotes] = useState<Record<number, boolean>>({});
  const [copiedInlineKey, setCopiedInlineKey] = useState<string | null>(null);

  const blocks = buildRichTextBlocks(text, entities);

  const handleTelegramClick = (
    e: React.MouseEvent<HTMLAnchorElement>,
    target: TelegramTargetInfo
  ) => {
    e.stopPropagation();

    if (
      target.kind !== 'chat' ||
      e.metaKey ||
      e.ctrlKey ||
      e.shiftKey ||
      e.altKey ||
      e.button !== 0
    ) {
      return;
    }

    if (
      target.messageId &&
      onJumpToMessage &&
      matchesChatTarget(currentChat, target)
    ) {
      e.preventDefault();
      onJumpToMessage(target.messageId);
      return;
    }

    if (onOpenTargetChat) {
      e.preventDefault();
      void onOpenTargetChat(target.query, target);
    }
  };

  const wrapStyles = (
    node: React.ReactNode,
    styles: TextStyleFlags | undefined,
    isInteractiveParent: boolean,
    tokenKey: string
  ): React.ReactNode => {
    if (!styles) return node;
    let wrapped = node;

    if (styles.code) {
      if (isInteractiveParent) {
        wrapped = (
          <code className="px-1 py-0.2 rounded bg-muted/80 border border-border/50 font-mono text-[10px] break-all">
            {wrapped}
          </code>
        );
      } else {
        const isCopied = copiedInlineKey === tokenKey;
        wrapped = (
          <button
            type="button"
            title={isCopied ? 'Copied!' : 'Click to copy'}
            onClick={(e) => {
              e.stopPropagation();
              const plain = typeof node === 'string' ? node : text;
              void safeCopyToClipboard(plain).then((ok) => {
                if (ok) {
                  setCopiedInlineKey(tokenKey);
                  window.setTimeout(
                    () => setCopiedInlineKey((cur) => (cur === tokenKey ? null : cur)),
                    1200
                  );
                }
              });
            }}
            className="inline max-w-full px-1 py-0.2 rounded bg-muted/80 border border-border/50 font-mono text-[10px] text-foreground hover:bg-muted cursor-pointer text-left break-all"
          >
            <code className="break-all">{wrapped}</code>
          </button>
        );
      }
    }

    if (styles.bold) wrapped = <strong className="font-semibold">{wrapped}</strong>;
    if (styles.italic) wrapped = <em className="italic">{wrapped}</em>;
    if (styles.underline) wrapped = <u>{wrapped}</u>;
    if (styles.strike) wrapped = <s className="opacity-75">{wrapped}</s>;

    if (styles.spoilerKey && !revealedSpoilers[styles.spoilerKey]) {
      const spKey = styles.spoilerKey;
      wrapped = (
        <span
          role="button"
          tabIndex={0}
          title="Click to reveal spoiler"
          onClickCapture={(e) => {
            e.preventDefault();
            e.stopPropagation();
            setRevealedSpoilers((prev) => ({ ...prev, [spKey]: true }));
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              setRevealedSpoilers((prev) => ({ ...prev, [spKey]: true }));
            }
          }}
          className="rounded px-0.5 bg-foreground/20 text-transparent blur-[3.5px] select-none cursor-pointer transition-all hover:blur-[2px]"
        >
          {wrapped}
        </span>
      );
    }

    return wrapped;
  };

  const renderInlineTokens = (tokens: RichTextToken[], blockIdx: number) =>
    tokens.map((tok, idx) => {
      const key = `${blockIdx}_${idx}`;

      if (tok.type === 'text') {
        return (
          <React.Fragment key={key}>
            {wrapStyles(tok.text, tok.styles, false, key)}
          </React.Fragment>
        );
      }

      if (tok.type === 'hashtag') {
        if (!onHashtagClick) {
          return (
            <React.Fragment key={key}>
              {wrapStyles(tok.text, tok.styles, false, key)}
            </React.Fragment>
          );
        }
        return (
          <button
            key={key}
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onHashtagClick(tok.text);
            }}
            className="text-sky-600 dark:text-sky-400 hover:underline font-medium cursor-pointer"
          >
            {wrapStyles(tok.text, tok.styles, true, key)}
          </button>
        );
      }

      if (tok.type === 'bot_command') {
        if (!onBotCommandClick) {
          return (
            <React.Fragment key={key}>
              {wrapStyles(tok.text, tok.styles, false, key)}
            </React.Fragment>
          );
        }
        return (
          <button
            key={key}
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onBotCommandClick(tok.text);
            }}
            className="text-sky-600 dark:text-sky-400 hover:underline font-mono text-[10.5px] cursor-pointer"
            title={`Insert ${tok.text}`}
          >
            {wrapStyles(tok.text, tok.styles, true, key)}
          </button>
        );
      }

      if (tok.type === 'text_mention') {
        if (!onOpenTargetChat) {
          return (
            <React.Fragment key={key}>
              {wrapStyles(tok.text, tok.styles, false, key)}
            </React.Fragment>
          );
        }
        return (
          <button
            key={key}
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              void onOpenTargetChat(`tg://openmessage?user_id=${tok.userId}`);
            }}
            className={`${LINK_CLASSES} font-medium`}
          >
            {wrapStyles(tok.text, tok.styles, true, key)}
          </button>
        );
      }

      const isMention = tok.type === 'mention';
      const href = isMention ? tok.target.externalHref : tok.href;
      const isMaskedLink = tok.type === 'link' && tok.text !== tok.href;
      const openInBlank = !/^(?:mailto:|tel:)/i.test(href);

      return (
        <a
          key={key}
          href={href}
          target={openInBlank ? '_blank' : undefined}
          rel={openInBlank ? 'noopener noreferrer' : undefined}
          title={isMaskedLink ? tok.href : undefined}
          className={`${LINK_CLASSES} ${isMention ? 'font-medium' : ''}`}
          onClick={(e) => handleTelegramClick(e, tok.target)}
        >
          {wrapStyles(tok.text, tok.styles, true, key)}
        </a>
      );
    });

  return (
    <div className="space-y-0.5 min-w-0 max-w-full text-left break-words">
      {blocks.map((block, bIdx) => {
        if (block.kind === 'pre') {
          return <CodeBlock key={bIdx} text={block.text} language={block.language} />;
        }
        if (block.kind === 'blockquote') {
          const isExpanded = Boolean(expandedQuotes[bIdx]);
          const fullLen = block.tokens.reduce((acc, t) => acc + t.text.length, 0);
          const canCollapse = Boolean(block.collapsed) || fullLen > 220;
          return (
            <blockquote
              key={bIdx}
              className="pl-2 border-l-2 border-sky-500/70 bg-muted/35 rounded-r-md py-1 pr-2 text-muted-foreground my-1 space-y-1 min-w-0 max-w-full text-left break-words"
            >
              <div className={canCollapse && !isExpanded ? 'line-clamp-3' : undefined}>
                {renderInlineTokens(block.tokens, bIdx)}
              </div>
              {canCollapse && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    setExpandedQuotes((prev) => ({ ...prev, [bIdx]: !isExpanded }));
                  }}
                  className="inline-flex items-center gap-0.5 text-[9px] font-medium text-sky-600 dark:text-sky-400 hover:underline cursor-pointer"
                >
                  {isExpanded ? (
                    <>
                      <ChevronUp className="w-2.5 h-2.5" />
                      <span>Collapse quote</span>
                    </>
                  ) : (
                    <>
                      <ChevronDown className="w-2.5 h-2.5" />
                      <span>Expand quote</span>
                    </>
                  )}
                </button>
              )}
            </blockquote>
          );
        }
        return <React.Fragment key={bIdx}>{renderInlineTokens(block.tokens, bIdx)}</React.Fragment>;
      })}
    </div>
  );
};
