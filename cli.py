"""
WhatsApp Export Unpacker - CLI mode

Process a WhatsApp export ZIP directly from the command line, without the
web UI. Useful for big exports (multi-GB) or for scripting/batching.

Examples:
    # Generate everything (HTML + analysis JSON + constructed chat txt)
    python cli.py "C:/Users/mohdl/Downloads/WhatsApp Chat - X.zip"

    # Choose specific outputs
    python cli.py chat.zip --no-html --pdf

    # Transcribe voice messages (requires OPENAI_API_KEY in .env)
    python cli.py chat.zip --transcribe-voice

    # Save outputs to a specific directory
    python cli.py chat.zip --output "C:/Users/mohdl/ChatOutput"
"""

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from processor import (
    apply_anonymization,
    extract_whatsapp_export,
    generate_audio_index,
    generate_constructed_chat,
    generate_html_chat,
    generate_participants_json,
    generate_pdf,
    generate_random_alias,
    generate_transcriptions_json,
    generate_typst_file,
    get_chat_statistics,
    transcribe_all_videos,
    transcribe_all_voice_messages,
)

load_dotenv()


def humanize_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def main():
    parser = argparse.ArgumentParser(
        description="Process a WhatsApp export ZIP from the command line.",
        usage="python cli.py <zip-path> [options]",
    )
    parser.add_argument("zip", help="Path to the WhatsApp export .zip file")
    parser.add_argument(
        "-o", "--output",
        help="Output directory (default: <zip-name>.unpacker-output next to the zip)",
    )
    parser.add_argument("--html", dest="html", action="store_true", default=True,
                        help="Generate HTML chat viewer (default: on)")
    parser.add_argument("--no-html", dest="html", action="store_false",
                        help="Skip HTML generation")
    parser.add_argument("--pdf", action="store_true", default=False,
                        help="Generate PDF (requires typst installed)")
    parser.add_argument("--transcribe-voice", action="store_true", default=False,
                        help="Transcribe voice messages (requires OPENAI_API_KEY)")
    parser.add_argument("--transcribe-videos", action="store_true", default=False,
                        help="Transcribe videos (requires OPENAI_API_KEY)")
    parser.add_argument(
        "--anonymize", choices=["human", "generic", "codename"], default=None,
        help="Anonymize participants with random aliases of the given style",
    )
    args = parser.parse_args()

    zip_path = Path(args.zip).expanduser().resolve()
    if not zip_path.exists():
        print(f"ERROR: ZIP file not found: {zip_path}", file=sys.stderr)
        return 1
    if zip_path.suffix.lower() != ".zip":
        print(f"ERROR: Not a .zip file: {zip_path}", file=sys.stderr)
        return 1

    print(f"\n{'=' * 60}")
    print(f"  WhatsApp Export Unpacker - CLI")
    print(f"{'=' * 60}")
    print(f"  ZIP:      {zip_path}")
    print(f"  Size:     {humanize_bytes(zip_path.stat().st_size)}")
    print(f"  Output:   {args.output or '<zip-name>.unpacker-output'}")
    print(f"  Options:  html={args.html} pdf={args.pdf} "
          f"voice={args.transcribe_voice} videos={args.transcribe_videos} "
          f"anon={args.anonymize or 'off'}")
    print(f"{'=' * 60}\n")

    # 1. Extract
    print("[1/4] Extracting and parsing chat...")
    extracted_dir = (zip_path.parent / (zip_path.stem + ".extracted"))
    try:
        export = extract_whatsapp_export(zip_path, extracted_dir)
    except ValueError as e:
        print(f"\nERROR: {e}", file=sys.stderr)
        print("\nThis usually means the ZIP has no _chat.txt transcript.",
              file=sys.stderr)
        print("Re-export the chat from WhatsApp with 'Include media' — "
              "the text transcript is what this tool parses.", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"\nERROR extracting: {e}", file=sys.stderr)
        return 2

    stats = get_chat_statistics(export)
    print(f"  Chat name:       {export.chat_name}")
    print(f"  Participants:    {', '.join(sorted(export.participants))}")
    print(f"  Messages:        {stats['total_messages']:,}")
    print(f"  Voice messages:  {stats['voice_messages']}")
    print(f"  Images:          {stats['images']}")
    print(f"  Videos:          {stats['videos']}")
    print(f"  Other files:     {stats['other_files']}")
    print(f"  Date range:      {stats['first_message']}  ->  {stats['last_message']}")

    # 2. Anonymize
    if args.anonymize:
        print(f"\n[2/4] Anonymizing participants (style: {args.anonymize})...")
        mapping = {}
        used = set()
        for p in sorted(export.participants):
            alias = generate_random_alias(args.anonymize, used)
            used.add(alias)
            mapping[p] = alias
            print(f"  {p}  ->  {alias}")
        apply_anonymization(export, mapping)
    else:
        print("\n[2/4] Anonymization: off")

    # 3. Output dir
    output_dir = Path(args.output) if args.output else (zip_path.parent / (zip_path.stem + ".unpacker-output"))
    elements_dir = output_dir / "elements"
    analysis_dir = output_dir / "analysis"
    elements_dir.mkdir(parents=True, exist_ok=True)
    analysis_dir.mkdir(parents=True, exist_ok=True)

    # 4. Transcribe (optional)
    openai_key = os.getenv("OPENAI_API_KEY")
    if (args.transcribe_voice or args.transcribe_videos) and not openai_key:
        print("\nWARNING: OPENAI_API_KEY not set — skipping transcription.")
        args.transcribe_voice = False
        args.transcribe_videos = False

    if args.transcribe_voice or args.transcribe_videos:
        from openai import OpenAI
        client = OpenAI(api_key=openai_key)
        if args.transcribe_voice and export.voice_messages:
            print(f"\n[3/4] Transcribing {len(export.voice_messages)} voice messages...")
            transcribe_all_voice_messages(export, client,
                                          progress_callback=lambda s: print(f"  {s}"))
        if args.transcribe_videos and export.videos:
            print(f"\n[3/4] Transcribing {len(export.videos)} videos...")
            transcribe_all_videos(export, client,
                                  progress_callback=lambda s: print(f"  {s}"))
    else:
        print("\n[3/4] Transcription: off")

    # 5. Generate outputs
    print("\n[4/4] Generating outputs...")
    generated = []

    generate_participants_json(export, analysis_dir / "participants.json")
    generated.append(analysis_dir / "participants.json")
    print(f"  + {analysis_dir / 'participants.json'}")

    generate_audio_index(export, analysis_dir / "audio-index.json")
    generated.append(analysis_dir / "audio-index.json")
    print(f"  + {analysis_dir / 'audio-index.json'}")

    generate_transcriptions_json(export, analysis_dir / "transcriptions.json")
    generated.append(analysis_dir / "transcriptions.json")
    print(f"  + {analysis_dir / 'transcriptions.json'}")

    cc_path = elements_dir / "constructed-chat.txt"
    generate_constructed_chat(export, cc_path)
    generated.append(cc_path)
    print(f"  + {cc_path}")

    if args.html:
        html_path = elements_dir / "chat.html"
        generate_html_chat(export, html_path, export.extracted_dir)
        generated.append(html_path)
        print(f"  + {html_path}")

    if args.pdf:
        typst_path = elements_dir / "chat.typ"
        generate_typst_file(export, typst_path)
        print(f"  + {typst_path} (source)")
        pdf_path = elements_dir / "chat.pdf"
        if generate_pdf(typst_path, pdf_path):
            generated.append(pdf_path)
            print(f"  + {pdf_path}")
        else:
            print(f"  ! PDF generation failed (is 'typst' installed and on PATH?)")

    # Summary
    print(f"\n{'=' * 60}")
    print(f"  Done. {len(generated)} file(s) written.")
    print(f"  Output dir: {output_dir}")
    print(f"  Extracted media: {extracted_dir}")
    print(f"{'=' * 60}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
