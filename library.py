"""
WhatsApp Export Library Manager

Handles persistent storage and retrieval of processed WhatsApp exports.
"""

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path


class ExportLibrary:
    """Manages a library of processed WhatsApp exports."""

    def __init__(self, base_path: Path | str | None = None):
        """
        Initialize the export library.

        Args:
            base_path: Root directory for the library. If None, uses EXPORT_LIBRARY_PATH
                      from environment or defaults to ~/.whatsapp-exports
        """
        if base_path is None:
            base_path = os.getenv("EXPORT_LIBRARY_PATH", "~/.whatsapp-exports")

        self.base_path = Path(base_path).expanduser().resolve()
        self.index_path = self.base_path / "index.json"

    def is_enabled(self) -> bool:
        """Check if the library feature is enabled."""
        enabled = os.getenv("EXPORT_LIBRARY_ENABLED", "true").lower()
        return enabled in ("true", "1", "yes")

    def ensure_initialized(self) -> None:
        """Ensure the library directory and index exist."""
        self.base_path.mkdir(parents=True, exist_ok=True)
        if not self.index_path.exists():
            self._save_index([])

    def _load_index(self) -> list[dict]:
        """Load the library index."""
        if not self.index_path.exists():
            return []
        try:
            with open(self.index_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return []

    def _save_index(self, index: list[dict]) -> None:
        """Save the library index."""
        self.base_path.mkdir(parents=True, exist_ok=True)
        with open(self.index_path, "w", encoding="utf-8") as f:
            json.dump(index, f, indent=2, ensure_ascii=False)

    def generate_slug(self, chat_name: str) -> str:
        """
        Generate a unique slug for an export.

        Args:
            chat_name: The name of the chat

        Returns:
            A URL-safe slug like "family-chat-2024-01-15-abc123"
        """
        # Sanitize chat name
        safe_name = re.sub(r"[^a-zA-Z0-9\s-]", "", chat_name)
        safe_name = re.sub(r"\s+", "-", safe_name.strip()).lower()
        safe_name = safe_name[:30] if safe_name else "export"

        # Add date
        date_str = datetime.now().strftime("%Y-%m-%d")

        # Add random suffix for uniqueness
        import secrets
        suffix = secrets.token_hex(3)

        return f"{safe_name}-{date_str}-{suffix}"

    def list_exports(self) -> list[dict]:
        """
        List all exports in the library.

        Returns:
            List of export metadata dictionaries
        """
        return self._load_index()

    def get_export(self, slug: str) -> dict | None:
        """
        Get metadata for a specific export.

        Args:
            slug: The export's unique slug

        Returns:
            Export metadata dict or None if not found
        """
        index = self._load_index()
        for export in index:
            if export.get("slug") == slug:
                # Also load the full metadata from the export directory
                export_dir = self.base_path / slug
                metadata_path = export_dir / "metadata.json"
                if metadata_path.exists():
                    try:
                        with open(metadata_path, "r", encoding="utf-8") as f:
                            full_metadata = json.load(f)
                            export.update(full_metadata)
                    except (json.JSONDecodeError, IOError):
                        pass
                return export
        return None

    def save_export(
        self,
        job_id: str,
        chat_name: str,
        source_dir: Path,
        options: dict | None = None,
        stats: dict | None = None,
    ) -> str:
        """
        Save a processed export to the library.

        Args:
            job_id: The processing job ID
            chat_name: Name of the chat
            source_dir: Directory containing processed export files
            options: Processing options used
            stats: Chat statistics

        Returns:
            The generated slug for the saved export
        """
        self.ensure_initialized()

        slug = self.generate_slug(chat_name)
        export_dir = self.base_path / slug

        # Create directory structure
        (export_dir / "original").mkdir(parents=True, exist_ok=True)
        (export_dir / "extracted").mkdir(parents=True, exist_ok=True)
        (export_dir / "elements").mkdir(parents=True, exist_ok=True)
        (export_dir / "analysis").mkdir(parents=True, exist_ok=True)

        # Copy files from source
        source_path = Path(source_dir)

        # Copy elements
        elements_src = source_path / "output" / "elements"
        if elements_src.exists():
            for item in elements_src.iterdir():
                if item.is_file():
                    shutil.copy2(item, export_dir / "elements" / item.name)

        # Copy analysis
        analysis_src = source_path / "output" / "analysis"
        if analysis_src.exists():
            for item in analysis_src.iterdir():
                if item.is_file():
                    shutil.copy2(item, export_dir / "analysis" / item.name)

        # Copy extracted media
        extracted_src = source_path / "extracted"
        if extracted_src.exists():
            for item in extracted_src.iterdir():
                if item.is_file():
                    shutil.copy2(item, export_dir / "extracted" / item.name)

        # Create metadata
        metadata = {
            "slug": slug,
            "chat_name": chat_name,
            "job_id": job_id,
            "created_at": datetime.now().isoformat(),
            "options": options or {},
            "stats": stats or {},
        }

        # Save metadata
        with open(export_dir / "metadata.json", "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2, ensure_ascii=False)

        # Update index
        index = self._load_index()
        index_entry = {
            "slug": slug,
            "chat_name": chat_name,
            "created_at": metadata["created_at"],
            "message_count": stats.get("total_messages", 0) if stats else 0,
            "participant_count": stats.get("participant_count", 0) if stats else 0,
        }
        index.insert(0, index_entry)  # Add to beginning (most recent first)
        self._save_index(index)

        return slug

    def delete_export(self, slug: str) -> bool:
        """
        Delete an export from the library.

        Args:
            slug: The export's unique slug

        Returns:
            True if deleted, False if not found
        """
        # Remove from index
        index = self._load_index()
        original_len = len(index)
        index = [e for e in index if e.get("slug") != slug]

        if len(index) == original_len:
            return False

        self._save_index(index)

        # Remove directory
        export_dir = self.base_path / slug
        if export_dir.exists():
            shutil.rmtree(export_dir)

        return True

    def get_export_path(self, slug: str) -> Path | None:
        """
        Get the filesystem path for an export.

        Args:
            slug: The export's unique slug

        Returns:
            Path to the export directory or None if not found
        """
        export_dir = self.base_path / slug
        if export_dir.exists():
            return export_dir
        return None

    def get_audio_index(self, slug: str) -> list[dict]:
        """
        Get the audio index for an export.

        Args:
            slug: The export's unique slug

        Returns:
            List of audio file entries
        """
        export_dir = self.base_path / slug
        audio_index_path = export_dir / "analysis" / "audio-index.json"

        if audio_index_path.exists():
            try:
                with open(audio_index_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (json.JSONDecodeError, IOError):
                pass
        return []

    def get_transcriptions(self, slug: str) -> list[dict]:
        """
        Get all transcriptions for an export.

        Args:
            slug: The export's unique slug

        Returns:
            List of transcription entries
        """
        export_dir = self.base_path / slug
        transcriptions_path = export_dir / "analysis" / "transcriptions.json"

        if transcriptions_path.exists():
            try:
                with open(transcriptions_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (json.JSONDecodeError, IOError):
                pass
        return []

    def get_library_stats(self) -> dict:
        """
        Get overall library statistics.

        Returns:
            Dictionary with library statistics
        """
        index = self._load_index()
        return {
            "total_exports": len(index),
            "total_messages": sum(e.get("message_count", 0) for e in index),
            "library_path": str(self.base_path),
            "enabled": self.is_enabled(),
        }
