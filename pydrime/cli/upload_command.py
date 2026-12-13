"""Upload command for pydrime CLI."""

from pathlib import Path
from typing import Any, Callable, Optional

import click
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    TimeElapsedColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)

from ..api import DrimeClient
from ..auth import require_api_key
from ..config import config
from ..duplicate_handler import DuplicateHandler
from ..exceptions import DrimeAPIError, PostUploadVerificationError
from ..integrity import IntegrityStatus
from ..output import OutputFormatter
from ..policy import get_root_folder_id
from ..upload_preview import display_upload_preview
from ..utils import (
    DEFAULT_CHUNK_SIZE_MIB,
    DEFAULT_MULTIPART_THRESHOLD_MIB,
    MEBIBYTE,
    _validate_multipart_options,
)
from ..validation import validate_cloud_files, validate_single_file
from ..verified_upload import VerifiedUploadService
from ..workspace_utils import format_workspace_display, get_folder_display_name
from .adapters import _DrimeClientAdapter, create_entries_manager_factory
from .api_command_helpers import resolve_workspace_id
from .helpers import scan_directory


@click.command()
@click.argument("path", type=click.Path(exists=True))
@click.option("--remote-path", "-r", help="Remote destination path")
@click.option(
    "--workspace",
    "-w",
    type=int,
    default=None,
    help="Workspace ID (uses default workspace if not specified)",
)
@click.option(
    "--dry-run", is_flag=True, help="Show what would be uploaded without uploading"
)
@click.option(
    "--on-duplicate",
    type=click.Choice(["ask", "replace", "rename", "skip"]),
    default="ask",
    help="What to do when duplicate files are detected (default: ask)",
)
@click.option(
    "--workers",
    "-j",
    type=int,
    default=1,
    help="Number of parallel workers (default: 1, use 4-8 for parallel uploads)",
)
@click.option(
    "--no-progress",
    is_flag=True,
    help="Disable progress bars",
)
@click.option(
    "--simple-progress",
    is_flag=True,
    help=(
        "Use simple text progress "
        "(no spinners/animations, suitable for CI/CD or piped output)"
    ),
)
@click.option(
    "--chunk-size",
    "-c",
    type=int,
    default=DEFAULT_CHUNK_SIZE_MIB,
    help=f"Multipart chunk size in MB (default: {DEFAULT_CHUNK_SIZE_MIB}MB)",
)
@click.option(
    "--multipart-threshold",
    "-m",
    type=int,
    default=DEFAULT_MULTIPART_THRESHOLD_MIB,
    help=f"Multipart threshold in MB (default: {DEFAULT_MULTIPART_THRESHOLD_MIB}MB)",
)
@click.option(
    "--start-delay",
    type=float,
    default=0.0,
    help="Delay in seconds between starting each parallel upload (default: 0.0)",
)
@click.option(
    "--validate",
    is_flag=True,
    help="Validate cloud files after upload (check file size and users field)",
)
@click.option(
    "--sha256",
    "calculate_sha256",
    is_flag=True,
    help="Declare a local SHA-256 as upload metadata (not verified)",
)
@click.option(
    "--verify-integrity",
    is_flag=True,
    help="Verify the exact uploaded Drime entry against its local SHA-256 digest",
)
@click.pass_context
def upload(
    ctx: Any,
    path: str,
    remote_path: Optional[str],
    workspace: Optional[int],
    dry_run: bool,
    on_duplicate: str,
    workers: int,
    no_progress: bool,
    simple_progress: bool,
    chunk_size: int,
    multipart_threshold: int,
    start_delay: float,
    validate: bool,
    calculate_sha256: bool,
    verify_integrity: bool,
) -> None:
    """Upload a file or directory to Drime Cloud.

    PATH: Local file or directory to upload

    Ignore Files (.pydrignore):
      When uploading a directory, you can place a .pydrignore file in any
      directory to exclude files from upload. Uses gitignore-style patterns.

      Example .pydrignore:
        # Ignore all log files
        *.log
        # Ignore temp directories
        temp/
        # But include important.log
        !important.log

    Examples:
        pydrime upload ./data                  # Upload directory
        pydrime upload ./data --validate       # Upload and validate
    """
    from syncengine import SyncEngine  # type: ignore[import-not-found]
    from syncengine.modes import SyncMode  # type: ignore[import-not-found]
    from syncengine.pair import SyncPair  # type: ignore[import-not-found]

    out: OutputFormatter = ctx.obj["out"]
    source_path = Path(path)

    if calculate_sha256 and verify_integrity:
        out.error("--sha256 and --verify-integrity cannot be used together")
        ctx.exit(1)
    if verify_integrity and not source_path.is_file():
        out.error("--verify-integrity currently requires a single file")
        ctx.exit(1)

    # Validate and convert MB to bytes
    try:
        _validate_multipart_options(chunk_size, multipart_threshold)
    except ValueError as error:
        out.error(str(error))
        ctx.exit(1)

    chunk_size_bytes = chunk_size * MEBIBYTE
    multipart_threshold_bytes = multipart_threshold * MEBIBYTE

    # Use auth helper
    api_key = require_api_key(ctx, out)

    # Use default workspace if none specified
    if workspace is None:
        workspace = config.get_default_workspace() or 0
    else:
        try:
            workspace = resolve_workspace_id(workspace)
        except DrimeAPIError as exc:
            out.error(str(exc))
            ctx.exit(1)
    out.set_context(workspace_id=workspace)

    # Initialize client early to check parent folder context
    client = DrimeClient(api_key=api_key)

    # Get current folder context for display
    current_folder_id = config.get_current_folder() or get_root_folder_id(
        config.execution_policy
    )
    out.set_context(
        workspace_id=workspace,
        root_folder_id=get_root_folder_id(config.execution_policy),
    )
    current_folder_name = None

    if not out.quiet:
        # Show workspace information
        workspace_display, _ = format_workspace_display(client, workspace)
        out.info(f"Workspace: {workspace_display}")

        # Show parent folder information
        folder_display, current_folder_name = get_folder_display_name(
            client, current_folder_id, workspace
        )
        out.info(f"Parent folder: {folder_display}")

        if remote_path:
            out.info(f"Remote path structure: {remote_path}")

        # Show parallel upload settings
        if workers > 1:
            out.info(f"Parallel workers: {workers}")
            if start_delay > 0:
                out.info(f"Start delay between uploads: {start_delay}s")

        out.info("")  # Empty line for readability

    # Handle single file upload separately (not using sync engine)
    if source_path.is_file():
        _upload_single_file(
            ctx=ctx,
            client=client,
            source_path=source_path,
            remote_path=remote_path,
            workspace=workspace,
            current_folder_id=current_folder_id,
            current_folder_name=current_folder_name,
            dry_run=dry_run,
            on_duplicate=on_duplicate,
            no_progress=no_progress,
            chunk_size_bytes=chunk_size_bytes,
            multipart_threshold_bytes=multipart_threshold_bytes,
            out=out,
            validate=validate,
            calculate_sha256=calculate_sha256,
            verify_integrity=verify_integrity,
        )
        return

    # Directory upload - collect files for preview and duplicate handling
    out.info(f"Scanning directory: {source_path}")
    # Always use parent as base_path so the folder name is included in
    # relative paths
    base_path = source_path.parent
    files_to_upload = scan_directory(source_path, base_path, out)

    # If remote_path is specified, prepend it to all relative paths
    if remote_path:
        files_to_upload = [
            (file_path, f"{remote_path}/{rel_path}")
            for file_path, rel_path in files_to_upload
        ]

    if not files_to_upload:
        out.warning("No files found to upload.")
        if out.json_output:
            out.output_json({"success": 0, "failed": 0, "skipped": 0})
        return

    if dry_run:
        preview = display_upload_preview(
            out,
            client,
            files_to_upload,
            workspace,
            current_folder_id,
            current_folder_name,
            is_dry_run=True,
        )
        if out.json_output:
            out.output_json({"dry_run": True, "preview": preview})
        else:
            out.warning("Dry run mode - no files were uploaded.")
        return

    # Display summary for actual upload (using same preview function)
    display_upload_preview(
        out,
        client,
        files_to_upload,
        workspace,
        current_folder_id,
        current_folder_name,
        is_dry_run=False,
    )

    # Validate uploads and handle duplicates
    try:
        # Use DuplicateHandler class
        dup_handler = DuplicateHandler(
            client, out, workspace, on_duplicate, current_folder_id
        )
        dup_handler.validate_and_handle_duplicates(files_to_upload)

        # Build skip set and rename map for sync engine
        # DuplicateHandler sees the source folder and optional remote path prefix.
        # Convert its paths to SyncEngine's source-relative paths.
        folder_prefix = (
            f"{remote_path}/{source_path.name}/"
            if remote_path
            else f"{source_path.name}/"
        )
        files_to_skip = {
            p.removeprefix(folder_prefix) for p in dup_handler.files_to_skip
        }
        file_renames = {
            source.removeprefix(folder_prefix): target.removeprefix(folder_prefix)
            for source, target in dup_handler.rename_map.items()
        }
        force_upload_paths = {
            path.removeprefix(folder_prefix) for path in dup_handler.force_upload_paths
        }

        # Determine the remote path for the sync engine
        # When remote_path is specified, include the local folder name
        # e.g., uploading "test/" with remote_path="dest" -> "dest/test/..."
        if remote_path:
            effective_remote_path = f"{remote_path}/{source_path.name}"
        else:
            effective_remote_path = source_path.name

        # Wrap client in adapter for syncengine compatibility
        adapted_client = _DrimeClientAdapter(
            client,
            workspace_id=workspace,
            calculate_sha256=calculate_sha256,
        )

        # Create sync pair for upload
        # Try with parent_id first (syncengine >= 0.2.2)
        try:
            pair = SyncPair(
                source=source_path,
                destination=effective_remote_path,
                sync_mode=SyncMode.SOURCE_TO_DESTINATION,
                storage_id=workspace,
                parent_id=current_folder_id,
            )
        except TypeError:
            # Fallback for older syncengine versions without parent_id support
            pair = SyncPair(
                source=source_path,
                destination=effective_remote_path,
                sync_mode=SyncMode.SOURCE_TO_DESTINATION,
                storage_id=workspace,
            )
            if current_folder_id:
                out.warning(
                    "Your syncengine version doesn't support parent_id. "
                    "Please upgrade: pip install -U syncengine>=0.2.2"
                )

        # Create progress tracker if progress display is enabled
        progress_display: Any = None
        if no_progress or out.quiet or out.json_output:
            tracker = None
            engine_out = OutputFormatter(json_output=out.json_output, quiet=True)
        elif simple_progress:
            from ..cli_progress import SimpleTextProgressDisplay

            progress_display = SimpleTextProgressDisplay()
            tracker = progress_display.create_tracker()
            # Silence engine output when progress display is active
            engine_out = OutputFormatter(json_output=out.json_output, quiet=True)
        else:
            from ..cli_progress import SyncProgressDisplay

            progress_display = SyncProgressDisplay()
            tracker = progress_display.create_tracker()
            # Silence engine output when progress display is active
            engine_out = OutputFormatter(json_output=out.json_output, quiet=True)

        # Create sync engine
        engine = SyncEngine(
            adapted_client, create_entries_manager_factory(), output=engine_out
        )

        # Perform upload using sync_pair with progress tracking
        try:
            if tracker and not (no_progress or out.quiet):
                # Use progress display for interactive uploads
                with progress_display:
                    stats = engine.sync_pair(
                        pair,
                        dry_run=False,
                        chunk_size=chunk_size_bytes,
                        multipart_threshold=multipart_threshold_bytes,
                        batch_size=50,  # Process 50 files per batch
                        use_streaming=True,  # Enable streaming mode
                        max_workers=workers,
                        start_delay=start_delay,
                        sync_progress_tracker=tracker,
                        files_to_skip=files_to_skip,
                        file_renames=file_renames,
                        # Force upload only selected replacement paths.
                        force_upload_paths=force_upload_paths,
                    )
            else:
                # No progress display
                stats = engine.sync_pair(
                    pair,
                    dry_run=False,
                    chunk_size=chunk_size_bytes,
                    multipart_threshold=multipart_threshold_bytes,
                    batch_size=50,  # Process 50 files per batch
                    use_streaming=True,  # Enable streaming mode
                    max_workers=workers,
                    start_delay=start_delay,
                    files_to_skip=files_to_skip,
                    file_renames=file_renames,
                    # Force upload only selected replacement paths.
                    force_upload_paths=force_upload_paths,
                )
        except KeyboardInterrupt:
            out.warning("\nUpload cancelled by user")
            raise

        # Note: When using replace mode, files are automatically overwritten
        # by the cloud service during upload. No need to delete old entries.

        # Show summary
        validation_result = None
        if validate:
            validation_result = validate_cloud_files(
                client=client,
                out=out,
                local_path=source_path,
                remote_path=effective_remote_path,
                workspace_id=workspace,
            )

        upload_failed = stats["errors"] > 0
        validation_failed = bool(
            validation_result and validation_result.get("has_issues", False)
        )
        if out.json_output:
            result = {
                "success": stats["uploads"],
                "failed": stats["errors"],
                "skipped": stats["skips"],
            }
            error = None
            if validation_result is not None:
                result["validation"] = validation_result
            if upload_failed:
                error = {
                    "code": "upload_failed",
                    "message": f"{stats['errors']} file(s) failed to upload.",
                    "details": {"failed": stats["errors"]},
                }
            elif validation_failed:
                error = {
                    "code": "validation_failed",
                    "message": "Uploaded files did not pass validation.",
                    "details": validation_result,
                }
            out.output_json(
                result,
                ok=not (upload_failed or validation_failed),
                error=error,
            )
        elif engine_out.quiet:
            summary_items = [("Successfully uploaded", f"{stats['uploads']} files")]
            if stats["skips"] > 0:
                summary_items.append(("Skipped", f"{stats['skips']} files"))
            if stats["errors"] > 0:
                summary_items.append(("Failed", f"{stats['errors']} files"))
            out.print_summary("Upload Complete", summary_items)

        if upload_failed or validation_failed:
            ctx.exit(1)
    except KeyboardInterrupt:
        if out.json_output:
            out.error("Upload cancelled by user")
        else:
            out.warning("\nUpload cancelled by user")
        ctx.exit(130)
    except DrimeAPIError as exc:
        out.error(exc)
        ctx.exit(1)


def _upload_single_file(
    ctx: Any,
    client: DrimeClient,
    source_path: Path,
    remote_path: Optional[str],
    workspace: int,
    current_folder_id: Optional[int],
    current_folder_name: Optional[str],
    dry_run: bool,
    on_duplicate: str,
    no_progress: bool,
    chunk_size_bytes: int,
    multipart_threshold_bytes: int,
    out: OutputFormatter,
    validate: bool = False,
    calculate_sha256: bool = False,
    verify_integrity: bool = False,
) -> None:
    """Handle single file upload (not using sync engine).

    This function handles the upload of a single file, including
    dry-run preview, duplicate handling, and progress display.
    """

    files_to_upload = [(source_path, remote_path or source_path.name)]

    if dry_run:
        preview = display_upload_preview(
            out,
            client,
            files_to_upload,
            workspace,
            current_folder_id,
            current_folder_name,
            is_dry_run=True,
        )
        if out.json_output:
            out.output_json({"dry_run": True, "preview": preview})
        else:
            out.warning("Dry run mode - no files were uploaded.")
        return

    # Display summary for actual upload
    display_upload_preview(
        out,
        client,
        files_to_upload,
        workspace,
        current_folder_id,
        current_folder_name,
        is_dry_run=False,
    )

    try:
        # Handle duplicates for single file
        dup_handler = DuplicateHandler(
            client, out, workspace, on_duplicate, current_folder_id
        )
        dup_handler.validate_and_handle_duplicates(files_to_upload)

        file_path, rel_path = files_to_upload[0]

        # Check if file should be skipped
        if rel_path in dup_handler.files_to_skip:
            if not out.quiet:
                out.info(f"Skipping: {rel_path}")
            if out.json_output:
                out.output_json({"success": 0, "failed": 0, "skipped": 1})
            else:
                out.print_summary("Upload Complete", [("Skipped", "1 file")])
            return

        # Apply rename if needed
        upload_path = dup_handler.apply_renames(rel_path)

        # Create progress display for single file
        if not no_progress and not out.quiet and not out.json_output:
            progress_display = Progress(
                "[progress.description]{task.description}",
                BarColumn(),
                "[progress.percentage]{task.percentage:>3.0f}%",
                DownloadColumn(),
                TransferSpeedColumn(),
                TimeElapsedColumn(),
                TimeRemainingColumn(),
                refresh_per_second=10,
            )
        else:
            progress_display = None

        try:
            progress_callback_fn: Optional[Callable[[int, int], None]] = None
            if progress_display:
                progress_display.start()
                file_size = file_path.stat().st_size
                task_id = progress_display.add_task(
                    f"[cyan]{file_path.name}",
                    total=file_size,
                )

                def _progress_callback(bytes_uploaded: int, total_bytes: int) -> None:
                    if progress_display:
                        progress_display.update(
                            task_id, completed=bytes_uploaded, total=total_bytes
                        )

                progress_callback_fn = _progress_callback
            elif not out.quiet:
                # Show a simple message when progress bar is disabled
                file_size = file_path.stat().st_size
                size_str = out.format_size(file_size)
                out.progress_message(f"Uploading {upload_path} ({size_str})...")
            else:
                task_id = None
                file_size = file_path.stat().st_size
                size_str = out.format_size(file_size)
                out.progress_message(f"Uploading {upload_path} ({size_str})")

            if verify_integrity:
                try:
                    verified_upload = VerifiedUploadService(client).upload_file(
                        file_path,
                        parent_id=current_folder_id,
                        relative_path=upload_path,
                        workspace_id=workspace,
                        progress_callback=progress_callback_fn,
                        chunk_size=chunk_size_bytes,
                        use_multipart_threshold=multipart_threshold_bytes,
                    )
                except PostUploadVerificationError as error:
                    if progress_display:
                        progress_display.stop()
                        progress_display = None
                    error_data = {
                        "entry_id": error.entry_id,
                        "local_sha256": error.local_sha256,
                        "verification_status": "error",
                        "server_sha256": None,
                        "reason": str(error.cause),
                        "upload_succeeded": True,
                    }
                    if out.json_output:
                        out.output_json(
                            error_data,
                            ok=False,
                            error={
                                "code": "integrity_verification_error",
                                "message": "Upload succeeded, but integrity "
                                "verification failed.",
                                "details": {
                                    "entry_id": error.entry_id,
                                    "local_sha256": error.local_sha256,
                                },
                            },
                        )
                    else:
                        out.error(
                            "Upload succeeded, but integrity verification failed."
                        )
                        out.info(f"Entry ID: {error.entry_id}")
                        out.info(f"Local SHA-256: {error.local_sha256}")
                        out.info(f"Reason: {error.cause}")
                    ctx.exit(1)

                verification = verified_upload.verification
                if progress_display:
                    progress_display.stop()
                    progress_display = None
                validation_result = (
                    validate_single_file(
                        client=client,
                        out=out,
                        local_path=file_path,
                        remote_path=upload_path,
                        workspace_id=workspace,
                    )
                    if validate
                    else None
                )
                validation_failed = bool(
                    validation_result and validation_result.get("has_issues", False)
                )
                verified = verification.status is IntegrityStatus.VERIFIED
                result_data: dict[str, Any] = {
                    "entry_id": verified_upload.entry_id,
                    "local_sha256": verified_upload.local_sha256,
                    "verification_status": verification.status.value,
                    "server_sha256": verification.server_sha256,
                    "reason": verification.reason,
                    "upload_succeeded": True,
                }
                if validation_result is not None:
                    result_data["validation"] = validation_result

                error = None
                if not verified:
                    message = (
                        "Integrity mismatch"
                        if verification.status is IntegrityStatus.MISMATCH
                        else "Integrity could not be verified"
                    )
                    error = {
                        "code": f"integrity_{verification.status.value}",
                        "message": message,
                        "details": {
                            "entry_id": verified_upload.entry_id,
                            "local_sha256": verified_upload.local_sha256,
                        },
                    }
                elif validation_failed:
                    error = {
                        "code": "validation_failed",
                        "message": "Uploaded file did not pass validation.",
                        "details": validation_result,
                    }

                ok = verified and not validation_failed
                if out.json_output:
                    out.output_json(result_data, ok=ok, error=error)
                elif not verified:
                    out.error(f"Upload succeeded, but {message.lower()}.")
                    out.info(f"Entry ID: {verified_upload.entry_id}")
                    out.info(f"Local SHA-256: {verified_upload.local_sha256}")
                    out.info(
                        "Server SHA-256: "
                        f"{verification.server_sha256 or 'unavailable'}"
                    )
                    out.info(f"Reason: {verification.reason or 'unavailable'}")
                elif validation_failed:
                    out.error(
                        "Upload integrity was verified, but upload validation failed. "
                        f"Entry ID: {verified_upload.entry_id}"
                    )
                else:
                    out.success("Upload integrity verified")
                    out.info(f"Entry ID: {verified_upload.entry_id}")
                    out.info(f"Local SHA-256: {verified_upload.local_sha256}")
                    out.info(f"Server SHA-256: {verification.server_sha256}")

                if not ok:
                    ctx.exit(1)
                return

            result = client.upload_file(
                file_path,
                parent_id=current_folder_id,
                relative_path=upload_path,  # Use full path including filename
                workspace_id=workspace,
                progress_callback=progress_callback_fn,
                chunk_size=chunk_size_bytes,
                use_multipart_threshold=multipart_threshold_bytes,
                calculate_sha256=calculate_sha256,
            )

            # Show summary
            if out.json_output:
                uploaded_files = []
                if isinstance(result, dict) and "fileEntry" in result:
                    entry = result["fileEntry"]
                    uploaded_files.append(
                        {
                            "path": upload_path,
                            "id": entry.get("id"),
                            "hash": entry.get("hash"),
                        }
                    )
                json_result: dict[str, Any] = {
                    "success": 1,
                    "failed": 0,
                    "skipped": 0,
                    "files": uploaded_files,
                }
                validation_result = None
                if validate:
                    validation_result = validate_single_file(
                        client=client,
                        out=out,
                        local_path=file_path,
                        remote_path=upload_path,
                        workspace_id=workspace,
                    )
                    json_result["validation"] = validation_result
                validation_failed = bool(
                    validation_result and validation_result.get("has_issues", False)
                )
                error = None
                if validation_failed:
                    error = {
                        "code": "validation_failed",
                        "message": "Uploaded file did not pass validation.",
                        "details": validation_result,
                    }
                out.output_json(json_result, ok=not validation_failed, error=error)
                if validation_failed:
                    ctx.exit(1)
            else:
                out.print_summary(
                    "Upload Complete", [("Successfully uploaded", "1 file")]
                )
                if validate:
                    validation_result = validate_single_file(
                        client=client,
                        out=out,
                        local_path=file_path,
                        remote_path=upload_path,
                        workspace_id=workspace,
                    )
                    if validation_result.get("has_issues", False):
                        ctx.exit(1)

        finally:
            if progress_display:
                progress_display.stop()

    except KeyboardInterrupt:
        if out.json_output:
            out.error("Upload cancelled by user")
        else:
            out.warning("\nUpload cancelled by user")
        ctx.exit(130)
    except DrimeAPIError as exc:
        out.error(exc)
        ctx.exit(1)
