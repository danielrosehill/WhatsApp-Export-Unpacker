"""
WhatsApp Export Processor

Core processing logic for extracting, transcribing, and reconstructing WhatsApp exports.
This module provides the backend for the web UI.
"""

import json
import os
import random
import re
import shutil
import subprocess
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()


@dataclass
class Message:
    """Represents a single chat message."""
    timestamp: str
    sender: str
    content: str
    is_attachment: bool = False
    attachment_name: str | None = None
    attachment_type: str | None = None  # 'voice', 'image', 'video', 'other'
    transcription: str | None = None


@dataclass
class ChatExport:
    """Represents a parsed WhatsApp chat export."""
    messages: list[Message] = field(default_factory=list)
    participants: set[str] = field(default_factory=set)
    voice_messages: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)
    videos: list[str] = field(default_factory=list)
    other_files: list[str] = field(default_factory=list)
    transcriptions: dict[str, str] = field(default_factory=dict)
    video_transcriptions: dict[str, str] = field(default_factory=dict)
    extracted_dir: Path | None = None
    chat_name: str = "WhatsApp Chat"


# Alias pools for anonymization
ALIAS_POOLS = {
    'human': ['Alice', 'Bob', 'Carol', 'David', 'Eve', 'Frank',
              'Grace', 'Henry', 'Ivy', 'Jack', 'Kate', 'Leo',
              'Maria', 'Nathan', 'Olivia', 'Paul', 'Quinn', 'Rachel',
              'Sam', 'Tina', 'Uma', 'Victor', 'Wendy', 'Xavier'],
    'generic': [f'Participant {chr(65 + i)}' for i in range(26)],
    'codename': ['Alpha', 'Bravo', 'Charlie', 'Delta', 'Echo',
                 'Foxtrot', 'Golf', 'Hotel', 'India', 'Juliet',
                 'Kilo', 'Lima', 'Mike', 'November', 'Oscar',
                 'Papa', 'Quebec', 'Romeo', 'Sierra', 'Tango']
}


# Regex patterns - support both DD/MM/YYYY and MM/DD/YYYY formats.
# WhatsApp exports come in TWO line formats:
#   OLD:  "07/07/2021, 08:04:03 - Sender: message"
#   NEW:  "[07/07/2021, 08:04:03] Sender: message"   (square brackets, no " - ")
# Both formats may carry invisible U+200E (LRM) marks before/after the date
# or around the sender name, and the sender may use a tilde nickname
# ("~Name") preceded by a narrow-no-break-space (U+202F).
_DATE = r"\d{1,2}/\d{1,2}/\d{2,4}, \d{1,2}:\d{2}(?::\d{2})?(?: [AP]M)?"
# Capture the date, the sender (strip leading ~ / LRM / NNBSP), and content.
MESSAGE_PATTERN = re.compile(
    r"^\??\[?(" + _DATE + r")\]? - ([^:]+): (.+)$"        # old: date - sender: msg
)
MESSAGE_PATTERN_NEW = re.compile(
    r"^[\u200e\u200f]*\[(" + _DATE + r")\][\u200e\u200f\s]*"  # [date]
    r"([^\n:]+?): (.+)$"                                       # sender: content
)
SYSTEM_PATTERN = re.compile(
    r"^(?:\[?(" + _DATE + r")\]?[\u200e\u200f\s]*- )(.+)$"
)
# Attachment syntax also has two forms:
#   OLD:  "filename.jpg (file attached)"
#   NEW:  "<attached: filename.jpg>"
ATTACHMENT_PATTERN = re.compile(r"^(.+) \(file attached\)$")
ATTACHMENT_PATTERN_NEW = re.compile(r"^[\u200e\u200f]*<attached: (.+?)>[\u200e\u200f]*$")
# Newer exports also write media placeholders as "image omitted" / "video omitted"
# when the media was not included in the export.
OMITTED_PATTERN = re.compile(r"^(image|video|sticker|GIF|audio|document|contact) omitted$")
# A line starts a new message if it begins with a date, optionally wrapped
# in [..] or prefixed by an LRM mark.
CONTINUATION_PATTERN = re.compile(r"^[\u200e\u200f]*\[?" + _DATE)


def _clean_sender(name: str) -> str:
    """Strip WhatsApp's invisible marks and nickname sigils from a sender name."""
    # Drop a leading "~" (WhatsApp nickname marker) and any surrounding
    # LRM (U+200E), RLM (U+200F), NNBSP (U+202F), or regular whitespace.
    name = name.replace("\u200e", "").replace("\u200f", "").replace("\u202f", " ")
    name = name.strip()
    if name.startswith("~"):
        name = name[1:].strip()
    return name


def _clean_content(text: str) -> str:
    """Trim invisible LRM/RLM marks from a message content string."""
    return text.replace("\u200e", "").replace("\u200f", "").strip()


def get_attachment_type(filename: str) -> str:
    """Determine the type of attachment from filename."""
    lower = filename.lower()
    if lower.startswith("ptt-") or lower.endswith(".opus"):
        return "voice"
    elif lower.endswith((".jpg", ".jpeg", ".png", ".gif", ".webp")):
        return "image"
    elif lower.endswith((".mp4", ".mov", ".avi", ".mkv", ".webm")):
        return "video"
    return "other"


def parse_chat_text(text: str) -> ChatExport:
    """Parse WhatsApp chat text and extract messages and participants.

    Handles both the classic export line format
    ``DD/MM/YYYY, HH:MM:SS - Sender: message`` and the newer bracketed
    format ``[DD/MM/YYYY, HH:MM:SS] Sender: message`` (with optional
    U+200E LRM marks and ``~`` nickname prefixes). Attachment lines in
    both forms — ``file (file attached)`` and ``<attached: file>`` — are
    recognised, as are ``<media type> omitted`` placeholders for exports
    that exclude media.
    """
    export = ChatExport()
    lines = text.split("\n")
    current_message = None

    for raw in lines:
        line = raw.replace("\r", "")

        # Skip the encrypted-messages system notice; it has no sender:content.
        if "end-to-end encrypted" in line and "Only people in this chat" in line:
            continue

        if CONTINUATION_PATTERN.match(line):
            # Try new bracketed format first, then the classic format.
            match = MESSAGE_PATTERN_NEW.match(line) or MESSAGE_PATTERN.match(line)
            if match:
                if current_message:
                    export.messages.append(current_message)
                    export.participants.add(current_message.sender)

                timestamp, sender, content = match.groups()
                sender = _clean_sender(sender)
                content = _clean_content(content)

                attach_match = (
                    ATTACHMENT_PATTERN_NEW.match(content)
                    or ATTACHMENT_PATTERN.match(content)
                )
                omitted = OMITTED_PATTERN.match(content.lower())

                if attach_match:
                    filename = attach_match.group(1)
                    att_type = get_attachment_type(filename)
                    current_message = Message(
                        timestamp=timestamp,
                        sender=sender,
                        content=content,
                        is_attachment=True,
                        attachment_name=filename,
                        attachment_type=att_type,
                    )
                elif omitted:
                    # Media was referenced in the chat but not included in
                    # the export. Record a placeholder attachment so the
                    # message still appears in the reconstruction.
                    omitted_kind = omitted.group(1)
                    kind_map = {
                        "image": "image", "video": "video",
                        "sticker": "image", "gif": "image",
                        "audio": "voice", "document": "other",
                        "contact": "other",
                    }
                    current_message = Message(
                        timestamp=timestamp,
                        sender=sender,
                        content=content,
                        is_attachment=True,
                        attachment_name=f"[{omitted_kind} omitted]",
                        attachment_type=kind_map.get(omitted_kind, "other"),
                    )
                else:
                    current_message = Message(
                        timestamp=timestamp,
                        sender=sender,
                        content=content,
                    )
            elif current_message:
                current_message.content += "\n" + _clean_content(line)
        elif current_message and line:
            current_message.content += "\n" + _clean_content(line)

    if current_message:
        export.messages.append(current_message)
        export.participants.add(current_message.sender)

    return export


def categorize_files(export: ChatExport, filenames: list[str]) -> None:
    """Categorize extracted files by type."""
    for filename in filenames:
        lower = filename.lower()
        if lower.endswith(".txt"):
            continue
        elif lower.startswith("ptt-") or lower.endswith(".opus"):
            export.voice_messages.append(filename)
        elif lower.endswith((".jpg", ".jpeg", ".png", ".gif", ".webp")):
            export.images.append(filename)
        elif lower.endswith((".mp4", ".mov", ".avi", ".mkv", ".webm")):
            export.videos.append(filename)
        else:
            export.other_files.append(filename)


def convert_opus_to_ogg(opus_path: Path) -> Path | None:
    """Convert opus file to ogg format for Whisper API compatibility."""
    ogg_path = opus_path.with_suffix(".ogg")
    try:
        result = subprocess.run(
            ["ffmpeg", "-y", "-i", str(opus_path), "-c:a", "libopus", str(ogg_path)],
            capture_output=True,
            text=True
        )
        if result.returncode == 0 and ogg_path.exists():
            return ogg_path
        return None
    except FileNotFoundError:
        return None


def extract_audio_from_video(video_path: Path) -> Path | None:
    """Extract audio from video file for transcription."""
    audio_path = video_path.with_suffix(".audio.ogg")
    try:
        result = subprocess.run(
            ["ffmpeg", "-y", "-i", str(video_path), "-vn", "-c:a", "libopus", str(audio_path)],
            capture_output=True,
            text=True
        )
        if result.returncode == 0 and audio_path.exists():
            return audio_path
        return None
    except FileNotFoundError:
        return None


def transcribe_audio(audio_path: Path, client: OpenAI) -> str:
    """Transcribe an audio file using OpenAI Whisper API."""
    try:
        with open(audio_path, "rb") as audio_file:
            transcription = client.audio.transcriptions.create(
                model="whisper-1",
                file=audio_file,
                response_format="text"
            )
        return transcription.strip()
    except Exception as e:
        return f"[Transcription failed: {e}]"


def transcribe_voice_message(audio_path: Path, client: OpenAI) -> str:
    """Transcribe a voice message using OpenAI Whisper API."""
    file_to_transcribe = audio_path
    converted = False

    if audio_path.suffix.lower() == ".opus":
        converted_path = convert_opus_to_ogg(audio_path)
        if converted_path:
            file_to_transcribe = converted_path
            converted = True
        else:
            return "[Transcription failed: Could not convert opus file. Ensure ffmpeg is installed.]"

    try:
        result = transcribe_audio(file_to_transcribe, client)
        return result
    finally:
        if converted and file_to_transcribe.exists():
            file_to_transcribe.unlink()


def transcribe_video(video_path: Path, client: OpenAI) -> str:
    """Extract audio from video and transcribe it."""
    audio_path = extract_audio_from_video(video_path)
    if not audio_path:
        return "[Transcription failed: Could not extract audio from video. Ensure ffmpeg is installed.]"

    try:
        result = transcribe_audio(audio_path, client)
        return result
    finally:
        if audio_path.exists():
            audio_path.unlink()


def transcribe_all_voice_messages(export: ChatExport, client: OpenAI, progress_callback=None) -> None:
    """Transcribe all voice messages in the export."""
    if not export.extracted_dir:
        return

    total = len(export.voice_messages)

    for i, voice_file in enumerate(export.voice_messages, 1):
        audio_path = export.extracted_dir / voice_file
        if audio_path.exists():
            if progress_callback:
                progress_callback(f"Transcribing voice message {i}/{total}: {voice_file}")

            transcription = transcribe_voice_message(audio_path, client)
            export.transcriptions[voice_file] = transcription

            for msg in export.messages:
                if msg.attachment_name == voice_file:
                    msg.transcription = transcription


def transcribe_all_videos(export: ChatExport, client: OpenAI, progress_callback=None) -> None:
    """Transcribe all videos in the export."""
    if not export.extracted_dir:
        return

    total = len(export.videos)

    for i, video_file in enumerate(export.videos, 1):
        video_path = export.extracted_dir / video_file
        if video_path.exists():
            if progress_callback:
                progress_callback(f"Transcribing video {i}/{total}: {video_file}")

            transcription = transcribe_video(video_path, client)
            export.video_transcriptions[video_file] = transcription

            for msg in export.messages:
                if msg.attachment_name == video_file:
                    msg.transcription = transcription


def generate_random_alias(style: str, used: set[str]) -> str:
    """Generate a random alias from the specified style pool."""
    pool = ALIAS_POOLS.get(style, ALIAS_POOLS['human'])
    available = [name for name in pool if name not in used]

    if available:
        return random.choice(available)

    # If pool exhausted, generate numbered alias
    base = pool[0] if pool else 'User'
    counter = 1
    while f"{base}{counter}" in used:
        counter += 1
    return f"{base}{counter}"


def apply_anonymization(export: ChatExport, mapping: dict[str, str]) -> None:
    """Apply anonymization mapping to all messages."""
    # Update participants set
    new_participants = set()
    for p in export.participants:
        new_participants.add(mapping.get(p, p))
    export.participants = new_participants

    # Update messages
    for msg in export.messages:
        if msg.sender in mapping:
            msg.sender = mapping[msg.sender]


def extract_whatsapp_export(zip_path: Path, output_dir: Path | None = None) -> ChatExport:
    """Extract and process a WhatsApp export ZIP file."""
    if not zip_path.exists():
        raise FileNotFoundError(f"ZIP file not found: {zip_path}")

    if output_dir is None:
        output_dir = zip_path.parent / zip_path.stem

    output_dir.mkdir(parents=True, exist_ok=True)

    chat_text = None
    extracted_files = []

    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.namelist():
            zf.extract(member, output_dir)
            extracted_files.append(member)
            if member.lower().endswith(".txt"):
                with zf.open(member) as f:
                    chat_text = f.read().decode("utf-8")

    if chat_text is None:
        raise ValueError("No chat text file found in ZIP")

    export = parse_chat_text(chat_text)
    export.extracted_dir = output_dir
    export.chat_name = zip_path.stem
    categorize_files(export, extracted_files)

    return export


def get_chat_statistics(export: ChatExport) -> dict:
    """Calculate statistics about the chat export."""
    stats = {
        "total_messages": len(export.messages),
        "participants": sorted(list(export.participants)),
        "participant_count": len(export.participants),
        "voice_messages": len(export.voice_messages),
        "images": len(export.images),
        "videos": len(export.videos),
        "other_files": len(export.other_files),
        "first_message": None,
        "last_message": None,
        "message_counts": {},
    }

    if export.messages:
        stats["first_message"] = export.messages[0].timestamp
        stats["last_message"] = export.messages[-1].timestamp

    for participant in export.participants:
        stats["message_counts"][participant] = sum(
            1 for m in export.messages if m.sender == participant
        )

    return stats


def generate_participants_json(export: ChatExport, output_path: Path) -> None:
    """Generate participants.json analysis file."""
    stats = get_chat_statistics(export)
    participants_data = {
        "participants": stats["participants"],
        "message_counts": stats["message_counts"],
        "voice_message_counts": {},
        "total_messages": stats["total_messages"],
        "date_range": {
            "first": stats["first_message"],
            "last": stats["last_message"],
        },
        "media_counts": {
            "voice": stats["voice_messages"],
            "images": stats["images"],
            "videos": stats["videos"],
            "other": stats["other_files"],
        },
    }

    for participant in export.participants:
        participants_data["voice_message_counts"][participant] = sum(
            1 for m in export.messages
            if m.sender == participant and m.attachment_type == "voice"
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(participants_data, f, indent=2, ensure_ascii=False)


def generate_audio_index(export: ChatExport, output_path: Path) -> None:
    """Generate audio-index.json with metadata for all audio files."""
    audio_entries = []

    for msg in export.messages:
        if msg.attachment_type == "voice" and msg.attachment_name:
            entry = {
                "filename": msg.attachment_name,
                "sender": msg.sender,
                "timestamp": msg.timestamp,
                "transcription": msg.transcription,
                "type": "voice",
            }
            audio_entries.append(entry)
        elif msg.attachment_type == "video" and msg.attachment_name:
            # Include videos with audio transcriptions
            entry = {
                "filename": msg.attachment_name,
                "sender": msg.sender,
                "timestamp": msg.timestamp,
                "transcription": msg.transcription,
                "type": "video",
            }
            audio_entries.append(entry)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(audio_entries, f, indent=2, ensure_ascii=False)


def generate_transcriptions_json(export: ChatExport, output_path: Path) -> None:
    """Generate transcriptions.json with all transcriptions and metadata."""
    transcriptions = []

    for msg in export.messages:
        if msg.transcription:
            entry = {
                "filename": msg.attachment_name,
                "sender": msg.sender,
                "timestamp": msg.timestamp,
                "transcription": msg.transcription,
                "type": msg.attachment_type,
            }
            transcriptions.append(entry)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(transcriptions, f, indent=2, ensure_ascii=False)


def generate_constructed_chat(export: ChatExport, output_path: Path) -> None:
    """Generate constructed chat with transcriptions inline."""
    lines = []
    lines.append(f"# {export.chat_name}")
    lines.append(f"# Participants: {', '.join(sorted(export.participants))}")
    lines.append("")

    for msg in export.messages:
        if msg.is_attachment:
            if msg.attachment_type == "voice" and msg.transcription:
                lines.append(f"[{msg.timestamp}] {msg.sender} (voice message):")
                lines.append(f'  "{msg.transcription}"')
            elif msg.attachment_type == "video":
                if msg.transcription:
                    lines.append(f"[{msg.timestamp}] {msg.sender} (video):")
                    lines.append(f'  "{msg.transcription}"')
                else:
                    lines.append(f"[{msg.timestamp}] {msg.sender}: [Video: {msg.attachment_name}]")
            elif msg.attachment_type == "image":
                lines.append(f"[{msg.timestamp}] {msg.sender}: [Image: {msg.attachment_name}]")
            else:
                lines.append(f"[{msg.timestamp}] {msg.sender}: [Attachment: {msg.attachment_name}]")
        else:
            lines.append(f"[{msg.timestamp}] {msg.sender}: {msg.content}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def generate_typst_file(export: ChatExport, output_path: Path) -> None:
    """Generate Typst source file for PDF generation."""
    lines = [
        '#set page(margin: 2cm)',
        '#set text(font: "Liberation Sans", size: 11pt)',
        '',
        f'#align(center)[#text(size: 18pt, weight: "bold")[{export.chat_name}]]',
        '',
        f'#align(center)[Participants: {", ".join(sorted(export.participants))}]',
        '',
        '#line(length: 100%)',
        '',
    ]

    for msg in export.messages:
        def escape(s):
            return s.replace("\\", "\\\\").replace("#", "\\#").replace("$", "\\$").replace("@", "\\@")

        sender = escape(msg.sender)
        timestamp = escape(msg.timestamp)

        if msg.is_attachment:
            if msg.attachment_type == "voice" and msg.transcription:
                transcription = escape(msg.transcription)
                lines.append(f'#text(size: 9pt, fill: gray)[{timestamp}]')
                lines.append(f'#text(weight: "bold")[{sender}] #text(fill: blue)[(voice message)]')
                lines.append(f'#block(inset: (left: 1em))[_{transcription}_]')
                lines.append('')
            elif msg.attachment_type == "video":
                lines.append(f'#text(size: 9pt, fill: gray)[{timestamp}]')
                lines.append(f'#text(weight: "bold")[{sender}]: #text(fill: purple)[\\[Video\\]]')
                if msg.transcription:
                    transcription = escape(msg.transcription)
                    lines.append(f'#block(inset: (left: 1em))[_{transcription}_]')
                lines.append('')
            elif msg.attachment_type == "image":
                lines.append(f'#text(size: 9pt, fill: gray)[{timestamp}]')
                lines.append(f'#text(weight: "bold")[{sender}]: #text(fill: green)[\\[Image\\]]')
                lines.append('')
            else:
                lines.append(f'#text(size: 9pt, fill: gray)[{timestamp}]')
                lines.append(f'#text(weight: "bold")[{sender}]: #text(fill: orange)[\\[Attachment\\]]')
                lines.append('')
        else:
            content = escape(msg.content)
            lines.append(f'#text(size: 9pt, fill: gray)[{timestamp}]')
            lines.append(f'#text(weight: "bold")[{sender}]: {content}')
            lines.append('')

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def generate_pdf(typst_path: Path, pdf_path: Path) -> bool:
    """Compile Typst file to PDF."""
    try:
        result = subprocess.run(
            ["typst", "compile", str(typst_path), str(pdf_path)],
            capture_output=True,
            text=True
        )
        if result.returncode != 0:
            return False
        return True
    except FileNotFoundError:
        return False


def generate_html_chat(export: ChatExport, output_path: Path, media_dir: Path) -> None:
    """Generate interactive HTML chat viewer."""
    colors = ["#DCF8C6", "#E3F2FD", "#FFF3E0", "#F3E5F5", "#E8F5E9", "#FFEBEE"]
    participant_colors = {}
    for i, p in enumerate(sorted(export.participants)):
        participant_colors[p] = colors[i % len(colors)]

    media_rel = os.path.relpath(media_dir, output_path.parent)

    messages_html = []
    for msg in export.messages:
        color = participant_colors.get(msg.sender, "#FFFFFF")
        sender_class = "sent" if msg.sender == sorted(export.participants)[0] else "received"

        if msg.is_attachment:
            if msg.attachment_type == "voice":
                transcription_html = ""
                if msg.transcription:
                    transcription_html = f'<div class="transcription">"{msg.transcription}"</div>'
                content_html = f'''
                    <div class="voice-message">
                        <audio controls>
                            <source src="{media_rel}/{msg.attachment_name}" type="audio/ogg">
                            Your browser does not support audio.
                        </audio>
                        {transcription_html}
                    </div>
                '''
            elif msg.attachment_type == "image":
                content_html = f'''
                    <div class="image-message">
                        <img src="{media_rel}/{msg.attachment_name}" alt="Image" loading="lazy">
                    </div>
                '''
            elif msg.attachment_type == "video":
                transcription_html = ""
                if msg.transcription:
                    transcription_html = f'<div class="transcription">"{msg.transcription}"</div>'
                content_html = f'''
                    <div class="video-message">
                        <video controls>
                            <source src="{media_rel}/{msg.attachment_name}" type="video/mp4">
                            Your browser does not support video.
                        </video>
                        {transcription_html}
                    </div>
                '''
            else:
                content_html = f'<div class="attachment">[Attachment: {msg.attachment_name}]</div>'
        else:
            import html
            content_html = f'<div class="text">{html.escape(msg.content)}</div>'

        messages_html.append(f'''
            <div class="message {sender_class}" style="background-color: {color};">
                <div class="sender">{msg.sender}</div>
                {content_html}
                <div class="timestamp">{msg.timestamp}</div>
            </div>
        ''')

    html_content = f'''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{export.chat_name}</title>
    <style>
        * {{
            box-sizing: border-box;
            margin: 0;
            padding: 0;
        }}

        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
            background-color: #E5DDD5;
            background-image: url("data:image/svg+xml,%3Csvg width='60' height='60' viewBox='0 0 60 60' xmlns='http://www.w3.org/2000/svg'%3E%3Cg fill='none' fill-rule='evenodd'%3E%3Cg fill='%23d4cdc4' fill-opacity='0.4'%3E%3Cpath d='M36 34v-4h-2v4h-4v2h4v4h2v-4h4v-2h-4zm0-30V0h-2v4h-4v2h4v4h2V6h4V4h-4zM6 34v-4H4v4H0v2h4v4h2v-4h4v-2H6zM6 4V0H4v4H0v2h4v4h2V6h4V4H6z'/%3E%3C/g%3E%3C/g%3E%3C/svg%3E");
        }}

        .container {{
            max-width: 800px;
            margin: 0 auto;
            padding: 20px;
        }}

        .header {{
            background: #075E54;
            color: white;
            padding: 15px 20px;
            border-radius: 10px 10px 0 0;
            margin-bottom: 0;
        }}

        .header h1 {{
            font-size: 1.2em;
            font-weight: 500;
        }}

        .header .participants {{
            font-size: 0.85em;
            opacity: 0.9;
            margin-top: 5px;
        }}

        .chat-container {{
            background: #E5DDD5;
            padding: 20px;
            border-radius: 0 0 10px 10px;
            min-height: 400px;
        }}

        .message {{
            max-width: 75%;
            padding: 8px 12px;
            margin-bottom: 10px;
            border-radius: 8px;
            position: relative;
            box-shadow: 0 1px 1px rgba(0,0,0,0.1);
            clear: both;
        }}

        .message.sent {{
            margin-left: auto;
            margin-right: 0;
            float: right;
            clear: both;
        }}

        .message.received {{
            margin-left: 0;
            margin-right: auto;
            float: left;
            clear: both;
        }}

        .message::after {{
            content: "";
            display: table;
            clear: both;
        }}

        .sender {{
            font-weight: 600;
            font-size: 0.85em;
            color: #075E54;
            margin-bottom: 4px;
        }}

        .text {{
            word-wrap: break-word;
            line-height: 1.4;
            white-space: pre-wrap;
        }}

        .timestamp {{
            font-size: 0.7em;
            color: #667781;
            text-align: right;
            margin-top: 4px;
        }}

        .voice-message audio {{
            width: 100%;
            max-width: 300px;
            height: 40px;
        }}

        .transcription {{
            font-style: italic;
            color: #555;
            margin-top: 8px;
            padding: 8px;
            background: rgba(255,255,255,0.5);
            border-radius: 4px;
            font-size: 0.9em;
        }}

        .image-message img {{
            max-width: 100%;
            max-height: 300px;
            border-radius: 8px;
            cursor: pointer;
        }}

        .video-message video {{
            max-width: 100%;
            max-height: 300px;
            border-radius: 8px;
        }}

        .attachment {{
            color: #667781;
            font-style: italic;
        }}

        .clearfix::after {{
            content: "";
            display: table;
            clear: both;
        }}

        .modal {{
            display: none;
            position: fixed;
            z-index: 1000;
            left: 0;
            top: 0;
            width: 100%;
            height: 100%;
            background-color: rgba(0,0,0,0.9);
        }}

        .modal img {{
            max-width: 90%;
            max-height: 90%;
            margin: auto;
            display: block;
            position: absolute;
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%);
        }}

        .modal .close {{
            position: absolute;
            top: 20px;
            right: 30px;
            color: white;
            font-size: 40px;
            cursor: pointer;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>{export.chat_name}</h1>
            <div class="participants">{', '.join(sorted(export.participants))}</div>
        </div>
        <div class="chat-container clearfix">
            {''.join(messages_html)}
        </div>
    </div>

    <div id="imageModal" class="modal" onclick="this.style.display='none'">
        <span class="close">&times;</span>
        <img id="modalImg">
    </div>

    <script>
        document.querySelectorAll('.image-message img').forEach(img => {{
            img.onclick = function() {{
                const modal = document.getElementById('imageModal');
                const modalImg = document.getElementById('modalImg');
                modal.style.display = 'block';
                modalImg.src = this.src;
            }};
        }});
    </script>
</body>
</html>
'''

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html_content)
