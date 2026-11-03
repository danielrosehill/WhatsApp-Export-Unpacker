# WhatsApp Export Unpacker

![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

**Write-up:** [Transcribe a WhatsApp chat export, voice messages included](https://blog.danielrosehill.com/posts/whatsapp-export-unpacker-transcribe-voice-notes-kb9xhg/)

A Python tool with a local web UI for extracting, reconstructing, and preserving WhatsApp chat exports. Designed for digital forensics, evidence preservation, and investigative workflows.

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
| ![Step 1](screenshots/how-to/1.png) | ![Step 2](screenshots/how-to/2.png) | ![Step 3](screenshots/how-to/3.png) |

| Step 4 | Step 5 |
|--------|--------|
| ![Step 4](screenshots/how-to/4.png) | ![Step 5](screenshots/how-to/5.png) |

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

This tool provides a local web interface for processing WhatsApp chat export ZIP files. It reconstructs chats into multiple formats suitable for analysis, archival, and presentation—with automatic transcription of audio and video using OpenAI's Whisper API.

### Use Cases

- **Digital Forensics** — Preserve and organize chat evidence with full media inventories
- **Evidence Preservation** — Generate archival-quality PDFs with transcribed voice messages
- **Investigations** — Create searchable, structured outputs from raw WhatsApp exports
- **Legal Documentation** — Produce presentation-ready HTML and PDF formats
- **Privacy** — Anonymize participant names before sharing or archiving

## Features

- **Web-Based Interface** — WhatsApp-themed drag-and-drop UI with a gradient background matching WhatsApp's signature green
- **Interactive Statistics** — Grid display showing message counts, participant counts, voice messages, videos, and images at a glance
- **Archive Extraction** — Unpacks WhatsApp export ZIP files and organizes contents
- **Chat Parsing** — Identifies participants, timestamps, and message types with date range detection
- **Voice Transcription** — Transcribes audio messages using OpenAI Whisper API
- **Video Transcription** — Extracts and transcribes audio from video files
- **Participant Anonymization** — Multiple alias styles (Human Names, Generic, Codenames) plus custom name support
- **PDF Generation** — Creates formatted PDF documents via Typst
- **HTML Viewer** — Produces a static HTML page that simulates the WhatsApp interface
- **Live Preview** — Inline HTML preview directly in the results page

## Screenshots

### Web Interface Workflow

**Step 1: Upload & Statistics**

After uploading, view chat statistics and configure processing options:

![Statistics and Options](screenshots/webui/1.png)

**Step 2: Anonymize Participants**

Choose how to display each participant - keep original, random alias, or custom name:

![Anonymization](screenshots/webui/2.png)

![Custom Name](screenshots/webui/3.png)

**Step 3: Processing**

![Processing](screenshots/webui/4.png)

**Step 4: Results**

Download generated files including PDF, HTML viewer, and chat reconstruction:

![Results](screenshots/webui/5.png)

**Step 5: HTML Viewer with Transcriptions**

The HTML viewer shows voice messages with automatic Whisper transcriptions:

![HTML Viewer](screenshots/webui/6.png)

### CLI Version Screenshots

For reference, the CLI version produces similar outputs:

| Constructed Chat | HTML Viewer | PDF Output |
|-----------------|-------------|------------|
| ![Constructed Chat](screenshots/cli-version/constructed-chat.png) | ![HTML Viewer](screenshots/cli-version/html-1.png) | ![PDF](screenshots/cli-version/pdf.png) |

## Installation

### Requirements

- Python 3.10+
- FFmpeg (for audio/video processing)
- Typst (optional, for PDF generation)

### Quick Setup (Recommended)

```bash
# Clone the repository
git clone https://github.com/danielrosehill/WhatsApp-Export-Unpacker.git
cd WhatsApp-Export-Unpacker

# Run the installer
./install.sh
```

The installer will:
- Create a virtual environment using `uv`
- Install all dependencies (Flask, OpenAI, etc.)
- Set up the `.env` file for API configuration

### Manual Setup

If you prefer manual setup or don't have `uv` installed:

```bash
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

### Starting the Web UI

After running `./install.sh`, launch the web interface:

```bash
./wa-unpack
```

Then open http://127.0.0.1:5000 in your browser.

### Using the Web Interface

1. **Upload** — Drag and drop your WhatsApp export ZIP file onto the upload zone (or click to browse). The zone features a WhatsApp-themed green gradient with visual feedback during upload.

2. **Review Statistics** — After upload, a statistics grid displays:
   - Total messages
   - Number of participants
   - Voice message count
   - Video count
   - Image count
   - Date range (first to last message)

3. **Configure Processing Options**:
   - **Transcribe Voice Messages** — Convert `.opus` audio to text via OpenAI Whisper (enabled by default)
   - **Transcribe Videos** — Extract and transcribe audio from video files
   - **Generate PDF** — Create a formatted PDF document via Typst (enabled by default)
   - **Generate HTML Viewer** — Create an interactive chat viewer (enabled by default)

4. **Anonymize Participants** — A table displays each participant with their message count. For each:
   - **Keep** — Use their original name
   - **Random** — Generate an alias from the selected style
   - **Custom** — Enter your own replacement name

   Choose an **Alias Style** from the dropdown:
   - **Human Names** — Alice, Bob, Carol, etc.
   - **Generic** — Participant A, Participant B, etc.
   - **Codenames** — Alpha, Bravo, Charlie, etc.

5. **Process** — Click "Process Export" to generate outputs. A progress bar shows processing status.

6. **Results** — View generated files with download buttons. If HTML was generated, an inline preview displays the chat viewer directly in the browser. Click "Process Another Export" to start over.

## Output Structure

```
output/
├── elements/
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

1. **Upload & Parse** — The ZIP file is uploaded, extracted, and parsed to detect participants, messages, and media. Statistics are calculated and displayed in a grid.

2. **Configuration** — Select processing options (transcription, PDF, HTML) and configure participant anonymization with your preferred alias style.

3. **Processing** — The backend processes the export:
   - Voice messages (`.opus` files) are converted and transcribed via OpenAI Whisper
   - Videos are optionally transcribed by extracting their audio
   - Participant names are replaced with aliases if configured
   - A consolidated chat file is generated with transcriptions inserted inline
   - A Typst source file is created and compiled to PDF (if enabled)
   - An interactive HTML page simulating the WhatsApp interface is generated (if enabled)

4. **Results** — Generated files are listed with download buttons. HTML output includes an inline preview iframe showing the reconstructed chat.

## Dependencies

| Package | Purpose |
|---------|---------|
| `flask` | Web UI framework |
| `openai` | Whisper API for transcription |
| `python-dotenv` | Environment variable management |

### System Dependencies

| Tool | Purpose | Required |
|------|---------|----------|
| `ffmpeg` | Audio/video format conversion | Yes (for transcription) |
| `typst` | PDF compilation | Optional |

## Limitations

- Requires OpenAI API key for voice/video transcription
- WhatsApp export format may vary by platform/version
- Large exports with many voice messages may incur API costs
- Web UI is designed for single-user local use

## Privacy & Security

This tool processes personal chat data. Please be aware:

- **Local processing**: All file extraction and parsing happens locally on your machine
- **Local web server**: The Flask server runs only on localhost (127.0.0.1)
- **API calls**: Voice/video transcriptions are sent to OpenAI's Whisper API. Review [OpenAI's data usage policy](https://openai.com/policies/api-data-usage-policies)
- **No data collection**: This tool does not collect, store, or transmit any data beyond the Whisper API calls
- **Output storage**: Generated files remain on your local system—handle them according to your security requirements
- **Sensitive content**: Chat exports may contain personal information, media, and private conversations. Store outputs securely and share responsibly
- **Anonymization**: Use the anonymization feature to protect participant identities before sharing

For maximum privacy, disable transcription options to skip all API calls entirely.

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

### Audio/video doesn't play in HTML viewer

The HTML viewer uses relative paths to the `extracted/` directory. When downloading the HTML file, ensure you also have the extracted media files in the expected location.

### Port 5000 already in use

If another application is using port 5000, you can modify `app.py` to use a different port, or stop the conflicting application.

## Disclaimer

This project is not affiliated with, endorsed by, or connected to WhatsApp LLC or Meta Platforms, Inc. WhatsApp is a registered trademark of WhatsApp LLC. This is an independent tool that processes WhatsApp's standard export format.

## License

MIT License

## Author

Daniel Rosehill
[danielrosehill.com](https://danielrosehill.com)
