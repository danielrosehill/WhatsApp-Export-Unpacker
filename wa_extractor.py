#!/usr/bin/env python3
"""
WhatsApp Export Extractor & Reconstructor

Processes WhatsApp chat export ZIP files to:
1. Unpack the archive into constituent elements
2. Parse the chat text and identify participants
3. Transcribe voice messages using OpenAI Whisper
4. Reconstruct the chat with transcriptions inline
5. Generate PDF output using Typst
6. Create interactive HTML chat viewer
"""

import argparse
import json
import os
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
    extracted_dir: Path | None = None
    chat_name: str = "WhatsApp Chat"


# Regex patterns - support both DD/MM/YYYY and MM/DD/YYYY formats
MESSAGE_PATTERN = re.compile(
    r"^(\d{1,2}/\d{1,2}/\d{2,4}, \d{1,2}:\d{2}(?::\d{2})?(?: [AP]M)?) - ([^:]+): (.+)$"
)
SYSTEM_PATTERN = re.compile(
    r"^(\d{1,2}/\d{1,2}/\d{2,4}, \d{1,2}:\d{2}(?::\d{2})?(?: [AP]M)?) - (.+)$"
)
ATTACHMENT_PATTERN = re.compile(r"^(.+) \(file attached\)$")
# Pattern to detect continuation lines (no timestamp prefix)
CONTINUATION_PATTERN = re.compile(r"^\d{1,2}/\d{1,2}/\d{2,4}, \d{1,2}:\d{2}")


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

    Handles multi-line messages by detecting continuation lines that lack timestamps.
    """
    export = ChatExport()
    lines = text.strip().split("\n")
    current_message = None

    for line in lines:
        # Check if this is a new message (has timestamp) or continuation
        if CONTINUATION_PATTERN.match(line):
            # This line starts with a timestamp - could be new message
            match = MESSAGE_PATTERN.match(line)
            if match:
                # Save previous message if exists
                if current_message:
                    export.messages.append(current_message)
                    export.participants.add(current_message.sender)

                timestamp, sender, content = match.groups()
                attach_match = ATTACHMENT_PATTERN.match(content)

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
                else:
                    current_message = Message(
                        timestamp=timestamp,
                        sender=sender,
                        content=content,
                    )
            elif current_message:
                # Timestamp-like line but not a valid message - append to current
                current_message.content += "\n" + line
        elif current_message and line:
            # Continuation of previous message (no timestamp prefix)
            current_message.content += "\n" + line

    # Don't forget the last message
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


def transcribe_voice_message(audio_path: Path, client: OpenAI) -> str:
    """Transcribe a voice message using OpenAI Whisper API."""
    # Convert opus to ogg if needed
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
        with open(file_to_transcribe, "rb") as audio_file:
            transcription = client.audio.transcriptions.create(
                model="whisper-1",
                file=audio_file,
                response_format="text"
            )
        return transcription.strip()
    except Exception as e:
        return f"[Transcription failed: {e}]"
    finally:
        # Clean up converted file
        if converted and file_to_transcribe.exists():
            file_to_transcribe.unlink()


def transcribe_all_voice_messages(export: ChatExport, client: OpenAI) -> None:
    """Transcribe all voice messages in the export.

    Continues processing even if individual transcriptions fail.
    """
    if not export.extracted_dir:
        return

    total = len(export.voice_messages)
    success_count = 0
    fail_count = 0

    for i, voice_file in enumerate(export.voice_messages, 1):
        audio_path = export.extracted_dir / voice_file
        if audio_path.exists():
            print(f"  [{i}/{total}] Transcribing: {voice_file}")
            try:
                transcription = transcribe_voice_message(audio_path, client)
                export.transcriptions[voice_file] = transcription

                # Update message with transcription
                for msg in export.messages:
                    if msg.attachment_name == voice_file:
                        msg.transcription = transcription

                if not transcription.startswith("[Transcription failed"):
                    success_count += 1
                else:
                    fail_count += 1
                    print(f"    Warning: {transcription}")
            except Exception as e:
                fail_count += 1
                print(f"    Error transcribing {voice_file}: {e}")
        else:
            fail_count += 1
            print(f"  [{i}/{total}] File not found: {voice_file}")

    print(f"  Transcription complete: {success_count} succeeded, {fail_count} failed")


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


def print_chat_summary(stats: dict) -> None:
    """Print a summary of the chat statistics."""
    print("\n" + "=" * 50)
    print("  Chat Summary")
    print("=" * 50)
    print(f"  Messages:     {stats['total_messages']}")
    print(f"  Participants: {stats['participant_count']}")
    if stats["first_message"] and stats["last_message"]:
        print(f"  Date range:   {stats['first_message']} to {stats['last_message']}")
    print(f"  Voice msgs:   {stats['voice_messages']}")
    print(f"  Images:       {stats['images']}")
    print(f"  Videos:       {stats['videos']}")
    if stats["other_files"]:
        print(f"  Other files:  {stats['other_files']}")
    print("-" * 50)
    for participant, count in sorted(stats["message_counts"].items()):
        print(f"  {participant}: {count} messages")
    print("=" * 50 + "\n")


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
            elif msg.attachment_type == "image":
                lines.append(f"[{msg.timestamp}] {msg.sender}: [Image: {msg.attachment_name}]")
            elif msg.attachment_type == "video":
                lines.append(f"[{msg.timestamp}] {msg.sender}: [Video: {msg.attachment_name}]")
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
        # Escape special Typst characters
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
            elif msg.attachment_type == "image":
                lines.append(f'#text(size: 9pt, fill: gray)[{timestamp}]')
                lines.append(f'#text(weight: "bold")[{sender}]: #text(fill: green)[\\[Image\\]]')
                lines.append('')
            elif msg.attachment_type == "video":
                lines.append(f'#text(size: 9pt, fill: gray)[{timestamp}]')
                lines.append(f'#text(weight: "bold")[{sender}]: #text(fill: purple)[\\[Video\\]]')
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
            print(f"Typst error: {result.stderr}")
            return False
        return True
    except FileNotFoundError:
        print("Warning: Typst not found. Install with: cargo install typst-cli")
        return False


def generate_html_chat(export: ChatExport, output_path: Path, media_dir: Path) -> None:
    """Generate interactive HTML chat viewer."""

    # Assign colors to participants
    colors = ["#DCF8C6", "#E3F2FD", "#FFF3E0", "#F3E5F5", "#E8F5E9", "#FFEBEE"]
    participant_colors = {}
    for i, p in enumerate(sorted(export.participants)):
        participant_colors[p] = colors[i % len(colors)]

    # Calculate relative path from HTML to media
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
                content_html = f'''
                    <div class="video-message">
                        <video controls>
                            <source src="{media_rel}/{msg.attachment_name}" type="video/mp4">
                            Your browser does not support video.
                        </video>
                    </div>
                '''
            else:
                content_html = f'<div class="attachment">[Attachment: {msg.attachment_name}]</div>'
        else:
            content_html = f'<div class="text">{msg.content}</div>'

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

        /* Modal for full-size images */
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


def process_whatsapp_export(
    zip_path: Path,
    output_base: Path | None = None,
    transcribe: bool = True,
    generate_pdf_output: bool = True,
    generate_html: bool = True,
) -> None:
    """
    Full processing pipeline for WhatsApp export.

    Creates:
    - elements/chat.txt (original)
    - elements/constructed-chat.txt (with transcriptions)
    - elements/chat.typ (Typst source)
    - elements/chat.pdf (if Typst available)
    - elements/chat.html (interactive viewer)
    - analysis/participants.json
    """
    print(f"Processing: {zip_path}")

    if output_base is None:
        output_base = zip_path.parent / "output"

    # Create directory structure
    elements_dir = output_base / "elements"
    analysis_dir = output_base / "analysis"
    extracted_dir = output_base / "extracted"

    elements_dir.mkdir(parents=True, exist_ok=True)
    analysis_dir.mkdir(parents=True, exist_ok=True)

    # Extract ZIP
    print("Extracting archive...")
    export = extract_whatsapp_export(zip_path, extracted_dir)

    # Copy original chat.txt
    for f in extracted_dir.iterdir():
        if f.suffix == ".txt":
            shutil.copy(f, elements_dir / "chat.txt")
            break

    # Print summary statistics
    stats = get_chat_statistics(export)
    print_chat_summary(stats)

    # Transcribe voice messages
    if transcribe and export.voice_messages:
        api_key = os.getenv("OPENAI_API_KEY")
        if api_key:
            print("Transcribing voice messages...")
            client = OpenAI(api_key=api_key)
            transcribe_all_voice_messages(export, client)
        else:
            print("Warning: OPENAI_API_KEY not set. Skipping transcription.")

    # Generate outputs
    print("Generating participants analysis...")
    generate_participants_json(export, analysis_dir / "participants.json")

    print("Generating constructed chat...")
    generate_constructed_chat(export, elements_dir / "constructed-chat.txt")

    if generate_pdf_output:
        print("Generating Typst source...")
        typst_path = elements_dir / "chat.typ"
        generate_typst_file(export, typst_path)

        print("Compiling PDF...")
        if generate_pdf(typst_path, elements_dir / "chat.pdf"):
            print("  PDF generated successfully")

    if generate_html:
        print("Generating HTML chat viewer...")
        generate_html_chat(export, elements_dir / "chat.html", extracted_dir)

    print(f"\nDone! Output saved to: {output_base}")
    print(f"  - Elements: {elements_dir}")
    print(f"  - Analysis: {analysis_dir}")
    print(f"  - Extracted media: {extracted_dir}")


def interactive_mode() -> tuple[Path, Path, bool, bool, bool]:
    """Run interactive CLI to gather user inputs."""
    print("\n" + "=" * 50)
    print("  WhatsApp Export Unpacker - Interactive Mode")
    print("=" * 50 + "\n")

    # Get ZIP file path
    while True:
        zip_input = input("Enter path to WhatsApp export ZIP file: ").strip()
        if not zip_input:
            print("  Error: Path cannot be empty.\n")
            continue
        zip_path = Path(zip_input).expanduser().resolve()
        if not zip_path.exists():
            print(f"  Error: File not found: {zip_path}\n")
            continue
        if not zip_path.suffix.lower() == ".zip":
            print("  Warning: File does not have .zip extension.")
            confirm = input("  Continue anyway? [y/N]: ").strip().lower()
            if confirm != "y":
                continue
        break

    # Get output directory
    default_output = zip_path.parent / "output"
    output_input = input(f"Enter output directory [{default_output}]: ").strip()
    if output_input:
        output_path = Path(output_input).expanduser().resolve()
    else:
        output_path = default_output

    # Options
    print("\nOptions:")
    transcribe = input("  Transcribe voice messages? [Y/n]: ").strip().lower() != "n"
    generate_pdf = input("  Generate PDF output? [Y/n]: ").strip().lower() != "n"
    generate_html = input("  Generate HTML viewer? [Y/n]: ").strip().lower() != "n"

    print("\n" + "-" * 50)
    print(f"  Input:      {zip_path}")
    print(f"  Output:     {output_path}")
    print(f"  Transcribe: {'Yes' if transcribe else 'No'}")
    print(f"  PDF:        {'Yes' if generate_pdf else 'No'}")
    print(f"  HTML:       {'Yes' if generate_html else 'No'}")
    print("-" * 50 + "\n")

    confirm = input("Proceed with these settings? [Y/n]: ").strip().lower()
    if confirm == "n":
        print("Aborted.")
        exit(0)

    return zip_path, output_path, transcribe, generate_pdf, generate_html


def main():
    parser = argparse.ArgumentParser(
        description="Extract, transcribe, and reconstruct WhatsApp chat exports"
    )
    parser.add_argument(
        "zip_file",
        type=Path,
        nargs="?",
        default=None,
        help="Path to WhatsApp export ZIP file (omit for interactive mode)",
    )
    parser.add_argument(
        "-o", "--output",
        type=Path,
        default=None,
        help="Output base directory (default: ./output)",
    )
    parser.add_argument(
        "-i", "--interactive",
        action="store_true",
        help="Run in interactive mode",
    )
    parser.add_argument(
        "--no-transcribe",
        action="store_true",
        help="Skip voice message transcription",
    )
    parser.add_argument(
        "--no-pdf",
        action="store_true",
        help="Skip PDF generation",
    )
    parser.add_argument(
        "--no-html",
        action="store_true",
        help="Skip HTML generation",
    )

    args = parser.parse_args()

    # Use interactive mode if no zip file provided or -i flag set
    if args.zip_file is None or args.interactive:
        zip_path, output_path, transcribe, generate_pdf, generate_html = interactive_mode()
    else:
        zip_path = args.zip_file
        output_path = args.output
        transcribe = not args.no_transcribe
        generate_pdf = not args.no_pdf
        generate_html = not args.no_html

    try:
        process_whatsapp_export(
            zip_path,
            output_path,
            transcribe=transcribe,
            generate_pdf_output=generate_pdf,
            generate_html=generate_html,
        )
    except FileNotFoundError as e:
        print(f"Error: {e}")
        return 1
    except ValueError as e:
        print(f"Error: {e}")
        return 1

    return 0


if __name__ == "__main__":
    exit(main())
