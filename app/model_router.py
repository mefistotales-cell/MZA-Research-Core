"""Model yönlendirici (LiteLLM benzeri, bağımlılıksız): sağlayıcı sırası, otomatik geçiş, günlük kota.

- Sıra: MODEL_ORDER (virgüllü) ya da varsayılan groq, gemini, openrouter, sambanova, claude.
  Ollama varsayılan sırada değildir (bulut kredisi gerekir, 4 GB sunucuda yerel model çalışmaz);
  MODEL_ORDER ya da MODEL_PROVIDER ile açıkça seçilebilir.
  MODEL_PROVIDER verilirse o sağlayıcı başa alınır; diğerleri yedek kalır.
- Yalnızca anahtarı tanımlı sağlayıcılar denenir.
- Bir sağlayıcı hata, zaman aşımı, kota (HTTP 429) ya da geçersiz JSON döndürürse sıradakine geçilir.
- Günlük kota: MODEL_DAILY_LIMITS="gemini=40,groq=200". Kullanım MODEL_USAGE_DB (DuckDB) içinde
  model_usage tablosunda tutulur ve data dalında kalıcıdır.
Anahtarlar kayda yazılmaz.
"""
import json
import os
from contextlib import closing
import time
from datetime import datetime, timezone

from app import model_draft as md

# Ücretsiz modeller önce; Claude (ücretli) yalnızca ücretsizler başarısız olunca ve günlük bütçe içinde.
# SambaNova artık ödeme yöntemi istiyor (HTTP 402, 7 Aralık 2026): ücretlendirilebilir sayılır, varsayılan sırada değil.
# Editör kararı (7 Aralık 2026): Groq ana ücretsiz motor, OpenRouter model bazında yedek. Gemini (kota) geçici
# olarak devre dışı; MODEL_ORDER ile yeniden eklenebilir. Ollama sunucu kapasitesi ve erişim doğrulanana kadar kapalı.
# Mistral (ücretsiz Experiment planı) Groq'tan sonra; anahtar yoksa atlanır.
DEFAULT_ORDER = ("groq", "mistral", "openrouter", "claude")
PAID = {"claude"}
# Kredi ya da kartla ücretlendirilebilen sağlayıcılar: sıfır harcama kipinde hiç çağrılmaz.
BILLABLE = PAID | {"ollama", "sambanova"}
DEFAULT_PAID_DAILY_LIMIT = 10


# Claude "yönetici" rolündedir: yazma ve sınıflandırma yapmaz, yalnızca son bağımsız denetimi yapar (günlük bütçeyle).
REVIEWER = "claude"


def review_order(env=None):
    """Son denetim sırası: Claude (anahtar varsa ve CLAUDE_REVIEW=1 ile maliyet izni verildiyse) önce, sonra ücretsizler.
    Sıfır harcama kipinde bile Claude'a yalnızca bu rolde ve günlük bütçe içinde izin verilir."""
    env = os.environ if env is None else env
    free = order(env)
    # Maliyet izni şartı: Claude denetimi yalnızca CLAUDE_REVIEW=1 (açık izin) girildiyse çalışır.
    allowed = (env.get("CLAUDE_REVIEW") or "").strip().lower() in ("1", "true", "evet", "yes", "on")
    if not allowed or not env.get(KEYS[REVIEWER][0]):
        return free
    return [REVIEWER] + [n for n in free if n != REVIEWER]


def zero_spend(env=None):
    """Kesin sıfır API harcaması: varsayılan AÇIK. Yalnızca ZERO_SPEND=0 ile kapatılır (bütçeli Claude yedeği)."""
    env = os.environ if env is None else env
    return (env.get("ZERO_SPEND") or "1").strip().lower() not in ("0", "false", "hayır", "no", "off")
KEYS = {"claude": ("ANTHROPIC_API_KEY",), "gemini": ("GEMINI_API_KEY",), "groq": ("GROQ_API_KEY",), "sambanova": ("SAMBANOVA_API_KEY",),
        "openrouter": ("OPENROUTER_API_KEY",), "ollama": ("OLLAMA_API_KEY", "OLLAMA_HOST"), "mistral": ("MISTRAL_API_KEY",)}
DDL = ("CREATE TABLE IF NOT EXISTS model_usage (ts TIMESTAMP, day DATE, provider VARCHAR, model VARCHAR, "
       "ok BOOLEAN, error VARCHAR, PRIMARY KEY(ts, provider))")
USAGE = []
LAST_PROVIDER = {}  # son başarılı çağrının sağlayıcısı (bağımsız denetimde yazarı dışlamak için)
RETRY_WAIT_S = int(os.environ.get("MODEL_RETRY_WAIT_S", "65"))


def providers():
    return {"claude": md.claude, "gemini": md.gemini, "groq": md.groq, "sambanova": md.sambanova, "openrouter": md.openrouter, "ollama": md.ollama, "mistral": md.mistral}


def order(env=None):
    env = os.environ if env is None else env
    names = [n.strip().lower() for n in (env.get("MODEL_ORDER") or ",".join(DEFAULT_ORDER)).split(",") if n.strip()]
    unknown = [n for n in names if n not in KEYS]
    if unknown:
        raise RuntimeError("Bilinmeyen sağlayıcı: " + ", ".join(unknown))
    first = (env.get("MODEL_PROVIDER") or "").strip().lower()
    if first in ("anthropic",):
        first = "claude"
    if first:
        if first not in KEYS:
            raise RuntimeError("MODEL_PROVIDER yalnızca " + ", ".join(KEYS) + " olabilir")
        names = [first] + [n for n in names if n != first]
    if zero_spend(env):
        names = [n for n in names if n not in BILLABLE]
    return [n for n in names if any(env.get(k) for k in KEYS[n])]


def limits(env=None):
    """Günlük çağrı sınırları. Ücretli sağlayıcıya, açıkça başka değer verilmedikçe varsayılan bütçe uygulanır."""
    env = os.environ if env is None else env
    out = {name: DEFAULT_PAID_DAILY_LIMIT for name in PAID}
    for part in (env.get("MODEL_DAILY_LIMITS") or "").split(","):
        if "=" in part:
            name, value = part.split("=", 1)
            out[name.strip().lower()] = int(value)
    return out


def _db():
    path = os.environ.get("MODEL_USAGE_DB")
    if not path:
        return None
    try:
        import duckdb
    except ImportError:
        return None
    return duckdb.connect(path)


def used_today(provider, day):
    db = _db()
    if db is None:
        return sum(1 for u in USAGE if u["provider"] == provider and u["day"] == day)
    with closing(db):
        db.execute(DDL)
        return db.execute("SELECT count(*) FROM model_usage WHERE provider=? AND day=?", [provider, day]).fetchone()[0]


def record(provider, ok, error=None):
    now = datetime.now(timezone.utc)
    row = {"ts": now.isoformat(), "day": now.date().isoformat(), "provider": provider,
           "model": md.LAST_MODEL.get(provider, "belirsiz"), "ok": ok, "error": (error or "")[:300]}
    USAGE.append(row)
    db = _db()
    if db is not None:
        with closing(db):
            db.execute(DDL)
            db.execute("INSERT OR IGNORE INTO model_usage VALUES (?,?,?,?,?,?)",
                       [now.replace(tzinfo=None), row["day"], provider, row["model"], ok, row["error"]])
    return row


def _valid(text):
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return False
    return isinstance(parsed, dict) and all(isinstance(parsed.get(k), str) and parsed[k].strip() for k in ("seo_title", "draft"))


def route(payload, call=None, _names=None, _retrying=False, system=None, validate=None, exclude=()):
    """Sıradaki ilk çalışan sağlayıcının JSON metnini döndürür; hepsi başarısızsa RuntimeError.

    system/validate verilirse taslak dışı görevler (ör. olay eşleştirme) aynı sıra, kota ve geçişle çalışır."""
    validate = validate or _valid
    table = call or providers()
    names = [n for n in (_names or order()) if n not in exclude]
    if not names:
        raise RuntimeError("Model credentials or model ID not configured")
    caps, day = limits(), datetime.now(timezone.utc).date().isoformat()
    errors, failed = [], {}
    for name in names:
        if name in caps and used_today(name, day) >= caps[name]:
            errors.append(f"{name}: günlük kota doldu ({caps[name]})")
            continue
        try:
            text = table[name](payload, system) if system else table[name](payload)
        except RuntimeError as e:
            record(name, False, str(e))
            errors.append(f"{name}: {e}")
            failed[name] = str(e)
            continue
        if not validate(text):
            record(name, False, "geçersiz JSON")
            errors.append(f"{name}: geçersiz JSON")
            continue
        record(name, True)
        LAST_PROVIDER["name"] = name
        return text
    # Dakikalık hız sınırı (günlük kota değil) geçicidir: bir kez bekleyip yalnızca o sağlayıcıları yeniden dene.
    retry = [n for n, e in failed.items() if rate_limited(e)] if not _retrying else []
    if retry and RETRY_WAIT_S >= 0:
        time.sleep(RETRY_WAIT_S)
        try:
            return route(payload, {n: table[n] for n in retry}, _names=retry, _retrying=True, system=system, validate=validate)
        except RuntimeError as e:
            errors.append(f"yeniden deneme: {e}")
    raise RuntimeError("Tüm sağlayıcılar başarısız — " + " | ".join(errors))


def rate_limited(error):
    """HTTP 429 ama günlük/aylık kota değil (ör. dakikalık token sınırı)."""
    e = error.lower()
    return "http 429" in e and "quota" not in e and ("per minute" in e or "rate limit" in e)


def report():
    summary = {}
    for u in USAGE:
        s = summary.setdefault(u["provider"], {"ok": 0, "failed": 0, "models": set()})
        s["ok" if u["ok"] else "failed"] += 1
        s["models"].add(u["model"])
    return {p: {"ok": s["ok"], "failed": s["failed"], "models": sorted(s["models"])} for p, s in summary.items()}
