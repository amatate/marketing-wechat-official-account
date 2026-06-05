from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = ROOT / "state"
OUTPUT_DIR = ROOT / "output"
CONFIG_DIR = ROOT / "config"

SESSION_FILE = STATE_DIR / "session.json"
ARTICLES_FILE = STATE_DIR / "articles.json"
DRAFT_PENDING_FILE = STATE_DIR / "draft_pending.json"
PUBLISH_RESULT_FILE = STATE_DIR / "publish_result.json"
ACCOUNTS_FILE = CONFIG_DIR / "accounts.yaml"
DIGEST_HTML = OUTPUT_DIR / "digest.html"

DRAFT_CONFIG_FILE = Path.home() / ".wechat_draft_config.json"
