"""
WhatsApp Export Unpacker - Web UI

Flask application providing a drag-and-drop interface for processing WhatsApp exports.
"""

import os
import shutil
import tempfile
import uuid
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, send_file, send_from_directory
from openai import OpenAI

from processor import (
    ALIAS_POOLS,
    apply_anonymization,
    extract_whatsapp_export,
    generate_constructed_chat,
    generate_html_chat,
    generate_participants_json,
    generate_pdf,
    generate_random_alias,
    generate_typst_file,
    get_chat_statistics,
    transcribe_all_videos,
    transcribe_all_voice_messages,
)

load_dotenv()

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 500 * 1024 * 1024  # 500MB max

# Store processing state in memory (for single-user local use)
processing_jobs = {}


def get_upload_dir():
    """Get or create the upload directory."""
    upload_dir = Path(tempfile.gettempdir()) / "whatsapp-unpacker"
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir


@app.route('/')
def index():
    """Serve the main UI."""
    return render_template('index.html')


@app.route('/upload', methods=['POST'])
def upload():
    """Handle ZIP file upload and initial parsing."""
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400

    file = request.files['file']
    if not file.filename:
        return jsonify({'error': 'No file selected'}), 400

    if not file.filename.lower().endswith('.zip'):
        return jsonify({'error': 'File must be a ZIP archive'}), 400

    # Create job directory
    job_id = str(uuid.uuid4())
    job_dir = get_upload_dir() / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    # Save uploaded file
    zip_path = job_dir / file.filename
    file.save(zip_path)

    try:
        # Extract and parse
        extracted_dir = job_dir / "extracted"
        export = extract_whatsapp_export(zip_path, extracted_dir)
        stats = get_chat_statistics(export)

        # Store job state
        processing_jobs[job_id] = {
            'zip_path': zip_path,
            'export': export,
            'stats': stats,
            'output_dir': job_dir / "output",
        }

        return jsonify({
            'job_id': job_id,
            'chat_name': export.chat_name,
            'participants': stats['participants'],
            'message_counts': stats['message_counts'],
            'total_messages': stats['total_messages'],
            'voice_messages': stats['voice_messages'],
            'videos': stats['videos'],
            'images': stats['images'],
            'first_message': stats['first_message'],
            'last_message': stats['last_message'],
        })

    except Exception as e:
        # Clean up on error
        shutil.rmtree(job_dir, ignore_errors=True)
        return jsonify({'error': str(e)}), 500


@app.route('/process', methods=['POST'])
def process():
    """Process the export with selected options."""
    data = request.get_json()
    job_id = data.get('job_id')

    if not job_id or job_id not in processing_jobs:
        return jsonify({'error': 'Invalid job ID'}), 400

    job = processing_jobs[job_id]
    export = job['export']
    output_dir = job['output_dir']

    # Get options
    transcribe_voice = data.get('transcribe_voice', False)
    transcribe_videos = data.get('transcribe_videos', False)
    generate_pdf_output = data.get('generate_pdf', False)
    generate_html = data.get('generate_html', True)
    anonymization = data.get('anonymization', {})

    # Apply anonymization
    if anonymization:
        mapping = {}
        alias_style = anonymization.get('style', 'human')
        used_aliases = set()
        participant_settings = anonymization.get('participants', {})

        for participant in list(export.participants):
            settings = participant_settings.get(participant, {})
            action = settings.get('action', 'keep')

            if action == 'keep':
                mapping[participant] = participant
            elif action == 'random':
                alias = generate_random_alias(alias_style, used_aliases)
                used_aliases.add(alias)
                mapping[participant] = alias
            elif action == 'custom':
                custom_name = settings.get('custom', participant)
                mapping[participant] = custom_name if custom_name else participant

        apply_anonymization(export, mapping)

    # Create output directories
    elements_dir = output_dir / "elements"
    analysis_dir = output_dir / "analysis"
    elements_dir.mkdir(parents=True, exist_ok=True)
    analysis_dir.mkdir(parents=True, exist_ok=True)

    generated_files = []

    try:
        # Get OpenAI client if needed
        client = None
        if (transcribe_voice or transcribe_videos) and os.getenv("OPENAI_API_KEY"):
            client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

        # Transcribe voice messages
        if transcribe_voice and export.voice_messages and client:
            transcribe_all_voice_messages(export, client)

        # Transcribe videos
        if transcribe_videos and export.videos and client:
            transcribe_all_videos(export, client)

        # Generate participants analysis
        generate_participants_json(export, analysis_dir / "participants.json")
        generated_files.append({
            'name': 'participants.json',
            'path': 'analysis/participants.json',
            'type': 'json'
        })

        # Generate constructed chat
        generate_constructed_chat(export, elements_dir / "constructed-chat.txt")
        generated_files.append({
            'name': 'constructed-chat.txt',
            'path': 'elements/constructed-chat.txt',
            'type': 'text'
        })

        # Generate PDF
        if generate_pdf_output:
            typst_path = elements_dir / "chat.typ"
            pdf_path = elements_dir / "chat.pdf"
            generate_typst_file(export, typst_path)
            generated_files.append({
                'name': 'chat.typ',
                'path': 'elements/chat.typ',
                'type': 'typst'
            })

            if generate_pdf(typst_path, pdf_path):
                generated_files.append({
                    'name': 'chat.pdf',
                    'path': 'elements/chat.pdf',
                    'type': 'pdf'
                })

        # Generate HTML
        if generate_html:
            html_path = elements_dir / "chat.html"
            generate_html_chat(export, html_path, export.extracted_dir)
            generated_files.append({
                'name': 'chat.html',
                'path': 'elements/chat.html',
                'type': 'html',
                'preview': True
            })

        return jsonify({
            'success': True,
            'files': generated_files,
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/preview/<job_id>')
def preview(job_id):
    """Serve the generated HTML preview."""
    if job_id not in processing_jobs:
        return "Job not found", 404

    job = processing_jobs[job_id]
    html_path = job['output_dir'] / "elements" / "chat.html"

    if not html_path.exists():
        return "HTML not generated", 404

    return send_file(html_path)


@app.route('/preview/<job_id>/extracted/<path:filename>')
def preview_media(job_id, filename):
    """Serve media files for the preview."""
    if job_id not in processing_jobs:
        return "Job not found", 404

    job = processing_jobs[job_id]
    export = job['export']

    if not export.extracted_dir:
        return "Media not found", 404

    return send_from_directory(export.extracted_dir, filename)


@app.route('/download/<job_id>/<path:filepath>')
def download(job_id, filepath):
    """Download generated files."""
    if job_id not in processing_jobs:
        return "Job not found", 404

    job = processing_jobs[job_id]
    file_path = job['output_dir'] / filepath

    if not file_path.exists():
        return "File not found", 404

    return send_file(file_path, as_attachment=True)


@app.route('/alias-styles')
def alias_styles():
    """Get available alias styles."""
    return jsonify({
        'styles': list(ALIAS_POOLS.keys()),
        'samples': {k: v[:5] for k, v in ALIAS_POOLS.items()}
    })


@app.route('/cleanup/<job_id>', methods=['POST'])
def cleanup(job_id):
    """Clean up job files."""
    if job_id in processing_jobs:
        job = processing_jobs[job_id]
        job_dir = job['output_dir'].parent
        shutil.rmtree(job_dir, ignore_errors=True)
        del processing_jobs[job_id]

    return jsonify({'success': True})


if __name__ == '__main__':
    print("\n" + "=" * 50)
    print("  WhatsApp Export Unpacker - Web UI")
    print("=" * 50)
    print("\n  Open http://127.0.0.1:5000 in your browser")
    print("  Press Ctrl+C to stop the server\n")

    app.run(host='127.0.0.1', port=5000, debug=False)
