# Bulk Email Sender

Multi-account bulk email sender with automatic rotation, inline image embedding, and persistent deduplication.

## Features

- **Pattern-based targeting**: Use `{id}` template to generate any email format by iterating numbers
- **CSV import**: Load target emails from a CSV file (with automatic deduplication)
- **Multi-account rotation**: Configure multiple sender accounts; automatically switch when one reaches its daily limit
- **Inline image embedding (CID)**: Embed images directly into the email body — works offline for recipients
- **Persistent deduplication**: `logs/sent_emails.txt` ensures an email is never sent twice, even across days or restarts
- **Resume support**: Progress saved periodically — interrupt and resume later
- **Dry run**: Preview before actually sending
- **Memory efficient**: Generator-based, handles billions of targets without loading into memory
- **Retry on failure**: Automatic retry with configurable attempts
- **163 email support**: Built-in config for 163.com SMTP (port 465, SSL)

## Quick Start

```bash
pip install -r requirements.txt

# Dry run (no emails sent)
python sender.py config.yaml --dry-run --max 10

# Send (limited to 10 for testing)
python sender.py config.yaml --max 10

# Full send
python sender.py config.yaml
```

## Generate Email List from Seed IDs

If you have a list of seed student IDs (from `get_email.py` scans or other sources), expand them into a full email list with automatic range merging and deduplication:

```bash
# Generate emails from seeds, expanding ±50 from each seed
python generate_emails.py --seeds seeds.csv --expand 50 --domain stu.ecnu.edu.cn

# Preview without generating file
python generate_emails.py --seeds seeds.csv --expand 50 --domain stu.ecnu.edu.cn --dry-run

# View how many emails have been sent so far
python generate_emails.py --list-sent

# Reset sent history (start fresh)
python generate_emails.py --reset-sent
```

Seed CSV format:
```csv
id
10245102432
10245102500
```

Then set in `config.yaml`:
```yaml
target:
  mode: csv
  csv_file: "emails_generated.csv"
```

## Target Email Configuration

### Pattern Mode

Use `{id}` as a placeholder — it gets replaced by each number in the range:

```yaml
target:
  mode: range
  range:
    pattern: "{id}@stu.ecnu.edu.cn"
    start: 10000000000
    end: 10999999999
    step: 1
```

### CSV Mode

```yaml
target:
  mode: csv
  csv_file: "emails.csv"
```

CSV file format:
```csv
email
alice@example.com
bob@example.com
```

## Sender Accounts

Each sender needs SMTP credentials and a daily limit:

```yaml
senders:
  - name: "Account 1"
    smtp_host: "smtp.example.com"
    smtp_port: 587
    use_tls: true
    email: "sender1@example.com"
    password: "your_password"
    display_name: "Marketing Team"
    daily_limit: 500
```

### 163 Email Example

```yaml
senders:
  - name: "163 Sender"
    smtp_host: "smtp.163.com"
    smtp_port: 465
    use_tls: false          # 465 uses SSL, no starttls
    email: "13626375818@163.com"
    password: "your_auth_code"   # Use authorization code, not login password
    display_name: "平台推荐"
    daily_limit: 50
```

When one account reaches its `daily_limit`, the system automatically rotates to the next available account.

## Inline Images (CID Mode)

Embed images directly into the email body. Images are attached as CID parts and referenced in HTML — no external URL needed:

```yaml
email:
  subject: "Two Platform Recommendations"
  template: "templates/email.html"
  text_template: "templates/email.txt"
  images:
    - path: "templates/logo.png"
      cid: "logo"           # referenced as src="cid:logo" in HTML
    - path: "templates/banner.jpg"
      cid: "banner"         # referenced as src="cid:banner" in HTML
```

In `templates/email.html`:
```html
<img src="cid:logo" alt="Logo" style="max-width: 100%;">
```

## Sending Behavior

```yaml
sending:
  delay_seconds: 3          # Pause between each email (avoid spam detection)
  max_retries: 2            # Retry attempts on failure
  retry_delay_seconds: 10   # Wait between retries
  resume: true              # Resume from last saved position
  batch_size: 50            # Save progress every N emails
```

## CLI Usage

```
python sender.py [config] [options]

Options:
  --dry-run          Show what would be sent without sending
  --max N            Send at most N emails (for testing)
  --no-resume        Ignore saved state, start from beginning
```

## Email Collection (get_email.py)

Scan university websites for publicly posted documents (PDF/XLSX/HTML) containing student IDs, phone numbers, and email addresses:

```bash
pip install httpx pandas pdfplumber playwright lxml ttkbootstrap beautifulsoup4 html5lib
python -m playwright install chromium
python get_email.py
```

The GUI will open. Enter a target domain (e.g., `ecnu.edu.cn`), check "收集联系方式", and click "开始扫描". Results are saved to `~/Desktop/sfz_scan/sensitive_files/`.

On macOS, the script automatically falls back to Playwright's built-in Chromium if Edge is not available.

## Deduplication & Resume

- **`logs/state.json`**: Tracks current CSV index and per-sender daily counts. Resets sender counts on a new day, preserves index.
- **`logs/sent_emails.txt`**: Persistent list of every email ever sent. `sender.py` skips any email in this file on every run — guarantees zero duplicates across sessions, days, or restarts.
- **`generate_emails.py`**: Merges overlapping seed ID ranges and deduplicates before generating the final email list.

## Project Structure

```
email-sender/
├── config.yaml              # Main configuration
├── sender.py                # Main sending script
├── generate_emails.py       # Expand seed IDs → email list with dedup
├── get_email.py             # Scan websites for emails/student IDs (GUI)
── collect_emails.py        # Clipboard-based email collector
├── export_wecom_emails.js   # Browser console script for WeCom export
── requirements.txt         # Python dependencies
├── templates/
│   ├── email.html           # HTML email template
│   └── email.txt            # Plain text fallback
└── logs/
    ├── sender.log           # Send logs
    ├── state.json           # Daily progress state (auto-generated)
    └── sent_emails.txt      # Persistent sent email log (never re-send)
```
