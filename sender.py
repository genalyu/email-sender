#!/usr/bin/env python3
"""
Bulk Email Sender with Multi-Account Rotation

Sends emails to a range of target addresses, automatically rotating
between multiple sender accounts when each reaches its daily limit.
"""

import csv
import json
import logging
import os
import smtplib
import sys
import time
from datetime import datetime, date
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Optional

import yaml

logger = logging.getLogger("email-sender")

# ---------------------------------------------------------------------------
# State persistence
# ---------------------------------------------------------------------------

STATE_FILE = Path(__file__).parent / "logs" / "state.json"
SENT_FILE = Path(__file__).parent / "logs" / "sent_emails.txt"


class SendState:
    """Tracks which recipient index we are on, per-sender sent counts, and sent email addresses."""

    def __init__(self, state_file: Path = STATE_FILE):
        self.state_file = state_file
        self.current_index = 0
        self.sender_counts: dict[str, int] = {}  # email -> count
        self.today = str(date.today())
        self.total_sent = 0
        self.total_failed = 0
        self.failed_emails: list[str] = []
        self.sent_emails: set[str] = set()
        self.load()

    def load(self):
        if self.state_file.exists():
            try:
                with open(self.state_file, "r") as f:
                    data = json.load(f)
                # Reset counts if it's a new day
                if data.get("date") != self.today:
                    self.sender_counts = {}
                    self.current_index = 0
                    self.total_sent = 0
                    self.total_failed = 0
                    self.failed_emails = []
                else:
                    self.current_index = data.get("current_index", 0)
                    self.sender_counts = data.get("sender_counts", {})
                    self.total_sent = data.get("total_sent", 0)
                    self.total_failed = data.get("total_failed", 0)
                    self.failed_emails = data.get("failed_emails", [])
            except (json.JSONDecodeError, KeyError):
                logger.warning("Corrupted state file, starting fresh")
        # Load sent_emails.txt (persistent across days)
        if SENT_FILE.exists():
            with open(SENT_FILE, "r", encoding="utf-8") as f:
                self.sent_emails = set(line.strip() for line in f if line.strip())
        logger.info(
            "State loaded: index=%d, sent=%d, failed=%d, date=%s, sent_emails=%d",
            self.current_index,
            self.total_sent,
            self.total_failed,
            self.today,
            len(self.sent_emails),
        )

    def save(self):
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.state_file, "w") as f:
            json.dump(
                {
                    "date": self.today,
                    "current_index": self.current_index,
                    "sender_counts": self.sender_counts,
                    "total_sent": self.total_sent,
                    "total_failed": self.total_failed,
                    "failed_emails": self.failed_emails,
                },
                f,
                indent=2,
            )

    def sent_for(self, sender_email: str) -> int:
        return self.sender_counts.get(sender_email, 0)

    def record_sent(self, sender_email: str, target_email: str):
        self.sender_counts[sender_email] = self.sender_counts.get(sender_email, 0) + 1
        self.total_sent += 1
        self.sent_emails.add(target_email)
        # Append to persistent sent file
        SENT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(SENT_FILE, "a", encoding="utf-8") as f:
            f.write(target_email + "\n")


# ---------------------------------------------------------------------------
# Target email generation (generators for memory efficiency)
# ---------------------------------------------------------------------------


def generate_range_emails(config: dict):
    """Generate emails by iterating a numeric range (lazy generator).

    Supports two config styles:
    1. Template mode: pattern: "{id}@stu.ecnu.edu.cn"  → 10000000000@stu.ecnu.edu.cn
    2. Prefix/domain mode: prefix + number @ domain

    Optional: step (iterate by N instead of 1)
    """
    range_cfg = config["target"]["range"]
    start = range_cfg["start"]
    end = range_cfg["end"]
    step = range_cfg.get("step", 1)

    pattern = range_cfg.get("pattern", "")
    if pattern:
        # Template mode: use {id} as placeholder
        for n in range(start, end + 1, step):
            yield pattern.format(id=n)
    else:
        # Prefix/domain mode (backward compatible)
        prefix = range_cfg.get("prefix", "")
        domain = range_cfg["domain"]
        for n in range(start, end + 1, step):
            yield f"{prefix}{n}@{domain}"


def count_range_emails(config: dict) -> int:
    """Count emails in range without generating them."""
    range_cfg = config["target"]["range"]
    start = range_cfg["start"]
    end = range_cfg["end"]
    step = range_cfg.get("step", 1)
    return max(0, (end - start) // step + 1)


def generate_csv_emails(csv_path: str):
    """Read emails from a CSV file (expects an 'email' column) (lazy generator)."""
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            email = row.get("email", "").strip()
            if email:
                yield email


def count_csv_emails(csv_path: str) -> int:
    """Count emails in CSV without loading them."""
    count = 0
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row.get("email", "").strip():
                count += 1
    return count


def get_target_emails(config: dict):
    """Return a generator of target emails."""
    mode = config["target"].get("mode", "range")
    if mode == "range":
        return generate_range_emails(config)
    elif mode == "csv":
        csv_file = config["target"].get("csv_file", "emails.csv")
        if not os.path.isabs(csv_file):
            csv_file = os.path.join(os.path.dirname(config["_config_path"]), csv_file)
        return generate_csv_emails(csv_file)
    else:
        raise ValueError(f"Unknown target mode: {mode}")


def count_target_emails(config: dict) -> int:
    """Count total target emails without loading them all into memory."""
    mode = config["target"].get("mode", "range")
    if mode == "range":
        return count_range_emails(config)
    elif mode == "csv":
        csv_file = config["target"].get("csv_file", "emails.csv")
        if not os.path.isabs(csv_file):
            csv_file = os.path.join(os.path.dirname(config["_config_path"]), csv_file)
        return count_csv_emails(csv_file)
    else:
        raise ValueError(f"Unknown target mode: {mode}")


# ---------------------------------------------------------------------------
# Sender pool
# ---------------------------------------------------------------------------


class Sender:
    """Wraps a single sender account configuration."""

    def __init__(self, cfg: dict):
        self.name = cfg.get("name", cfg["email"])
        self.email = cfg["email"]
        self.password = cfg["password"]
        self.smtp_host = cfg["smtp_host"]
        self.smtp_port = cfg["smtp_port"]
        self.use_tls = cfg.get("use_tls", True)
        self.display_name = cfg.get("display_name", "")
        self.daily_limit = cfg.get("daily_limit", 500)
        self._connection: Optional[smtplib.SMTP] = None

    @property
    def remaining(self) -> int:
        raise NotImplementedError

    def get_remaining(self, state: SendState) -> int:
        return max(0, self.daily_limit - state.sent_for(self.email))

    def connect(self) -> smtplib.SMTP:
        if self._connection:
            return self._connection
        if self.use_tls:
            smtp = smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=30)
            smtp.starttls()
        else:
            smtp = smtplib.SMTP_SSL(self.smtp_host, self.smtp_port, timeout=30)
        smtp.login(self.email, self.password)
        self._connection = smtp
        return smtp

    def close(self):
        if self._connection:
            try:
                self._connection.quit()
            except Exception:
                pass
            self._connection = None

    def send(self, to: str, subject: str, html_body: str, text_body: str = "", images: list[dict] | None = None) -> bool:
        smtp = self.connect()
        # Use "related" to embed inline images, with "alternative" for text/html parts
        root = MIMEMultipart("related")
        root["From"] = self.display_name + " <" + self.email + ">" if self.display_name else self.email
        root["To"] = to
        root["Subject"] = subject

        alt = MIMEMultipart("alternative")
        if text_body:
            alt.attach(MIMEText(text_body, "plain", "utf-8"))
        alt.attach(MIMEText(html_body, "html", "utf-8"))
        root.attach(alt)

        # Embed images as CID attachments
        for img in (images or []):
            cid = img["cid"]
            filepath = img["path"]
            with open(filepath, "rb") as f:
                mime_img = MIMEImage(f.read())
            mime_img.add_header("Content-ID", f"<{cid}>")
            mime_img.add_header("Content-Disposition", "inline", filename=os.path.basename(filepath))
            root.attach(mime_img)

        smtp.sendmail(self.email, [to], root.as_string())
        return True

    def __repr__(self):
        return f"Sender({self.name}, {self.email}, limit={self.daily_limit})"


class SenderPool:
    """Manages multiple sender accounts with automatic rotation."""

    def __init__(self, sender_configs: list[dict], state: SendState):
        self.senders = [Sender(cfg) for cfg in sender_configs]
        self.state = state
        self.current_index = 0
        self._find_active_sender()

    def _find_active_sender(self):
        """Find the first sender that hasn't reached its limit."""
        for i, sender in enumerate(self.senders):
            if sender.get_remaining(self.state) > 0:
                self.current_index = i
                logger.info("Active sender: %s (%d remaining)", sender.name, sender.get_remaining(self.state))
                return
        logger.warning("All sender accounts have reached their daily limits!")

    def current(self) -> Optional[Sender]:
        if 0 <= self.current_index < len(self.senders):
            return self.senders[self.current_index]
        return None

    def rotate(self):
        """Switch to the next available sender."""
        self.senders[self.current_index].close()
        for i in range(self.current_index + 1, len(self.senders)):
            sender = self.senders[i]
            if sender.get_remaining(self.state) > 0:
                self.current_index = i
                logger.info(
                    "Rotated to sender: %s (%d remaining)",
                    sender.name,
                    sender.get_remaining(self.state),
                )
                return
        logger.warning("All sender accounts exhausted")
        self.current_index = len(self.senders)  # past end

    def all_exhausted(self) -> bool:
        return all(s.get_remaining(self.state) == 0 for s in self.senders)

    def summary(self) -> str:
        lines = ["\n=== Sender Account Summary ==="]
        for s in self.senders:
            sent = self.state.sent_for(s.email)
            remaining = s.get_remaining(self.state)
            lines.append(f"  {s.name} ({s.email}): sent={sent}, remaining={remaining}/{s.daily_limit}")
        lines.append(f"  Total sent: {self.state.total_sent}")
        lines.append("================================\n")
        return "\n".join(lines)

    def close_all(self):
        for s in self.senders:
            s.close()


# ---------------------------------------------------------------------------
# Email content loading
# ---------------------------------------------------------------------------


def load_template(config: dict) -> tuple[str, str]:
    """Load HTML and text email templates."""
    base_dir = os.path.dirname(config["_config_path"])

    html_path = config["email"]["template"]
    if not os.path.isabs(html_path):
        html_path = os.path.join(base_dir, html_path)
    with open(html_path, "r", encoding="utf-8") as f:
        html_content = f.read()

    text_content = ""
    if "text_template" in config["email"]:
        text_path = config["email"]["text_template"]
        if not os.path.isabs(text_path):
            text_path = os.path.join(base_dir, text_path)
        if os.path.exists(text_path):
            with open(text_path, "r", encoding="utf-8") as f:
                text_content = f.read()

    return config["email"]["subject"], html_content, text_content


def load_images(config: dict) -> list[dict]:
    """Load inline image config: list of {cid, path} dicts."""
    base_dir = os.path.dirname(config["_config_path"])
    email_cfg = config.get("email", {})
    image_cfgs = email_cfg.get("images", [])
    images = []
    for cfg in image_cfgs:
        path = cfg["path"]
        if not os.path.isabs(path):
            path = os.path.join(base_dir, path)
        cid = cfg.get("cid", Path(path).name)
        images.append({"cid": cid, "path": path})
    return images


# ---------------------------------------------------------------------------
# Main sending loop
# ---------------------------------------------------------------------------


def run(config_path: str, dry_run: bool = False, max_emails: int = 0):
    config_path = os.path.abspath(config_path)

    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    config["_config_path"] = config_path

    # Setup logging
    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(exist_ok=True)
    log_cfg = config.get("logging", {})
    handlers: list[logging.Handler] = []
    if log_cfg.get("console", True):
        handlers.append(logging.StreamHandler(sys.stdout))
    log_file = log_cfg.get("log_file", str(log_dir / "sender.log"))
    if not os.path.isabs(log_file):
        log_file = os.path.join(os.path.dirname(config_path), log_file)
    handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=getattr(logging, log_cfg.get("log_level", "INFO").upper()),
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=handlers,
    )

    logger.info("Starting Email Sender")
    logger.info("Config: %s", config_path)

    # Load state
    resume = config.get("sending", {}).get("resume", True)
    state = SendState()

    # Load targets (generator - memory efficient for large ranges)
    total_count = count_target_emails(config)
    logger.info("Total target emails: %d", total_count)

    if not resume:
        state.current_index = 0
        logger.info("Resume disabled, starting from index 0")

    if max_emails > 0:
        total_count = min(total_count, max_emails)
        logger.info("Limited to first %d emails (max_emails flag)", max_emails)

    # Load templates
    subject, html_body, text_body = load_template(config)
    images = load_images(config)
    logger.info("Email subject: %s, inline images: %d", subject, len(images))

    # Initialize sender pool
    pool = SenderPool(config["senders"], state)
    logger.info("Sender accounts loaded: %d", len(pool.senders))

    if pool.all_exhausted():
        logger.error("All sender accounts have reached their daily limits. Exiting.")
        print(pool.summary())
        return

    sending_cfg = config.get("sending", {})
    delay = sending_cfg.get("delay_seconds", 3)
    max_retries = sending_cfg.get("max_retries", 2)
    retry_delay = sending_cfg.get("retry_delay_seconds", 10)
    batch_size = sending_cfg.get("batch_size", 50)

    if dry_run:
        logger.info("*** DRY RUN - no emails will be sent ***")
        target_gen = get_target_emails(config)
        shown = 0
        for i, email in enumerate(target_gen):
            if i >= state.current_index:
                logger.info("[DRY RUN] Would send to: %s (index %d)", email, i)
                shown += 1
                if shown >= 10:
                    logger.info("[DRY RUN] ... (showing first 10 only)")
                    break
        if shown <= 10:
            logger.info("[DRY RUN] Total would be shown: %d", shown)
        print(pool.summary())
        return

    # Send loop - iterate generator, skip to resume position
    start_time = time.time()
    idx = 0
    target_gen = get_target_emails(config)

    # Skip already-processed emails (resume)
    for _ in range(state.current_index):
        next(target_gen, None)

    idx = state.current_index

    try:
        for target_email in target_gen:
            if pool.all_exhausted():
                logger.info("All sender accounts exhausted, stopping")
                break
            if max_emails > 0 and idx >= max_emails:
                logger.info("Reached max_emails limit (%d), stopping", max_emails)
                break

            # Skip already-sent emails (persistent across days)
            if target_email in state.sent_emails:
                logger.debug("[%d] Skip already sent: %s", idx + 1, target_email)
                idx += 1
                state.current_index = idx
                continue

            sender = pool.current()
            if sender is None:
                logger.error("No available sender account")
                break

            success = False
            for attempt in range(1, max_retries + 1):
                try:
                    sender.send(target_email, subject, html_body, text_body, images)
                    success = True

                    state.record_sent(sender.email, target_email)
                    logger.info(
                        "[%d] Sent to %s via %s (attempt %d)",
                        idx + 1,
                        target_email,
                        sender.name,
                        attempt,
                    )
                    break
                except Exception as e:
                    logger.warning(
                        "[%d] Failed to send to %s via %s (attempt %d): %s",
                        idx + 1,
                        target_email,
                        sender.name,
                        attempt,
                        e,
                    )
                    if attempt < max_retries:
                        time.sleep(retry_delay)
                    else:
                        state.total_failed += 1
                        state.failed_emails.append(target_email)
                        logger.error("[%d] All retries exhausted for %s", idx + 1, target_email)

            if success:
                # Check if current sender has reached its limit
                if sender.get_remaining(state) <= 0:
                    logger.info(
                        "Sender %s reached daily limit (%d), rotating...",
                        sender.name,
                        sender.daily_limit,
                    )
                    pool.rotate()

            state.current_index = idx + 1
            idx += 1

            # Save progress periodically
            if idx % batch_size == 0:
                state.save()

            # Delay between emails
            if delay > 0:
                time.sleep(delay)

    except KeyboardInterrupt:
        logger.info("Interrupted by user")
    finally:
        state.save()
        pool.close_all()
        elapsed = time.time() - start_time
        logger.info(
            "Finished: sent=%d, failed=%d, elapsed=%.1fs",
            state.total_sent,
            state.total_failed,
            elapsed,
        )
        print(pool.summary())
        if state.failed_emails:
            logger.info("Failed emails: %s", ", ".join(state.failed_emails))


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Bulk Email Sender with Multi-Account Rotation")
    parser.add_argument(
        "config",
        nargs="?",
        default="config.yaml",
        help="Path to config file (default: config.yaml)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be sent without actually sending",
    )
    parser.add_argument(
        "--max",
        type=int,
        default=0,
        help="Max number of emails to send (0 = no limit)",
    )
    parser.add_argument(
        "--no-resume",
        action="store_true",
        help="Ignore saved state and start from the beginning",
    )
    args = parser.parse_args()

    config_file = os.path.abspath(args.config)
    if not os.path.exists(config_file):
        print(f"Error: config file not found: {config_file}")
        sys.exit(1)

    if args.no_resume:
        # Override resume in config
        with open(config_file, "r") as f:
            config = yaml.safe_load(f)
        config.setdefault("sending", {})["resume"] = False
        with open(config_file, "w") as f:
            yaml.dump(config, f, default_flow_style=False)

    run(config_file, dry_run=args.dry_run, max_emails=args.max)


if __name__ == "__main__":
    main()
