import type { ChatItem, ChatMessageEntity } from '@/types';

export interface TelegramTargetInfo {
  kind: 'chat' | 'external';
  query: string;
  externalHref: string;
  username?: string;
  internalChannelId?: string;
  messageId?: number;
}

export interface TextStyleFlags {
  bold?: boolean;
  italic?: boolean;
  underline?: boolean;
  strike?: boolean;
  code?: boolean;
  spoilerKey?: string;
}

export type RichTextToken =
  | { type: 'text'; text: string; styles?: TextStyleFlags }
  | { type: 'link'; text: string; href: string; target: TelegramTargetInfo; styles?: TextStyleFlags }
  | { type: 'mention'; text: string; target: TelegramTargetInfo; styles?: TextStyleFlags }
  | { type: 'text_mention'; text: string; userId: number; styles?: TextStyleFlags }
  | { type: 'hashtag'; text: string; styles?: TextStyleFlags }
  | { type: 'bot_command'; text: string; styles?: TextStyleFlags };

export type RichTextBlock =
  | { kind: 'inline'; tokens: RichTextToken[] }
  | { kind: 'pre'; text: string; language?: string }
  | { kind: 'blockquote'; tokens: RichTextToken[]; collapsed?: boolean };

const NON_CHAT_TG_PATHS = new Set([
  'addstickers',
  'addemoji',
  'addlist',
  'addtheme',
  'share',
  'proxy',
  'socks',
  'setlanguage',
  'iv',
  'boost',
  'giftcode',
  'nft',
  'blog',
  'login',
  'confirm',
  'bg',
  'k',
  'a',
  'z',
  'm',
  'auth',
  'contact',
]);

function hasControlChar(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    if (code <= 0x1f || code === 0x7f) return true;
  }
  return false;
}

export function isSafeHref(href: string): boolean {
  const trimmed = href.trim();
  if (!trimmed || hasControlChar(trimmed)) return false;
  return /^(?:https?:\/\/|mailto:|tel:|tg:\/\/)/i.test(trimmed);
}

export function normalizeHref(raw?: string | null, options?: { allowBareDomain?: boolean }): string | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed || hasControlChar(trimmed)) return null;

  if (/^(?:https?:\/\/|tg:\/\/|mailto:|tel:)/i.test(trimmed)) {
    return isSafeHref(trimmed) ? trimmed : null;
  }

  if (
    /^(?:t\.me|telegram\.me|telegram\.dog)\//i.test(trimmed) ||
    /^www\.[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+/i.test(trimmed)
  ) {
    return `https://${trimmed}`;
  }

  if (
    options?.allowBareDomain &&
    /^[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?::\d+)?(?:[/?#].*)?$/i.test(trimmed)
  ) {
    return `https://${trimmed}`;
  }

  return null;
}

export function buildTelegramMessageLink(
  chat: Pick<ChatItem, 'id' | 'canonical_peer_id' | 'username'>,
  messageId: number
): string | null {
  if (!messageId || messageId <= 0) return null;
  if (chat.username) {
    return `https://t.me/${chat.username}/${messageId}`;
  }
  const rawId = String(chat.canonical_peer_id ?? chat.id);
  if (rawId.startsWith('-100') && rawId.length > 4) {
    return `https://t.me/c/${rawId.slice(4)}/${messageId}`;
  }
  return null;
}

export function splitTrailingPunctuation(rawUrl: string): { cleanUrl: string; trailing: string } {
  let clean = rawUrl;
  let trailing = '';

  while (clean.length > 0) {
    const last = clean[clean.length - 1];
    if ('.,;:!?\'"…>'.includes(last)) {
      trailing = last + trailing;
      clean = clean.slice(0, -1);
      continue;
    }
    if (last === ')') {
      const opens = (clean.match(/\(/g) || []).length;
      const closes = (clean.match(/\)/g) || []).length;
      if (closes > opens) {
        trailing = last + trailing;
        clean = clean.slice(0, -1);
        continue;
      }
    }
    if (last === ']') {
      const opens = (clean.match(/\[/g) || []).length;
      const closes = (clean.match(/\]/g) || []).length;
      if (closes > opens) {
        trailing = last + trailing;
        clean = clean.slice(0, -1);
        continue;
      }
    }
    break;
  }

  return { cleanUrl: clean, trailing };
}

function parseOptionalPositiveInt(val?: string | null): number | undefined {
  if (!val || !/^\d+$/.test(val)) return undefined;
  const parsed = Number(val);
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : undefined;
}

export function classifyTelegramTarget(rawInput: string): TelegramTargetInfo {
  const trimmed = rawInput.trim();
  const mentionMatch = trimmed.match(/^@([A-Za-z0-9_]{4,32})$/);
  if (mentionMatch) {
    return {
      kind: 'chat',
      query: trimmed,
      externalHref: `https://t.me/${mentionMatch[1]}`,
      username: mentionMatch[1],
    };
  }

  const normalized = normalizeHref(trimmed, { allowBareDomain: false }) || trimmed;

  if (/^tg:\/\//i.test(normalized)) {
    try {
      const parsed = new URL(normalized);
      const action = (parsed.hostname || parsed.pathname.replace(/^\/+/, '')).toLowerCase();
      if (action === 'join') {
        const invite = parsed.searchParams.get('invite')?.trim();
        if (invite) {
          return {
            kind: 'chat',
            query: normalized,
            externalHref: `https://t.me/+${encodeURIComponent(invite)}`,
          };
        }
      } else if (action === 'resolve') {
        const domain = parsed.searchParams.get('domain')?.trim().replace(/^@/, '');
        const msgId = parseOptionalPositiveInt(
          parsed.searchParams.get('post') || parsed.searchParams.get('comment')
        );
        if (domain) {
          return {
            kind: 'chat',
            query: normalized,
            externalHref: msgId ? `https://t.me/${domain}/${msgId}` : `https://t.me/${domain}`,
            username: domain,
            messageId: msgId,
          };
        }
      } else if (action === 'openmessage') {
        const channelId = parsed.searchParams.get('channel_id')?.trim();
        const msgId = parseOptionalPositiveInt(parsed.searchParams.get('message_id'));
        return {
          kind: 'chat',
          query: normalized,
          externalHref: normalized,
          internalChannelId: channelId || undefined,
          messageId: msgId,
        };
      }
    } catch {
      // Fallback to external link handling below
    }
    return { kind: 'external', query: normalized, externalHref: normalized };
  }

  try {
    const parsed = new URL(normalized);
    const host = parsed.hostname.toLowerCase().replace(/^www\./, '');
    if (host === 't.me' || host === 'telegram.me' || host === 'telegram.dog') {
      const segs = parsed.pathname.split('/').filter(Boolean);
      if (segs.length === 0) {
        return { kind: 'external', query: normalized, externalHref: normalized };
      }

      const firstLower = segs[0].toLowerCase();
      if (segs[0].startsWith('+') || (firstLower === 'joinchat' && Boolean(segs[1]))) {
        return { kind: 'chat', query: normalized, externalHref: normalized };
      }

      if (firstLower === 'c' && segs[1] && /^\d+$/.test(segs[1])) {
        const msgId = parseOptionalPositiveInt(
          segs[2] || parsed.searchParams.get('comment') || parsed.searchParams.get('post')
        );
        return {
          kind: 'chat',
          query: normalized,
          externalHref: normalized,
          internalChannelId: segs[1],
          messageId: msgId,
        };
      }

      if (NON_CHAT_TG_PATHS.has(firstLower)) {
        return { kind: 'external', query: normalized, externalHref: normalized };
      }

      const effectiveSegs = firstLower === 's' ? segs.slice(1) : segs;
      const username = effectiveSegs[0];
      if (username && /^[A-Za-z0-9_]{3,64}$/.test(username)) {
        const msgId = parseOptionalPositiveInt(
          effectiveSegs[1] || parsed.searchParams.get('comment') || parsed.searchParams.get('post')
        );
        return {
          kind: 'chat',
          query: normalized,
          externalHref: normalized,
          username,
          messageId: msgId,
        };
      }
    }
  } catch {
    // Non-URL input stays external
  }

  return { kind: 'external', query: normalized, externalHref: normalized };
}

export function matchesChatTarget(
  chat: Pick<ChatItem, 'id' | 'canonical_peer_id' | 'username'> | undefined,
  target: TelegramTargetInfo
): boolean {
  if (!chat) return false;
  if (target.username && chat.username) {
    if (chat.username.toLowerCase() === target.username.toLowerCase()) {
      return true;
    }
  }
  if (target.internalChannelId) {
    const rawId = String(chat.canonical_peer_id ?? chat.id)
      .replace(/^-100/, '')
      .replace(/^-/, '');
    if (rawId && rawId === target.internalChannelId) {
      return true;
    }
  }
  return false;
}

const MARKDOWN_LINK_RE =
  /\[([^\]\n]{1,120})\]\(((?:https?:\/\/|tg:\/\/|mailto:)[^\s)]+(?:\([^\s)]*\)[^\s)]*)*)\)/gi;
const INLINE_TOKEN_RE =
  /(mailto:[^\s<>"'`]+|tel:\+?[0-9().\- ]{6,20}|(?:https?:\/\/|tg:\/\/)[^\s<>"'`]+|\b(?:www\.|t\.me\/|telegram\.me\/|telegram\.dog\/)[^\s<>"'`]+|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|@[A-Za-z0-9_]{4,32}\b|#[A-Za-z][A-Za-z0-9_]{1,48}\b|\$[A-Z]{2,8}\b|\/[A-Za-z][A-Za-z0-9_]{0,31}(?:@[A-Za-z0-9_]{3,32})?\b)/gi;

function cloneStyles(styles?: TextStyleFlags): TextStyleFlags | undefined {
  if (!styles) return undefined;
  const hasAny =
    styles.bold ||
    styles.italic ||
    styles.underline ||
    styles.strike ||
    styles.code ||
    Boolean(styles.spoilerKey);
  return hasAny ? { ...styles } : undefined;
}

function tokenizeInlineChunk(chunk: string, out: RichTextToken[], baseStyles?: TextStyleFlags): void {
  if (!chunk) return;
  let lastIndex = 0;
  INLINE_TOKEN_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  const inherited = cloneStyles(baseStyles);

  while ((match = INLINE_TOKEN_RE.exec(chunk)) !== null) {
    const raw = match[0];
    const start = match.index;
    const prevChar = start > 0 ? chunk[start - 1] : '';

    if (raw.startsWith('@')) {
      if (prevChar && /[A-Za-z0-9_.+-]/.test(prevChar)) continue;
      if (start > lastIndex) {
        out.push({ type: 'text', text: chunk.slice(lastIndex, start), styles: inherited });
      }
      out.push({ type: 'mention', text: raw, target: classifyTelegramTarget(raw), styles: inherited });
      lastIndex = start + raw.length;
      continue;
    }

    if (raw.startsWith('#') || raw.startsWith('$')) {
      if (prevChar && !/[\s([{,"'!]/.test(prevChar)) continue;
      if (start > lastIndex) {
        out.push({ type: 'text', text: chunk.slice(lastIndex, start), styles: inherited });
      }
      out.push({ type: 'hashtag', text: raw, styles: inherited });
      lastIndex = start + raw.length;
      continue;
    }

    if (raw.startsWith('/')) {
      if (prevChar && !/[\s([{,"'!]/.test(prevChar)) continue;
      if (start > lastIndex) {
        out.push({ type: 'text', text: chunk.slice(lastIndex, start), styles: inherited });
      }
      out.push({ type: 'bot_command', text: raw, styles: inherited });
      lastIndex = start + raw.length;
      continue;
    }

    if (/^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(raw)) {
      if (start > lastIndex) {
        out.push({ type: 'text', text: chunk.slice(lastIndex, start), styles: inherited });
      }
      const href = `mailto:${raw}`;
      out.push({
        type: 'link',
        text: raw,
        href,
        target: { kind: 'external', query: href, externalHref: href },
        styles: inherited,
      });
      lastIndex = start + raw.length;
      continue;
    }

    const { cleanUrl, trailing } = splitTrailingPunctuation(raw);
    const normalized = normalizeHref(cleanUrl, { allowBareDomain: false });
    if (!normalized) continue;

    if (start > lastIndex) {
      out.push({ type: 'text', text: chunk.slice(lastIndex, start), styles: inherited });
    }
    out.push({
      type: 'link',
      text: cleanUrl,
      href: normalized,
      target: classifyTelegramTarget(normalized),
      styles: inherited,
    });
    if (trailing) {
      out.push({ type: 'text', text: trailing, styles: inherited });
    }
    lastIndex = start + raw.length;
  }

  if (lastIndex < chunk.length) {
    out.push({ type: 'text', text: chunk.slice(lastIndex), styles: inherited });
  }
}

function tokenizePlainSegment(segment: string, out: RichTextToken[], baseStyles?: TextStyleFlags): void {
  if (!segment) return;
  let lastIndex = 0;
  MARKDOWN_LINK_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  const inherited = cloneStyles(baseStyles);

  while ((match = MARKDOWN_LINK_RE.exec(segment)) !== null) {
    const label = match[1];
    const normalized = normalizeHref(match[2], { allowBareDomain: false });
    if (!normalized) continue;
    if (match.index > lastIndex) {
      tokenizeInlineChunk(segment.slice(lastIndex, match.index), out, inherited);
    }
    out.push({
      type: 'link',
      text: label,
      href: normalized,
      target: classifyTelegramTarget(normalized),
      styles: inherited,
    });
    lastIndex = match.index + match[0].length;
  }

  if (lastIndex < segment.length) {
    tokenizeInlineChunk(segment.slice(lastIndex), out, inherited);
  }
}

const ACTION_PRIORITY: Record<string, number> = {
  text_url: 6,
  url: 5,
  mention: 4,
  text_mention: 4,
  email: 3,
  phone: 3,
  hashtag: 2,
  cashtag: 2,
  bot_command: 1,
};

interface NormalizedEntity extends ChatMessageEntity {
  start: number;
  end: number;
  key: string;
}

export function buildRichTextBlocks(text: string, entities?: ChatMessageEntity[]): RichTextBlock[] {
  if (!text) return [];
  if (!entities || entities.length === 0) {
    const tokens: RichTextToken[] = [];
    tokenizePlainSegment(text, tokens);
    return tokens.length > 0 ? [{ kind: 'inline', tokens }] : [];
  }

  const normalized: NormalizedEntity[] = [];
  const cuts = new Set<number>([0, text.length]);

  for (let i = 0; i < entities.length; i += 1) {
    const ent = entities[i];
    const start = Math.max(0, Math.min(text.length, Math.floor(ent.offset)));
    const end = Math.max(start, Math.min(text.length, Math.floor(ent.offset + ent.length)));
    if (end <= start) continue;
    cuts.add(start);
    cuts.add(end);
    normalized.push({
      ...ent,
      start,
      end,
      key: `${ent.type}_${start}_${end}_${i}`,
    });
  }

  if (normalized.length === 0) {
    const tokens: RichTextToken[] = [];
    tokenizePlainSegment(text, tokens);
    return tokens.length > 0 ? [{ kind: 'inline', tokens }] : [];
  }

  const sortedCuts = Array.from(cuts).sort((a, b) => a - b);
  const blocks: RichTextBlock[] = [];
  let activeGroupKey = '';
  let activeInlineTokens: RichTextToken[] = [];
  let activePreText = '';
  let activePreLang: string | undefined;
  let activeBqCollapsed = false;
  let activeKind: 'inline' | 'pre' | 'blockquote' = 'inline';

  const flushBlock = () => {
    if (activeKind === 'pre') {
      if (activePreText.length > 0) {
        blocks.push({ kind: 'pre', text: activePreText, language: activePreLang });
      }
      activePreText = '';
      activePreLang = undefined;
    } else if (activeKind === 'blockquote') {
      if (activeInlineTokens.length > 0) {
        blocks.push({ kind: 'blockquote', tokens: activeInlineTokens, collapsed: activeBqCollapsed });
      }
      activeInlineTokens = [];
      activeBqCollapsed = false;
    } else if (activeInlineTokens.length > 0) {
      blocks.push({ kind: 'inline', tokens: activeInlineTokens });
      activeInlineTokens = [];
    }
  };

  for (let i = 0; i < sortedCuts.length - 1; i += 1) {
    const segStart = sortedCuts[i];
    const segEnd = sortedCuts[i + 1];
    if (segEnd <= segStart) continue;
    const segText = text.slice(segStart, segEnd);

    const activeEnts = normalized.filter((e) => e.start <= segStart && e.end >= segEnd);
    const preEnt = activeEnts.find((e) => e.type === 'pre');
    const bqEnt = activeEnts.find((e) => e.type === 'blockquote');

    const nextKind: 'inline' | 'pre' | 'blockquote' = preEnt
      ? 'pre'
      : bqEnt
      ? 'blockquote'
      : 'inline';
    const nextGroupKey = preEnt ? preEnt.key : bqEnt ? bqEnt.key : 'inline';

    if (nextGroupKey !== activeGroupKey) {
      flushBlock();
      activeKind = nextKind;
      activeGroupKey = nextGroupKey;
      if (preEnt) activePreLang = preEnt.language;
      if (bqEnt) activeBqCollapsed = Boolean(bqEnt.collapsed);
    }

    if (nextKind === 'pre') {
      activePreText += segText;
      continue;
    }

    const styles: TextStyleFlags = {};
    let topAction: NormalizedEntity | null = null;

    for (const ent of activeEnts) {
      if (ent.type === 'bold') styles.bold = true;
      else if (ent.type === 'italic') styles.italic = true;
      else if (ent.type === 'underline') styles.underline = true;
      else if (ent.type === 'strike') styles.strike = true;
      else if (ent.type === 'code') styles.code = true;
      else if (ent.type === 'spoiler') styles.spoilerKey = ent.key;
      else if (ACTION_PRIORITY[ent.type]) {
        if (!topAction || ACTION_PRIORITY[ent.type] > ACTION_PRIORITY[topAction.type]) {
          topAction = ent;
        }
      }
    }

    const finalStyles = cloneStyles(styles);

    if (!topAction) {
      if (finalStyles?.code) {
        activeInlineTokens.push({ type: 'text', text: segText, styles: finalStyles });
      } else {
        tokenizePlainSegment(segText, activeInlineTokens, finalStyles);
      }
      continue;
    }

    if (topAction.type === 'text_url') {
      const normalizedUrl = normalizeHref(topAction.url, { allowBareDomain: true });
      if (normalizedUrl) {
        activeInlineTokens.push({
          type: 'link',
          text: segText,
          href: normalizedUrl,
          target: classifyTelegramTarget(normalizedUrl),
          styles: finalStyles,
        });
      } else {
        activeInlineTokens.push({ type: 'text', text: segText, styles: finalStyles });
      }
    } else if (topAction.type === 'url') {
      const { cleanUrl, trailing } = splitTrailingPunctuation(segText);
      const normalizedUrl = normalizeHref(cleanUrl, { allowBareDomain: true });
      if (normalizedUrl) {
        activeInlineTokens.push({
          type: 'link',
          text: cleanUrl,
          href: normalizedUrl,
          target: classifyTelegramTarget(normalizedUrl),
          styles: finalStyles,
        });
        if (trailing) {
          activeInlineTokens.push({ type: 'text', text: trailing, styles: finalStyles });
        }
      } else {
        activeInlineTokens.push({ type: 'text', text: segText, styles: finalStyles });
      }
    } else if (topAction.type === 'mention') {
      if (/^@[A-Za-z0-9_]{4,32}$/.test(segText)) {
        activeInlineTokens.push({
          type: 'mention',
          text: segText,
          target: classifyTelegramTarget(segText),
          styles: finalStyles,
        });
      } else {
        activeInlineTokens.push({ type: 'text', text: segText, styles: finalStyles });
      }
    } else if (topAction.type === 'text_mention' && typeof topAction.user_id === 'number') {
      activeInlineTokens.push({
        type: 'text_mention',
        text: segText,
        userId: topAction.user_id,
        styles: finalStyles,
      });
    } else if (topAction.type === 'email') {
      const href = `mailto:${segText.trim()}`;
      activeInlineTokens.push({
        type: 'link',
        text: segText,
        href,
        target: { kind: 'external', query: href, externalHref: href },
        styles: finalStyles,
      });
    } else if (topAction.type === 'phone') {
      const cleanPhone = segText.trim().replace(/[^\d+]/g, '');
      if (cleanPhone) {
        const href = `tel:${cleanPhone}`;
        activeInlineTokens.push({
          type: 'link',
          text: segText,
          href,
          target: { kind: 'external', query: href, externalHref: href },
          styles: finalStyles,
        });
      } else {
        activeInlineTokens.push({ type: 'text', text: segText, styles: finalStyles });
      }
    } else if (topAction.type === 'hashtag' || topAction.type === 'cashtag') {
      activeInlineTokens.push({ type: 'hashtag', text: segText, styles: finalStyles });
    } else if (topAction.type === 'bot_command') {
      activeInlineTokens.push({ type: 'bot_command', text: segText, styles: finalStyles });
    } else {
      activeInlineTokens.push({ type: 'text', text: segText, styles: finalStyles });
    }
  }

  flushBlock();
  return blocks;
}

export function tokenizeMessageText(text: string, entities?: ChatMessageEntity[]): RichTextToken[] {
  const blocks = buildRichTextBlocks(text, entities);
  const flat: RichTextToken[] = [];
  for (const b of blocks) {
    if (b.kind === 'pre') {
      flat.push({ type: 'text', text: b.text, styles: { code: true } });
    } else {
      flat.push(...b.tokens);
    }
  }
  return flat;
}
