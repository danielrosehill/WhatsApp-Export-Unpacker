# WhatsApp Export Unpacker

![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

A Python tool for extracting, reconstructing, and preserving WhatsApp chat exports. Designed for digital forensics, evidence preservation, and investigative workflows.

## How to Export a WhatsApp Chat

Before using this tool, you need to export a chat from WhatsApp:

### On Android

1. Open WhatsApp and navigate to the chat you want to export
2. Tap the three-dot menu in the top right
3. Select **More** → **Export chat**
4. Choose **Include media** when prompted
5. Select a destination (email, cloud storage, or file manager)
6. The export will be saved as a ZIP file

<details>
<summary>View step-by-step screenshots</summary>

| Step 1 | Step 2 | Step 3 |
|--------|--------|--------|
| ![Step 1](how-to/1.png) | ![Step 2](how-to/2.png) | ![Step 3](how-to/3.png) |

| Step 4 | Step 5 |
|--------|--------|
| ![Step 4](how-to/4.png) | ![Step 5](how-to/5.png) |

</details>

### On iOS

1. Open WhatsApp and navigate to the chat you want to export
2. Tap the contact/group name at the top
3. Scroll down and tap **Export Chat**
4. Choose **Attach Media** when prompted
5. Select a destination (AirDrop, email, Files, etc.)
6. The export will be saved as a ZIP file

### What's in the Export?

The ZIP file contains:
- A `.txt` file with the chat history
- Voice messages (`.opus` files)
- Images (`.jpg`, `.png`, etc.)
- Videos (`.mp4`, etc.)
- Other shared files

## Purpose

This script processes WhatsApp chat export ZIP files and reconstructs them into multiple formats suitable for analysis, archival, and presentation. It handles text messages, images, videos, and voice messages—with automatic transcription of audio using OpenAI's Whisper API.

### Use Cases

- **Digital Forensics** — Preserve and organize chat evidence with full media inventories
- **Evidence Preservation** — Generate archival-quality PDFs with transcribed voice messages
- **Investigations** — Create searchable, structured outputs from raw WhatsApp exports
- **Legal Documentation** — Produce presentation-ready HTML and PDF formats

## Features

- **Archive Extraction** — Unpacks WhatsApp export ZIP files and organizes contents
- **Chat Parsing** — Identifies participants, timestamps, and message types
- **Voice Transcription** — Transcribes audio messages using OpenAI Whisper API
- **Reconstructed Chat** — Generates a consolidated text file with transcriptions inline
- **PDF Generation** — Creates formatted PDF documents via Typst
- **HTML Viewer** — Produces a static HTML page that simulates the WhatsApp interface

## Screenshots

### Constructed Chat (Text Output)
The reconstructed chat file with voice message transcriptions inserted inline:

![Constructed Chat](screenshots/constructed-chat.png)

### HTML Chat Viewer
An interactive HTML page simulating the WhatsApp interface with embedded media and transcriptions:

![HTML Viewer](screenshots/html-1.png)

Voice message transcriptions appear below the audio player, generated via Whisper API:

![HTML Viewer with Transcription](screenshots/html-2.png)

### PDF Output
A formatted PDF document suitable for archival and presentation:

![PDF Output](screenshots/pdf.png)

## Installation

### Requirements

- Python 3.10+
- FFmpeg (for audio conversion)
- Typst (optional, for PDF generation)

### Setup

```bash
# Clone the repository
git clone https://github.com/danielrosehill/WhatsApp-Export-Unpacker.git
cd WhatsApp-Export-Unpacker

# Create virtual environment
uv venv
source .venv/bin/activate

# Install dependencies
uv pip install -r requirements.txt
```

Or with standard pip:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### API Key Configuration

Copy the example environment file and add your API key:

```bash
cp .env.example .env
```

Then edit `.env` and add your OpenAI API key:

```
OPENAI_API_KEY=sk-your-api-key-here
```

You can get an API key at: https://platform.openai.com/api-keys

### Optional: Install Typst for PDF Generation

```bash
# Via cargo
cargo install typst-cli

# Or via package manager (Ubuntu/Debian)
sudo apt install typst
```

## Usage

### Interactive Mode (Recommended)

Simply run the script without arguments to enter interactive mode:

```bash
python wa_extractor.py
```

You'll be guided through the process:

```
==================================================
  WhatsApp Export Unpacker - Interactive Mode
==================================================

Enter path to WhatsApp export ZIP file: ~/Downloads/WhatsApp Chat.zip
Enter output directory [/home/user/Downloads/output]: ./my-export

Options:
  Transcribe voice messages? [Y/n]: y
  Generate PDF output? [Y/n]: y
  Generate HTML viewer? [Y/n]: y

--------------------------------------------------
  Input:      /home/user/Downloads/WhatsApp Chat.zip
  Output:     /home/user/my-export
  Transcribe: Yes
  PDF:        Yes
  HTML:       Yes
--------------------------------------------------

Proceed with these settings? [Y/n]: y
```

### Command-Line Mode

For scripting or quick usage, provide arguments directly:

```bash
python wa_extractor.py /path/to/whatsapp-export.zip
```

### With Custom Output Directory

```bash
python wa_extractor.py /path/to/export.zip -o /path/to/output
```

### Skip Transcription

```bash
python wa_extractor.py /path/to/export.zip --no-transcribe
```

### Skip PDF Generation

```bash
python wa_extractor.py /path/to/export.zip --no-pdf
```

### Skip HTML Generation

```bash
python wa_extractor.py /path/to/export.zip --no-html
```

### Force Interactive Mode

```bash
python wa_extractor.py -i
```

### All Options

```bash
python wa_extractor.py --help
```

## Output Structure

```
output/
├── elements/
│   ├── chat.txt              # Original chat text
│   ├── constructed-chat.txt  # Reconstructed with transcriptions
│   ├── chat.typ              # Typst source file
│   ├── chat.pdf              # Generated PDF
│   └── chat.html             # Interactive HTML viewer
├── analysis/
│   └── participants.json     # Participant statistics
└── extracted/
    ├── *.opus                # Voice messages
    ├── *.jpg                 # Images
    ├── *.mp4                 # Videos
    └── ...                   # Other media files
```

## How It Works

1. **Extraction** — The ZIP file is unpacked and files are categorized by type (voice, image, video, other)

2. **Parsing** — The chat text file is parsed to identify message timestamps, senders, and content types. Multi-line messages are handled correctly.

3. **Summary** — A chat summary is displayed showing message counts, participant statistics, date range, and media inventory

4. **Transcription** — Voice messages (`.opus` files) are converted to `.ogg` format and transcribed using OpenAI's Whisper API. Progress is shown for each file.

5. **Reconstruction** — A consolidated chat file is generated with voice message transcriptions inserted inline

6. **PDF Generation** — A Typst source file is created and compiled to PDF, with formatted timestamps, sender names, and transcriptions

7. **HTML Generation** — An interactive HTML page is generated that simulates the WhatsApp interface, complete with playable audio, viewable images, and embedded transcriptions

## Dependencies

| Package | Purpose |
|---------|---------|
| `openai` | Whisper API for voice transcription |
| `python-dotenv` | Environment variable management |

### System Dependencies

| Tool | Purpose | Required |
|------|---------|----------|
| `ffmpeg` | Audio format conversion | Yes (for transcription) |
| `typst` | PDF compilation | Optional |

## Limitations

- Requires OpenAI API key for voice transcription
- WhatsApp export format may vary by platform/version
- Large exports with many voice messages may incur API costs

## Privacy & Security

This tool processes personal chat data. Please be aware:

- **Local processing**: All file extraction and parsing happens locally on your machine
- **API calls**: Voice transcriptions are sent to OpenAI's Whisper API. Review [OpenAI's data usage policy](https://openai.com/policies/api-data-usage-policies)
- **No data collection**: This tool does not collect, store, or transmit any data beyond the Whisper API calls
- **Output storage**: Generated files remain on your local system—handle them according to your security requirements
- **Sensitive content**: Chat exports may contain personal information, media, and private conversations. Store outputs securely and share responsibly

For maximum privacy, use the `--no-transcribe` flag to skip API calls entirely.

## Troubleshooting

### "No chat text file found in ZIP"

The export may be malformed or from an unsupported WhatsApp version. Verify the ZIP contains a `.txt` file with chat messages.

### Transcription fails with "Could not convert opus file"

FFmpeg is required for audio conversion. Install it:
```bash
# Ubuntu/Debian
sudo apt install ffmpeg

# macOS
brew install ffmpeg

# Windows
# Download from https://ffmpeg.org/download.html
```

### PDF generation fails

Typst is optional but required for PDF output. Install it:
```bash
# Via cargo
cargo install typst-cli

# Ubuntu/Debian (if available)
sudo apt install typst
```

### "Invalid API Key" error

Verify your OpenAI API key is correctly set in `.env`:
```bash
cat .env  # Should show OPENAI_API_KEY=sk-...
```

### Messages appear out of order or merged

WhatsApp export formats vary by device and app version. If parsing issues occur, please open an issue with a sample (with sensitive content redacted).

### Audio doesn't play in HTML viewer

The HTML viewer uses relative paths to the `extracted/` directory. Ensure the HTML file and `extracted/` folder remain in the same relative location.

## License

MIT License

## Author

Daniel Rosehill
[danielrosehill.com](https://danielrosehill.com)
