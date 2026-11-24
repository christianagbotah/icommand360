"""ClamAV INSTREAM adapter. Absence of a verified scanner always means quarantine.

Uses only a configured, local Unix socket; no external uploads, shell
processes, network calls, or user supplied scanner destinations.
"""
import logging
import socket
import struct

from django.conf import settings

from .models import IncidentEvidence

log = logging.getLogger(__name__)

ENGINE = "ClamAV INSTREAM"
MAX_REPLY_BYTES = 1024


def scan_stream(source):
    """Return (scan_status, engine) without ever treating transport errors as clean."""
    path = getattr(settings, "IC_EVIDENCE_CLAMD_SOCKET", "")
    if not path:
        return IncidentEvidence.ScanStatus.UNSCANNED, ""
    if not path.startswith("/") or "\x00" in path:
        log.error("Invalid local malware scanner socket configuration.")
        return IncidentEvidence.ScanStatus.ERROR, ENGINE

    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(settings.IC_EVIDENCE_SCAN_TIMEOUT_SECONDS)
        sock.connect(path)
        sock.sendall(b"zINSTREAM\x00")
        source.seek(0)
        while data := source.read(64 * 1024):
            if not isinstance(data, bytes):
                return IncidentEvidence.ScanStatus.ERROR, ENGINE
            sock.sendall(struct.pack("!I", len(data)))
            sock.sendall(data)
        sock.sendall(struct.pack("!I", 0))
        chunks = bytearray()
        while len(chunks) <= MAX_REPLY_BYTES:
            part = sock.recv(256)
            if not part:
                break
            chunks.extend(part)
            if b"\x00" in part or b"\n" in part:
                break
        else:
            log.error("Malware scanner returned an overlarge response.")
            return IncidentEvidence.ScanStatus.ERROR, ENGINE

        response = bytes(chunks).strip(b"\x00\r\n ")
        if response.startswith(b"stream: ") and response.endswith(b" OK"):
            return IncidentEvidence.ScanStatus.CLEAN, ENGINE
        if response.startswith(b"stream: ") and response.endswith(b" FOUND"):
            return IncidentEvidence.ScanStatus.INFECTED, ENGINE
        log.warning("Malware scanner did not return a recognized clean/infected verdict.")
        return IncidentEvidence.ScanStatus.ERROR, ENGINE
    except (OSError, TimeoutError, ValueError) as exc:
        # Avoid logging potentially sensitive contents or the full server socket path.
        log.warning("Evidence scan unavailable (%s). Attachment remains quarantined.", type(exc).__name__)
        return IncidentEvidence.ScanStatus.ERROR, ENGINE
    finally:
        sock.close()
        try:
            source.seek(0)
        except (OSError, ValueError):
            pass
