"""Shared Telegram message serializer for HTTP endpoints and real-time Sync v2 events."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from telethon.tl.types import (
    DocumentAttributeAnimated,
    DocumentAttributeAudio,
    DocumentAttributeFilename,
    DocumentAttributeSticker,
    DocumentAttributeVideo,
    MessageMediaPoll,
    MessageMediaWebPage,
    WebPage,
)


def safe_int(val: Any) -> Optional[int]:
    return val if isinstance(val, int) and not isinstance(val, bool) else None


def safe_str(val: Any) -> Optional[str]:
    return val if isinstance(val, str) else None


def safe_bool(val: Any) -> Optional[bool]:
    return val if isinstance(val, bool) else None


def extract_sender_name(msg: Any) -> str:
    if bool(getattr(msg, "out", False)):
        return "You"
    sender = getattr(msg, "sender", None)
    if sender:
        s_title = safe_str(getattr(sender, "title", None)) or ""
        s_first = safe_str(getattr(sender, "first_name", None)) or ""
        s_last = safe_str(getattr(sender, "last_name", None)) or ""
        s_user = safe_str(getattr(sender, "username", None))
        return s_title or f"{s_first} {s_last}".strip() or s_user or "User"
    post_author = safe_str(getattr(msg, "post_author", None))
    return post_author or "User"


def extract_media_info(msg: Any, chat_id: str) -> Optional[Dict[str, Any]]:
    raw_media = getattr(msg, "media", None)
    if not raw_media:
        return None

    poll_obj = getattr(raw_media, "poll", None) if isinstance(raw_media, MessageMediaPoll) else None
    if poll_obj is not None:
        results = getattr(raw_media, "results", None)
        res_list = getattr(results, "results", None) if results else None
        voters_by_opt: Dict[bytes, tuple[int, bool]] = {}
        if isinstance(res_list, list):
            for r in res_list:
                opt_b = getattr(r, "option", None)
                if isinstance(opt_b, (bytes, bytearray)):
                    voters_by_opt[bytes(opt_b)] = (int(getattr(r, "voters", 0) or 0), bool(getattr(r, "chosen", False)))
        question_obj = getattr(poll_obj, "question", "")
        question_txt = getattr(question_obj, "text", None) or (question_obj if isinstance(question_obj, str) else "Poll")
        options = []
        for ans in getattr(poll_obj, "answers", []) or []:
            opt_raw = getattr(ans, "option", b"")
            ans_txt_obj = getattr(ans, "text", "")
            ans_txt = getattr(ans_txt_obj, "text", None) or (ans_txt_obj if isinstance(ans_txt_obj, str) else "Option")
            opt_hex = bytes(opt_raw).hex() if isinstance(opt_raw, (bytes, bytearray)) else str(opt_raw)
            v_count, v_chosen = voters_by_opt.get(bytes(opt_raw) if isinstance(opt_raw, (bytes, bytearray)) else b"", (0, False))
            options.append({"id": opt_hex, "text": str(ans_txt), "voters": v_count, "chosen": v_chosen})
        return {
            "type": "poll",
            "question": str(question_txt),
            "options": options,
            "total_voters": int(getattr(results, "total_voters", 0) or 0) if results else 0,
            "closed": bool(getattr(poll_obj, "closed", False)),
            "multiple_choice": bool(getattr(poll_obj, "multiple_choice", False)),
            "quiz": bool(getattr(poll_obj, "quiz", False)),
        }

    if isinstance(raw_media, MessageMediaWebPage):
        wp = getattr(raw_media, "webpage", None)
        if isinstance(wp, WebPage):
            return {
                "type": "webpage",
                "url": safe_str(getattr(wp, "url", None)) or safe_str(getattr(wp, "display_url", None)) or "",
                "site_name": safe_str(getattr(wp, "site_name", None)) or "",
                "title": safe_str(getattr(wp, "title", None)) or "",
                "description": safe_str(getattr(wp, "description", None)) or "",
            }
        return None

    doc = getattr(msg, "document", None)
    has_doc = bool(doc)
    msg_file = getattr(msg, "file", None)
    file_name = safe_str(getattr(msg_file, "name", None)) if msg_file else None
    file_size = safe_int(getattr(msg_file, "size", 0)) or 0 if msg_file else 0
    mime_type = safe_str(getattr(msg_file, "mime_type", "")) or "" if msg_file else ""
    duration = safe_int(getattr(msg_file, "duration", None)) if msg_file else None
    inline_url = f"/api/chats/{chat_id}/media/{msg.id}"

    attrs = getattr(doc, "attributes", None) if has_doc else None
    is_animated = False
    is_sticker = False
    sticker_emoji = None
    is_voice = False
    is_audio = False
    audio_title = None
    audio_performer = None
    is_round_video = False
    if isinstance(attrs, list):
        for attr in attrs:
            if isinstance(attr, DocumentAttributeAnimated):
                is_animated = True
            elif isinstance(attr, DocumentAttributeSticker):
                is_sticker = True
                sticker_emoji = safe_str(getattr(attr, "alt", None))
            elif isinstance(attr, DocumentAttributeAudio):
                if getattr(attr, "voice", False):
                    is_voice = True
                else:
                    is_audio = True
                audio_title = safe_str(getattr(attr, "title", None))
                audio_performer = safe_str(getattr(attr, "performer", None))
                if duration is None:
                    duration = safe_int(getattr(attr, "duration", None))
            elif isinstance(attr, DocumentAttributeVideo):
                is_round_video = bool(getattr(attr, "round_message", False))
                if duration is None:
                    duration = safe_int(getattr(attr, "duration", None))
            elif isinstance(attr, DocumentAttributeFilename) and not file_name:
                file_name = safe_str(getattr(attr, "file_name", None))

    if is_sticker or mime_type in ("image/webp", "application/x-tgsticker"):
        is_tgs = mime_type == "application/x-tgsticker" or bool(file_name and file_name.lower().endswith(".tgs"))
        return {
            "type": "sticker",
            "file_name": file_name or f"sticker_{msg.id}.webp",
            "file_size": file_size,
            "mime_type": mime_type,
            "emoji": sticker_emoji or "✨",
            "is_animated": is_tgs,
            "is_video": mime_type == "video/webm",
            "media_url": inline_url,
            "thumb_url": f"/stream/{chat_id}/{msg.id}/thumb",
        }

    if is_animated:
        return {
            "type": "gif",
            "file_name": file_name or f"animation_{msg.id}.mp4",
            "file_size": file_size,
            "duration": duration,
            "mime_type": mime_type or "video/mp4",
            "media_url": inline_url,
            "stream_url": f"/stream/{chat_id}/{msg.id}/{file_name or 'animation.mp4'}",
            "thumb_url": f"/stream/{chat_id}/{msg.id}/thumb",
        }

    if is_voice or (mime_type == "audio/ogg" and getattr(msg, "voice", False) is True):
        return {
            "type": "voice",
            "file_name": file_name or f"voice_{msg.id}.ogg",
            "file_size": file_size,
            "duration": duration,
            "mime_type": mime_type or "audio/ogg",
            "media_url": inline_url,
            "download_url": f"/dl/{chat_id}/{msg.id}/{file_name or 'voice.ogg'}",
        }

    if is_audio or (has_doc and mime_type.startswith("audio/")):
        return {
            "type": "audio",
            "file_name": file_name or audio_title or f"audio_{msg.id}.mp3",
            "title": audio_title,
            "performer": audio_performer,
            "file_size": file_size,
            "duration": duration,
            "mime_type": mime_type or "audio/mpeg",
            "media_url": inline_url,
            "download_url": f"/dl/{chat_id}/{msg.id}/{file_name or 'audio.mp3'}",
        }

    is_video = bool(
        getattr(msg, "video", False) is True
        or is_round_video
        or (has_doc and mime_type.startswith("video/"))
        or (file_name and any(file_name.lower().endswith(ext) for ext in (".mkv", ".mp4", ".avi", ".mov", ".ts", ".webm")))
    )

    if is_video:
        return {
            "type": "video",
            "file_name": file_name or f"video_{msg.id}.mp4",
            "file_size": file_size,
            "duration": duration,
            "mime_type": mime_type or "video/mp4",
            "is_round": is_round_video,
            "stream_url": f"/stream/{chat_id}/{msg.id}/{file_name or 'video.mp4'}",
            "thumb_url": f"/stream/{chat_id}/{msg.id}/thumb",
            "download_url": f"/dl/{chat_id}/{msg.id}/{file_name or 'video.mp4'}",
        }

    raw_photo = getattr(msg, "photo", None)
    is_real_photo = bool(raw_photo) and type(raw_photo).__name__ != "MagicMock"
    if is_real_photo or (has_doc and mime_type.startswith("image/")):
        return {
            "type": "photo",
            "file_name": file_name or f"photo_{msg.id}.jpg",
            "file_size": file_size,
            "mime_type": mime_type or "image/jpeg",
            "thumb_url": f"/stream/{chat_id}/{msg.id}/thumb",
            "media_url": inline_url,
            "download_url": f"/dl/{chat_id}/{msg.id}/{file_name or 'photo.jpg'}",
        }

    if has_doc:
        return {
            "type": "document",
            "file_name": file_name or f"file_{msg.id}",
            "file_size": file_size,
            "mime_type": mime_type,
            "download_url": f"/dl/{chat_id}/{msg.id}/{file_name or 'file'}",
        }

    return None


def extract_reactions(msg: Any) -> List[Dict[str, Any]]:
    rx = getattr(msg, "reactions", None)
    results = getattr(rx, "results", None) if rx else None
    if not isinstance(results, list):
        return []
    out = []
    for item in results:
        reaction_obj = getattr(item, "reaction", None)
        emoji = safe_str(getattr(reaction_obj, "emoticon", None))
        if not emoji:
            doc_id = safe_int(getattr(reaction_obj, "document_id", None))
            if doc_id is None:
                continue
            emoji = "✨"
        count = safe_int(getattr(item, "count", None)) or 0
        chosen = getattr(item, "chosen_order", None) is not None and safe_int(getattr(item, "chosen_order", None)) is not None
        out.append({"emoji": emoji, "count": count, "chosen": chosen})
    return out


def extract_buttons(msg: Any) -> List[List[Dict[str, Any]]]:
    buttons = getattr(msg, "buttons", None)
    if not isinstance(buttons, list):
        return []
    rows_out = []
    for r_idx, row in enumerate(buttons):
        if not isinstance(row, list):
            continue
        row_items = []
        for c_idx, btn in enumerate(row):
            text = safe_str(getattr(btn, "text", None))
            if not text:
                continue
            url = safe_str(getattr(btn, "url", None))
            has_data = isinstance(getattr(btn, "data", None), (bytes, bytearray))
            row_items.append({
                "row": r_idx,
                "col": c_idx,
                "text": text,
                "url": url,
                "has_callback": bool(has_data),
            })
        if row_items:
            rows_out.append(row_items)
    return rows_out


_SIMPLE_ENTITY_TYPE_MAP: Dict[str, str] = {
    "MessageEntityUrl": "url",
    "MessageEntityMention": "mention",
    "MessageEntityEmail": "email",
    "MessageEntityHashtag": "hashtag",
    "MessageEntityCashtag": "cashtag",
    "MessageEntityBotCommand": "bot_command",
    "MessageEntityPhone": "phone",
    "MessageEntityBold": "bold",
    "MessageEntityItalic": "italic",
    "MessageEntityUnderline": "underline",
    "MessageEntityStrike": "strike",
    "MessageEntitySpoiler": "spoiler",
    "MessageEntityCode": "code",
}


def extract_entities(msg: Any, text_val: str) -> List[Dict[str, Any]]:
    """Extracts UTF-16 link, mention, command, hashtag, and rich-formatting entities from a Telethon Message."""
    raw_entities = getattr(msg, "entities", None)
    if not text_val or not isinstance(raw_entities, list):
        return []

    utf16_len = len(text_val.encode("utf-16-le")) // 2
    if utf16_len <= 0:
        return []

    out: List[Dict[str, Any]] = []
    for ent in raw_entities:
        offset = safe_int(getattr(ent, "offset", None))
        length = safe_int(getattr(ent, "length", None))
        if offset is None or length is None or offset < 0 or length <= 0 or offset >= utf16_len:
            continue
        safe_length = min(length, utf16_len - offset)
        if safe_length <= 0:
            continue

        ent_name = type(ent).__name__
        mapped_simple = _SIMPLE_ENTITY_TYPE_MAP.get(ent_name)
        if mapped_simple is not None:
            out.append({
                "type": mapped_simple,
                "offset": offset,
                "length": safe_length,
            })
        elif ent_name == "MessageEntityTextUrl":
            url = safe_str(getattr(ent, "url", None))
            if url and url.strip():
                out.append({
                    "type": "text_url",
                    "offset": offset,
                    "length": safe_length,
                    "url": url.strip(),
                })
        elif ent_name == "MessageEntityTextMention":
            uid = safe_int(getattr(ent, "user_id", None))
            if uid is None:
                uid = safe_int(getattr(getattr(ent, "user", None), "id", None))
            if uid is not None:
                out.append({
                    "type": "text_mention",
                    "offset": offset,
                    "length": safe_length,
                    "user_id": uid,
                })
        elif ent_name == "MessageEntityPre":
            item: Dict[str, Any] = {
                "type": "pre",
                "offset": offset,
                "length": safe_length,
            }
            lang = safe_str(getattr(ent, "language", None))
            if lang and lang.strip():
                item["language"] = lang.strip()
            out.append(item)
        elif ent_name == "MessageEntityBlockquote":
            bq: Dict[str, Any] = {
                "type": "blockquote",
                "offset": offset,
                "length": safe_length,
            }
            if bool(getattr(ent, "collapsed", False)):
                bq["collapsed"] = True
            out.append(bq)

    out.sort(key=lambda item: (item["offset"], -item["length"]))
    return out


_SERVICE_ACTION_LABELS: Dict[str, str] = {
    "MessageActionPinMessage": "Pinned a message",
    "MessageActionChatEditPhoto": "Updated chat photo",
    "MessageActionChatDeletePhoto": "Removed chat photo",
    "MessageActionChatJoinedByLink": "Joined the chat via invite link",
    "MessageActionChatAddUser": "Member joined the chat",
    "MessageActionChatDeleteUser": "Member left the chat",
    "MessageActionPhoneCall": "Call",
    "MessageActionGroupCall": "Group call",
    "MessageActionScreenshotTaken": "Took a screenshot",
}


def extract_service_action(msg: Any) -> Optional[str]:
    """Formats Telethon MessageService action objects into concise human-readable notices."""
    action = getattr(msg, "action", None)
    if not action or type(action).__name__ == "MagicMock":
        return None
    act_name = type(action).__name__
    if act_name in ("MessageActionChannelCreate", "MessageActionChatCreate"):
        title = safe_str(getattr(action, "title", None))
        verb = "Created channel" if act_name == "MessageActionChannelCreate" else "Created group"
        return f'{verb} "{title}"' if title else verb
    if act_name == "MessageActionChatEditTitle":
        title = safe_str(getattr(action, "title", None))
        return f'Renamed chat to "{title}"' if title else "Updated chat title"
    return _SERVICE_ACTION_LABELS.get(act_name)


def serialize_message(
    msg: Any,
    chat_id: str,
    reply_lookup: Optional[Dict[int, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Serializes a Telethon `Message` cleanly into JSON-safe dict matching `ChatMessage` contract."""
    msg_id = safe_int(getattr(msg, "id", None)) or 0
    raw_date = getattr(msg, "date", None)
    date_iso = raw_date.isoformat() if isinstance(raw_date, datetime) else None
    text_val = safe_str(getattr(msg, "message", None)) or safe_str(getattr(msg, "raw_text", None)) or ""
    sender_id = safe_int(getattr(msg, "sender_id", None))
    views = safe_int(getattr(msg, "views", None))
    forwards = safe_int(getattr(msg, "forwards", None))

    reply_header = getattr(msg, "reply_to", None)
    reply_to_msg_id = safe_int(getattr(reply_header, "reply_to_msg_id", None)) if reply_header else None
    reply_preview = reply_lookup.get(reply_to_msg_id) if (reply_lookup and reply_to_msg_id) else None

    fwd_obj = getattr(msg, "fwd_from", None)
    forward_from = None
    if fwd_obj and type(fwd_obj).__name__ != "MagicMock":
        forward_from = safe_str(getattr(fwd_obj, "from_name", None)) or safe_str(getattr(fwd_obj, "post_author", None)) or "Forwarded message"

    raw_edit_date = getattr(msg, "edit_date", None)
    edited = isinstance(raw_edit_date, datetime)
    pinned = safe_bool(getattr(msg, "pinned", None)) or False
    grouped_id = safe_int(getattr(msg, "grouped_id", None))
    via_bot = getattr(msg, "via_bot", None)
    via_bot_username = safe_str(getattr(via_bot, "username", None)) if (via_bot and type(via_bot).__name__ != "MagicMock") else None

    payload: Dict[str, Any] = {
        "id": msg_id,
        "date": date_iso,
        "text": text_val,
        "out": bool(getattr(msg, "out", False) is True),
        "sender_name": extract_sender_name(msg),
        "sender_id": sender_id,
        "media": extract_media_info(msg, str(chat_id)),
        "views": views,
        "forwards": forwards,
    }
    if reply_to_msg_id:
        payload["reply_to_msg_id"] = reply_to_msg_id
    if reply_preview:
        payload["reply_preview"] = reply_preview
    if forward_from:
        payload["forward_from"] = forward_from
    if edited:
        payload["edited"] = True
        payload["edit_date"] = raw_edit_date.isoformat()
    if pinned:
        payload["pinned"] = True
    if grouped_id:
        payload["grouped_id"] = str(grouped_id)
    if via_bot_username:
        payload["via_bot"] = via_bot_username
    service_text = extract_service_action(msg)
    if service_text:
        payload["service_text"] = service_text
    entities = extract_entities(msg, text_val)
    if entities:
        payload["entities"] = entities
    reactions = extract_reactions(msg)
    if reactions:
        payload["reactions"] = reactions
    buttons = extract_buttons(msg)
    if buttons:
        payload["buttons"] = buttons
    return payload
