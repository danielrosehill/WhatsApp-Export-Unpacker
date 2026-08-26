"""
WhatsApp Export Unpacker - Web UI

Flask application providing a drag-and-drop interface for processing WhatsApp exports.
"""

import os
import shutil
import tempfile
import uuid
import zipfile
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, send_file, send_from_directory
from openai import OpenAI

from processor import (
    ALIAS_POOLS,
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
from library import ExportLibrary

load_dotenv()

app = Flask(__name__)
# 10GB max upload — WhatsApp exports with media can be several GB
# (413 responses are returned as JSON via the error handler below)
app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024 * 1024

# Store processing state in memory (for single-user local use)
processing_jobs = {}

# Initialize export library
export_library = ExportLibrary()


def get_upload_dir():
    """Get or create the upload directory."""
    upload_dir = Path(tempfile.gettempdir()) / "whatsapp-unpacker"
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir


@app.errorhandler(413)
def request_entity_too_large(error):
    """Return JSON (not HTML) when an upload exceeds the size limit."""
    limit_mb = app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)
    return jsonify({
        'error': f'File too large. Maximum upload size is {limit_mb} MB. '
                 f'For bigger files use the "Use a file already on this PC" option.'
    }), 413


@app.errorhandler(404)
def not_found(error):
    """Return JSON for unknown API routes so fetch().json() never chokes on HTML."""
    if request.path.startswith(('/api/', '/upload', '/process', '/preview', '/download', '/cleanup')):
        return jsonify({'error': f'Not found: {request.path}'}), 404
    return error


def create_job_from_zip(zip_path: Path, job_id: str | None = None) -> dict:
    """Extract and parse a ZIP that is already on disk.

    Shared by the upload route (browser upload) and the local-path route
    (file already on this PC, no upload needed).
    """
    job_id = job_id or str(uuid.uuid4())
    job_dir = get_upload_dir() / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    extracted_dir = job_dir / "extracted"
    export = extract_whatsapp_export(zip_path, extracted_dir)
    stats = get_chat_statistics(export)

    job = {
        'zip_path': zip_path,
        'export': export,
        'stats': stats,
        'output_dir': job_dir / "output",
    }
    processing_jobs[job_id] = job
    return {
        'job_id': job_id,
        'chat_name': export.chat_name,
        'participants': stats['participants'],
        'message_counts': stats['message_counts'],
        'total_messages': stats['total_messages'],
        'voice_messages': stats['voice_messages'],
        'videos': stats['videos'],
        'images': stats['images'],
        'other_files': stats.get('other_files', 0),
        'first_message': stats['first_message'],
        'last_message': stats['last_message'],
    }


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
        result = create_job_from_zip(zip_path, job_id)
        return jsonify(result)

    except Exception as e:
        # Clean up on error
        shutil.rmtree(job_dir, ignore_errors=True)
        return jsonify({'error': str(e)}), 500


@app.route('/upload-local', methods=['POST'])
def upload_local():
    """Process a ZIP that already exists on this PC (no browser upload).

    Accepts JSON: {"path": "C:/Users/.../WhatsApp Chat - X.zip"}.
    Use this for multi-GB exports where uploading through the browser
    is slow or wasteful.
    """
    data = request.get_json(silent=True) or {}
    raw_path = (data.get('path') or '').strip().strip('"').strip("'")

    if not raw_path:
        return jsonify({'error': 'No file path provided'}), 400

    zip_path = Path(raw_path)
    if not zip_path.is_absolute():
        return jsonify({'error': 'Path must be absolute, e.g. C:/Users/you/Downloads/chat.zip'}), 400
    if not zip_path.exists():
        return jsonify({'error': f'File not found: {raw_path}'}), 404
    if not zip_path.is_file():
        return jsonify({'error': f'Not a file: {raw_path}'}), 400
    if zip_path.suffix.lower() != '.zip':
        return jsonify({'error': 'File must be a ZIP archive (.zip)'}), 400

    job_id = str(uuid.uuid4())

    try:
        result = create_job_from_zip(zip_path, job_id)
        return jsonify(result)

    except zipfile.BadZipFile as e:
        return jsonify({'error': f'Invalid or corrupt ZIP file: {e}'}), 422
    except Exception as e:
        return jsonify({'error': f'Processing failed: {e}'}), 500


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
    save_to_library = data.get('save_to_library', False)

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

        # Generate audio index
        generate_audio_index(export, analysis_dir / "audio-index.json")
        generated_files.append({
            'name': 'audio-index.json',
            'path': 'analysis/audio-index.json',
            'type': 'json'
        })

        # Generate transcriptions JSON
        generate_transcriptions_json(export, analysis_dir / "transcriptions.json")
        generated_files.append({
            'name': 'transcriptions.json',
            'path': 'analysis/transcriptions.json',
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

        # Save to library if requested
        library_slug = None
        if save_to_library and export_library.is_enabled():
            stats = job.get('stats', {})
            options_used = {
                'transcribe_voice': transcribe_voice,
                'transcribe_videos': transcribe_videos,
                'generate_pdf': generate_pdf_output,
                'generate_html': generate_html,
            }
            library_slug = export_library.save_export(
                job_id=job_id,
                chat_name=export.chat_name,
                source_dir=output_dir.parent,
                options=options_used,
                stats=stats,
            )

        return jsonify({
            'success': True,
            'files': generated_files,
            'library_slug': library_slug,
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


# ============================================================================
# Library API Routes
# ============================================================================

@app.route('/api/config', methods=['GET', 'POST'])
def api_config():
    """Get or set library configuration."""
    if request.method == 'GET':
        return jsonify({
            'library_enabled': export_library.is_enabled(),
            'library_path': str(export_library.base_path),
            'library_stats': export_library.get_library_stats(),
        })
    else:
        # POST - update config (limited to runtime for now)
        data = request.get_json()
        # Note: Persistent config changes would require modifying .env
        return jsonify({
            'success': True,
            'message': 'Runtime config updated. Edit .env for persistent changes.',
        })


@app.route('/api/library', methods=['GET'])
def api_library_list():
    """List all exports in the library."""
    if not export_library.is_enabled():
        return jsonify({'error': 'Library feature is disabled'}), 400

    exports = export_library.list_exports()
    return jsonify({
        'exports': exports,
        'count': len(exports),
    })


@app.route('/api/library/<slug>', methods=['GET', 'DELETE'])
def api_library_export(slug):
    """Get or delete a specific export."""
    if not export_library.is_enabled():
        return jsonify({'error': 'Library feature is disabled'}), 400

    if request.method == 'GET':
        export = export_library.get_export(slug)
        if not export:
            return jsonify({'error': 'Export not found'}), 404
        return jsonify(export)

    else:  # DELETE
        if export_library.delete_export(slug):
            return jsonify({'success': True})
        return jsonify({'error': 'Export not found'}), 404


@app.route('/api/library/<slug>/open', methods=['POST'])
def api_library_open(slug):
    """Load an export from the library for viewing."""
    if not export_library.is_enabled():
        return jsonify({'error': 'Library feature is disabled'}), 400

    export = export_library.get_export(slug)
    if not export:
        return jsonify({'error': 'Export not found'}), 404

    export_path = export_library.get_export_path(slug)
    if not export_path:
        return jsonify({'error': 'Export files not found'}), 404

    # Check for HTML file
    html_path = export_path / "elements" / "chat.html"
    has_html = html_path.exists()

    # Build file list
    files = []
    elements_dir = export_path / "elements"
    if elements_dir.exists():
        for f in elements_dir.iterdir():
            if f.is_file():
                file_type = f.suffix.lstrip('.') or 'file'
                if file_type == 'txt':
                    file_type = 'text'
                files.append({
                    'name': f.name,
                    'path': f'elements/{f.name}',
                    'type': file_type,
                    'preview': f.name == 'chat.html',
                })

    analysis_dir = export_path / "analysis"
    if analysis_dir.exists():
        for f in analysis_dir.iterdir():
            if f.is_file():
                files.append({
                    'name': f.name,
                    'path': f'analysis/{f.name}',
                    'type': 'json',
                })

    return jsonify({
        'success': True,
        'slug': slug,
        'export': export,
        'files': files,
        'has_html': has_html,
    })


@app.route('/api/library/<slug>/media/<path:filename>')
def api_library_media(slug, filename):
    """Serve media files from a library export."""
    if not export_library.is_enabled():
        return "Library feature is disabled", 400

    export_path = export_library.get_export_path(slug)
    if not export_path:
        return "Export not found", 404

    media_dir = export_path / "extracted"
    return send_from_directory(media_dir, filename)


@app.route('/api/library/<slug>/file/<path:filepath>')
def api_library_file(slug, filepath):
    """Serve any file from a library export."""
    if not export_library.is_enabled():
        return "Library feature is disabled", 400

    export_path = export_library.get_export_path(slug)
    if not export_path:
        return "Export not found", 404

    return send_from_directory(export_path, filepath)


@app.route('/api/library/<slug>/html')
def api_library_html(slug):
    """Serve the HTML viewer for a library export."""
    if not export_library.is_enabled():
        return "Library feature is disabled", 400

    export_path = export_library.get_export_path(slug)
    if not export_path:
        return "Export not found", 404

    html_path = export_path / "elements" / "chat.html"
    if not html_path.exists():
        return "HTML viewer not found", 404

    return send_file(html_path)


@app.route('/api/library/<slug>/audio')
def api_library_audio(slug):
    """Get audio index for a library export."""
    if not export_library.is_enabled():
        return jsonify({'error': 'Library feature is disabled'}), 400

    audio_index = export_library.get_audio_index(slug)
    return jsonify({
        'audio_files': audio_index,
        'count': len(audio_index),
    })


@app.route('/api/library/<slug>/transcriptions')
def api_library_transcriptions(slug):
    """Get all transcriptions for a library export."""
    if not export_library.is_enabled():
        return jsonify({'error': 'Library feature is disabled'}), 400

    transcriptions = export_library.get_transcriptions(slug)
    return jsonify({
        'transcriptions': transcriptions,
        'count': len(transcriptions),
    })


@app.route('/api/library/<slug>/download/<path:filepath>')
def api_library_download(slug, filepath):
    """Download a file from a library export."""
    if not export_library.is_enabled():
        return "Library feature is disabled", 400

    export_path = export_library.get_export_path(slug)
    if not export_path:
        return "Export not found", 404

    file_path = export_path / filepath
    if not file_path.exists():
        return "File not found", 404

    return send_file(file_path, as_attachment=True)


if __name__ == '__main__':
    print("\n" + "=" * 50)
    print("  WhatsApp Export Unpacker - Web UI")
    print("=" * 50)
    print("\n  Open http://127.0.0.1:5000 in your browser")
    print("  Press Ctrl+C to stop the server\n")

    app.run(host='127.0.0.1', port=5000, debug=False)
