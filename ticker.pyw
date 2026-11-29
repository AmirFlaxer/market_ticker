"""טיקר שערים לשולחן-העבודה: מדדים, ניירות-ערך ומטבעות.

פס דק שנשאר מעל כל החלונות וגולל את השערים. מקור הנתונים: Yahoo Finance (חינמי, בלי מפתח).
קליק-ימני על הפס: הגדרות / רענון / יציאה. גרירה עם הכפתור השמאלי מזיזה את הפס למעלה ולמטה.
ההגדרות נשמרות ב-%APPDATA%\\market_ticker\\config.json.
הרצה בלי חלון-קונסול: pythonw ticker.pyw (או לחיצה כפולה על הקובץ).
"""

import atexit
import ctypes
import json
import os
import threading
import time
import tkinter as tk
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from tkinter import ttk

CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "market_ticker")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

CATEGORIES = [("index", "מדדים"), ("security", "ניירות-ערך"), ("currency", "מטבעות")]

INTERVALS = [
    (15, "כל 15 שניות"),
    (30, "כל 30 שניות"),
    (60, "כל דקה"),
    (120, "כל 2 דקות"),
    (300, "כל 5 דקות"),
    (900, "כל 15 דקות"),
]

PRESETS = [
    # (סימול, שם לתצוגה, קטגוריה, פעיל כברירת-מחדל)
    ("TA35.TA", 'ת"א-35', "index", True),
    ("^TA125.TA", 'ת"א-125', "index", True),
    ("^GSPC", "S&P 500", "index", True),
    ("^IXIC", 'נאסד"ק', "index", False),
    ("^DJI", "דאו ג'ונס", "index", False),
    ("TEVA.TA", "טבע", "security", False),
    ("LUMI.TA", "לאומי", "security", False),
    ("POLI.TA", "פועלים", "security", False),
    ("ESLT.TA", "אלביט", "security", False),
    ("NICE.TA", "נייס", "security", False),
    ("AAPL", "אפל", "security", False),
    ("MSFT", "מיקרוסופט", "security", False),
    ("NVDA", "אנבידיה", "security", False),
    ("USDILS=X", "דולר", "currency", True),
    ("EURILS=X", "אירו", "currency", True),
    ("GBPILS=X", 'ליש"ט', "currency", False),
    ("BTC-USD", "ביטקוין", "currency", False),
]

UA = {"User-Agent": "Mozilla/5.0"}
FONT = ("Segoe UI", 11)
FONT_BOLD = ("Segoe UI", 11, "bold")
FONT_SMALL = ("Segoe UI", 9)  # זמן-השער ליד כלי שאינו חי
FONT_SHEKEL = ("Arial", 11)   # ב-Segoe UI הסימן ₪ בגובה אות קטנה; ב-Arial בגובה הספרות
BG = "#14161b"
FG = "#e8e8e8"
UP = "#3ecf6e"
DOWN = "#ff5c5c"
MUTED = "#8a8f98"
BAR_HEIGHT = 30
# מהירויות תנועה: (מפתח, שם, פיקסלים לשנייה).
# התזוזה מחושבת לפי הזמן שעבר בפועל ולא לפי מספר פריימים: הטיימר של Windows מעגל את
# after() כלפי מעלה (20ms יוצא כ-31ms), וספירת פריימים נתנה 21/32/64 במקום 25/50/100.
SPEEDS = [
    ("slow", "איטי", 25),
    ("medium", "בינוני", 50),
    ("fast", "מהיר", 100),
]
SPEED_BY_KEY = {k: pps for k, _, pps in SPEEDS}
FRAME_MS = 15
GAP = 36             # רווח בין פריטים


# ---------- תצוגת עברית ----------
# tkinter ב-Windows מצייר בכיוון-בסיס שמאל-לימין, אבל מפעיל את אלגוריתם-הכיווניות של יוניקוד.
# לכן מחרוזת שמתחילה באות עברית ומסתיימת באות עברית או בספרה מוצגת נכון.
# מחרוזת שמתחילה בספרה/לועזית או מסתיימת בסימן (":" "..." ")") מתהפכת: מנסחים אותה מחדש,
# לא מוסיפים תווי-כיווניות. נבדק בפיקסלים, 27/11/2026.


# ---------- הגדרות ----------

def default_config():
    return {
        "interval_sec": 60,
        "speed": "medium",
        "paused": False,
        "edge": "top",  # top / bottom
        "instruments": [
            {"symbol": s, "name": n, "category": c, "enabled": e, "custom": False}
            for s, n, c, e in PRESETS
        ],
    }


def load_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
        base = default_config()
        base.update(cfg)
        return base
    except (OSError, ValueError):
        return default_config()


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


# ---------- נתונים ----------

def fetch_quote(symbol):
    """מחזיר dict עם price, change_pct, currency - או None בכישלון."""
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        + urllib.parse.quote(symbol)
        + "?range=1d&interval=1d"
    )
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.load(r)
        meta = data["chart"]["result"][0]["meta"]
        price = meta.get("regularMarketPrice")
        if price is None:
            return None
        pct = meta.get("regularMarketChangePercent")
        if pct is None:
            prev = meta.get("chartPreviousClose") or meta.get("previousClose")
            pct = (price - prev) / prev * 100 if prev else 0.0
        return {
            "price": price,
            "change_pct": pct,
            "currency": meta.get("currency", ""),
            "type": meta.get("instrumentType", ""),
            "time": meta.get("regularMarketTime"),  # מתי נקבע השער (epoch)
            "regular": (meta.get("currentTradingPeriod") or {}).get("regular"),  # שעות המסחר היום
        }
    except Exception:
        return None


# ---------- מקור שני לבדיקה צולבת: CNBC ----------

_CNBC_MAP = {
    "^GSPC": ".SPX", "^IXIC": ".IXIC", "^DJI": ".DJI",
    "TA35.TA": ".TA35", "^TA125.TA": ".TA125",
    "USDILS=X": "ILS=", "BTC-USD": "BTC.CM=",
}


def cnbc_symbol(yahoo_symbol):
    if yahoo_symbol in _CNBC_MAP:
        return _CNBC_MAP[yahoo_symbol]
    if yahoo_symbol.endswith("=X"):          # EURILS=X -> EURILS=
        return yahoo_symbol[:-1]
    if yahoo_symbol.startswith("^"):         # ^XYZ -> .XYZ (ניסיון)
        return "." + yahoo_symbol[1:]
    return yahoo_symbol                      # מניות ארה"ב ו-XXX.TA זהים


def fetch_cnbc(yahoo_symbols):
    """מחזיר {yahoo_symbol: price} מ-CNBC, רק לסימולים שנמצאו שם."""
    mapping = {cnbc_symbol(s): s for s in yahoo_symbols}
    url = (
        "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols="
        + urllib.parse.quote("|".join(mapping))
        + "&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json"
    )
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.load(r)
    quotes = data["FormattedQuoteResult"]["FormattedQuote"]
    if isinstance(quotes, dict):
        quotes = [quotes]
    out = {}
    for q in quotes:
        last = q.get("last")
        if q.get("code") == 0 and last and q.get("symbol") in mapping:
            try:
                out[mapping[q["symbol"]]] = float(last.replace(",", ""))
            except ValueError:
                pass
    return out


FRESH_LIMIT_MIN = 20  # בשעות מסחר: שער ישן מזה = מיושן (נתוני ת"א בחינם מעוכבים בכ-15 דק')
MATCH_TOLERANCE = 0.5  # אחוז פער מותר בין המקורות (זמני-הציטוט שלהם לא זהים)


def market_state(quote, now):
    """מחזיר (גיל-השער-בדקות או None, האם השוק פתוח עכשיו)."""
    age_min = (now - quote["time"]) / 60 if quote.get("time") else None
    reg = quote.get("regular") or {}
    is_open = bool(reg) and reg.get("start", 0) <= now <= reg.get("end", 0)
    return age_min, is_open


HE_DAYS = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]  # לפי tm_wday: שני=0


def quote_stamp(quote, now=None):
    """מתי נקבע השער, לתצוגה בפס. None כשהשער חי (שוק פתוח ושער טרי), כי אז אין מה לומר.
    אחרת רשימת חלקים לפי סדר-הקריאה: ["17:25"] להיום, ["שישי", "23:00"] לשבוע האחרון,
    ["20/11", "23:00"] למה שישן יותר. החלקים נפרדים כדי ש-tkinter לא יערבב עברית וספרות."""
    now = now or time.time()
    if not quote.get("time"):
        return None
    age_min, is_open = market_state(quote, now)
    if is_open and age_min <= FRESH_LIMIT_MIN:
        return None
    t = time.localtime(quote["time"])
    hhmm = time.strftime("%H:%M", t)
    days_ago = (date.fromtimestamp(now) - date.fromtimestamp(quote["time"])).days
    if days_ago == 0:
        return [hhmm]
    if days_ago < 7:
        return [HE_DAYS[t.tm_wday], hhmm]
    return [time.strftime("%d/%m", t), hhmm]


def assess(quote, second_price, now=None):
    """מחזיר (גיל-בדקות, מצב-שוק, פער-באחוזים או None, פסק-דין, תקין?)."""
    now = now or time.time()
    age_min, is_open = market_state(quote, now)
    diff = None
    if second_price:
        diff = (quote["price"] - second_price) / second_price * 100
    problems = []
    if is_open and age_min is not None and age_min > FRESH_LIMIT_MIN:
        problems.append("מיושן")
    if diff is not None and abs(diff) > MATCH_TOLERANCE:
        problems.append("פער בין המקורות")
    if problems:
        verdict = ", ".join(problems)
    elif diff is None:
        verdict = "עדכני, אין מקור שני להשוואה" if is_open else "שוק סגור, אין מקור שני להשוואה"
    else:
        verdict = "תקין"
    return age_min, ("פתוח" if is_open else "סגור"), diff, verdict, not problems


def search_symbols(query):
    url = (
        "https://query1.finance.yahoo.com/v1/finance/search?quotesCount=10&newsCount=0&q="
        + urllib.parse.quote(query)
    )
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.load(r)
    out = []
    for q in data.get("quotes", []):
        if "symbol" not in q:
            continue
        out.append({
            "symbol": q["symbol"],
            "name": q.get("shortname") or q.get("longname") or q["symbol"],
            "exchange": q.get("exchDisp", q.get("exchange", "")),
            "type": q.get("typeDisp", q.get("quoteType", "")),
        })
    return out


def format_price(quote, category):
    p = quote["price"]
    cur = quote["currency"]
    if cur == "ILA":  # מניות בת"א מתומחרות באגורות
        return f"{p / 100:,.2f} ₪"
    if category == "currency":
        return f"{p:,.4f}" if p < 100 else f"{p:,.0f}"
    if category == "index":
        return f"{p:,.2f}"
    suffix = {"USD": " $", "ILS": " ₪", "EUR": " €"}.get(cur, "")
    return f"{p:,.2f}{suffix}"


# ---------- רישום כפס שולחן-עבודה (AppBar) ----------

class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _APPBARDATA(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("hWnd", ctypes.c_void_p),
                ("uCallbackMessage", ctypes.c_uint), ("uEdge", ctypes.c_uint),
                ("rc", _RECT), ("lParam", ctypes.c_ssize_t)]


class AppBar:
    """שומר רצועה בקצה המסך הראשי דרך SHAppBarMessage, כמו שורת-המשימות.
    בלי זה הפס מכסה את שולי החלונות ואת פס-הכותרת של חלון ממוקסם."""

    ABM_NEW, ABM_REMOVE, ABM_QUERYPOS, ABM_SETPOS = 0, 1, 2, 3
    EDGES = {"top": 1, "bottom": 3}

    def __init__(self, root):
        user32 = ctypes.windll.user32
        user32.GetAncestor.restype = ctypes.c_void_p
        user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        self._shell = ctypes.windll.shell32.SHAppBarMessage
        self._shell.argtypes = [ctypes.c_uint32, ctypes.POINTER(_APPBARDATA)]
        self.hwnd = user32.GetAncestor(root.winfo_id(), 2)  # GA_ROOT: החלון העליון של Tk
        self.registered = bool(self._call(self.ABM_NEW))
        atexit.register(self.remove)

    def _call(self, msg, edge=0, rect=(0, 0, 0, 0)):
        abd = _APPBARDATA(cbSize=ctypes.sizeof(_APPBARDATA), hWnd=self.hwnd, uEdge=edge)
        abd.rc = _RECT(*rect)
        result = self._shell(msg, ctypes.byref(abd))
        self.last_rect = (abd.rc.left, abd.rc.top, abd.rc.right, abd.rc.bottom)
        return result

    def set_edge(self, edge, width, height):
        """מחזיר (left, top, right, bottom) של המקום שהתקבל מ-Windows."""
        code = self.EDGES[edge]
        screen_h = ctypes.windll.user32.GetSystemMetrics(1)
        rect = (0, 0, width, height) if edge == "top" else (0, screen_h - height, width, screen_h)
        if not self.registered:
            return rect
        self._call(self.ABM_QUERYPOS, code, rect)  # Windows מזיז מעבר לשורת-המשימות אם צריך
        l, t, r, b = self.last_rect
        rect = (l, t, r, t + height) if edge == "top" else (l, b - height, r, b)
        self._call(self.ABM_SETPOS, code, rect)
        return self.last_rect

    def remove(self):
        if self.registered:
            self._call(self.ABM_REMOVE)
            self.registered = False


# ---------- פס-הטיקר ----------

class Ticker:
    def __init__(self, root):
        self.root = root
        self.cfg = load_config()
        self.quotes = {}
        self.last_update = None
        self.offset = 0.0
        self.strip_width = 0
        self.refresh_job = None
        self.settings_win = None
        self.pool = ThreadPoolExecutor(max_workers=6)

        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg=BG)
        self.screen_w = root.winfo_screenwidth()
        root.geometry(f"{self.screen_w}x{BAR_HEIGHT}+0+0")
        root.update_idletasks()
        self.appbar = AppBar(root)
        self.dock(self.cfg["edge"])

        self.canvas = tk.Canvas(root, bg=BG, highlightthickness=0, height=BAR_HEIGHT)
        self.canvas.pack(fill="both", expand=True)

        self.menu = tk.Menu(root, tearoff=0)
        self.menu.add_command(label="הגדרות", command=self.open_settings)
        self.menu.add_command(label="רענון עכשיו", command=self.refresh_now)
        self.menu.add_command(label="בדיקת נתונים", command=lambda: CheckWindow(self))
        self.menu.add_separator()
        self.speed_var = tk.StringVar(value=self.cfg.get("speed", "medium"))
        speed_menu = tk.Menu(self.menu, tearoff=0)
        for key, label, _ in SPEEDS:
            speed_menu.add_radiobutton(label=label, value=key, variable=self.speed_var,
                                       command=lambda: self.set_speed(self.speed_var.get()))
        self.menu.add_cascade(label="מהירות תנועה", menu=speed_menu)
        self.paused_var = tk.BooleanVar(value=self.cfg.get("paused", False))
        self.menu.add_checkbutton(label="עצירת תנועה", variable=self.paused_var,
                                  command=lambda: self.set_paused(self.paused_var.get()))
        self.menu.add_separator()
        self.menu.add_command(label="יציאה", command=self.quit)
        self.canvas.bind("<Button-3>", self.show_menu)
        self.canvas.bind("<Double-Button-1>", lambda e: self.open_settings())
        self.canvas.bind("<ButtonPress-1>", self.drag_start)
        self.canvas.bind("<B1-Motion>", self.drag_move)
        self.canvas.bind("<ButtonRelease-1>", self.drag_end)

        self.build_strip()
        self.refresh_now()
        self.animate()

    # --- גרירה ---
    def drag_start(self, e):
        self._drag_y = e.y_root - self.root.winfo_y()

    def drag_move(self, e):
        y = max(0, min(e.y_root - self._drag_y, self.root.winfo_screenheight() - BAR_HEIGHT))
        self.root.geometry(f"+0+{y}")

    def drag_end(self, e):
        # שחרור בחצי העליון של המסך מצמיד למעלה, בחצי התחתון למטה
        mid = self.root.winfo_y() + BAR_HEIGHT / 2
        edge = "top" if mid < self.root.winfo_screenheight() / 2 else "bottom"
        self.dock(edge)
        self.cfg["edge"] = edge
        save_config(self.cfg)

    def dock(self, edge):
        """שומר לפס רצועה בקצה המסך (כמו שורת-המשימות), כך שחלונות ממוקסמים לא נכנסים מתחתיו."""
        left, top, right, bottom = self.appbar.set_edge(edge, self.screen_w, BAR_HEIGHT)
        self.root.geometry(f"{right - left}x{bottom - top}+{left}+{top}")

    def show_menu(self, e):
        label = "טרם עודכן" if not self.last_update else "עודכן: " + time.strftime("%H:%M:%S", self.last_update)
        if getattr(self, "_status_item", False):
            self.menu.delete("end")
        self.menu.add_command(label=label, state="disabled")
        self._status_item = True
        self.menu.tk_popup(e.x_root, e.y_root)

    # --- רענון ---
    def enabled(self):
        return [i for i in self.cfg["instruments"] if i.get("enabled")]

    def refresh_now(self):
        if self.refresh_job:
            self.root.after_cancel(self.refresh_job)
        items = self.enabled()
        threading.Thread(target=self._fetch_all, args=(items,), daemon=True).start()
        self.refresh_job = self.root.after(self.cfg["interval_sec"] * 1000, self.refresh_now)

    def _fetch_all(self, items):
        symbols = [i["symbol"] for i in items]
        results = dict(zip(symbols, self.pool.map(fetch_quote, symbols)))
        self.root.after(0, self._apply_quotes, results)

    def _apply_quotes(self, results):
        for sym, q in results.items():
            if q is not None:
                self.quotes[sym] = q
        self.last_update = time.localtime()
        self.build_strip()

    # --- ציור ---
    def _draw_item(self, x_right, inst):
        """מצייר פריט אחד מימין-לשמאל, החל מ-x_right. מחזיר את ה-x השמאלי."""
        c = self.canvas
        mid = BAR_HEIGHT // 2
        q = self.quotes.get(inst["symbol"])
        parts = [(inst["name"], FONT_BOLD, FG)]
        if q is None:
            parts.append(("-", FONT, MUTED))
        else:
            pct = q["change_pct"]
            color = UP if pct > 0 else DOWN if pct < 0 else MUTED
            sign = "▲" if pct > 0 else "▼" if pct < 0 else "■"
            price = format_price(q, inst["category"])
            if price.endswith(" ₪"):  # ב-Segoe UI הסימן בגובה אות קטנה ונראה משובש, ולכן מצויר בנפרד
                parts.append(("₪", FONT_SHEKEL, FG))
                price = price[:-2]
            parts.append((price, FONT, FG))
            parts.append((f"{sign} {abs(pct):.2f}%", FONT, color))
            stamp = quote_stamp(q)
            if stamp:
                parts.extend((s, FONT_SMALL, MUTED) for s in stamp)
        x = x_right
        for text, font, color in parts:
            item = c.create_text(x, mid, text=text, font=font, fill=color, anchor="e", tags="strip")
            bbox = c.bbox(item)
            x = bbox[0] - (4 if font in (FONT_SMALL, FONT_SHEKEL) else 8)
        return x

    def build_strip(self):
        """מצייר עותקים של רצועת-הפריטים כך שיכסו את כל רוחב המסך, ושומר על מיקום-הגלילה."""
        c = self.canvas
        c.delete("strip")
        items = self.enabled()
        if not items:
            c.create_text(self.screen_w - 10, BAR_HEIGHT // 2, text="לא נבחרו כלים - קליק-ימני ואז הגדרות",
                          font=FONT, fill=MUTED, anchor="e", tags="strip")
            self.strip_width = 0
            return
        # מדידת רוחב עותק אחד: ציור זמני מ-0
        x = 0
        for inst in items:
            x = self._draw_item(x, inst) - GAP
        self.strip_width = -x
        c.delete("strip")
        self.offset %= self.strip_width
        copies = int(self.screen_w / self.strip_width) + 2
        # הפס זז ימינה (מוסכמת-טיקר בעברית): הפריט הראשון בקצה הימני של כל עותק,
        # עותק 0 צמוד לקצה הימני של המסך (פלוס ההיסט) והשאר משמאלו.
        x = self.screen_w + self.offset
        for _ in range(copies):
            for inst in items:
                x = self._draw_item(x, inst) - GAP

    def animate(self):
        now = time.perf_counter()
        elapsed = min(now - getattr(self, "_last_frame", now), 0.1)  # אחרי השהיה ארוכה לא "לקפוץ"
        self._last_frame = now
        if self.strip_width > 0 and not self.cfg.get("paused"):
            pps = SPEED_BY_KEY.get(self.cfg.get("speed"), SPEED_BY_KEY["medium"])
            self._carry = getattr(self, "_carry", 0.0) + pps * elapsed
            step = int(self._carry)  # רק פיקסלים שלמים, השארית נצברת לפריים הבא
            if step:
                self._carry -= step
                self.canvas.move("strip", step, 0)
                self.offset += step
                if self.offset >= self.strip_width:
                    self.canvas.move("strip", -self.strip_width, 0)
                    self.offset -= self.strip_width
        self.root.after(FRAME_MS, self.animate)

    def set_speed(self, key):
        self.cfg["speed"] = key
        self.speed_var.set(key)
        save_config(self.cfg)

    def set_paused(self, paused):
        self.cfg["paused"] = paused
        self.paused_var.set(paused)
        save_config(self.cfg)

    # --- הגדרות ---
    def open_settings(self):
        if self.settings_win and self.settings_win.win.winfo_exists():
            self.settings_win.win.lift()
            return
        self.settings_win = SettingsWindow(self)

    def apply_settings(self, cfg):
        # מה שהשתנה מחוץ לחלון ההגדרות בזמן שהיה פתוח (גרירה, עצירה מהתפריט) נשמר כמו שהוא
        cfg["edge"] = self.cfg.get("edge", "top")
        cfg["paused"] = self.cfg.get("paused", False)
        self.cfg = cfg
        self.speed_var.set(cfg.get("speed", "medium"))
        save_config(cfg)
        self.build_strip()
        self.refresh_now()

    def quit(self):
        self.appbar.remove()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()


# ---------- חלון ההגדרות ----------

class SettingsWindow:
    def __init__(self, ticker):
        self.ticker = ticker
        self.cfg = json.loads(json.dumps(ticker.cfg))  # עותק לעריכה
        self.win = tk.Toplevel(ticker.root)
        self.win.title("הגדרות טיקר")
        self.win.attributes("-topmost", True)
        self.win.geometry("560x600")
        self.vars = {}

        top = ttk.Frame(self.win, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="תדירות עדכון").pack(side="right")
        self.interval = ttk.Combobox(top, state="readonly", width=14,
                                     values=[label for _, label in INTERVALS], justify="right")
        current = next((i for i, (s, _) in enumerate(INTERVALS) if s == self.cfg["interval_sec"]), 2)
        self.interval.current(current)
        self.interval.pack(side="right", padx=8)
        ttk.Label(top, text="מהירות תנועה").pack(side="right", padx=(16, 0))
        self.speed = ttk.Combobox(top, state="readonly", width=8,
                                  values=[label for _, label, _ in SPEEDS], justify="right")
        keys = [k for k, _, _ in SPEEDS]
        self.speed.current(keys.index(self.cfg.get("speed", "medium")) if self.cfg.get("speed") in keys else 1)
        self.speed.pack(side="right", padx=8)

        self.nb = ttk.Notebook(self.win)
        self.nb.pack(fill="both", expand=True, padx=10)
        self.tabs = {}
        for key, label in reversed(CATEGORIES):  # הטאב הראשון מימין
            frame = ttk.Frame(self.nb, padding=8)
            self.nb.add(frame, text=label)
            self.tabs[key] = frame
        self.nb.select(self.tabs[CATEGORIES[0][0]])
        self.render_lists()

        # הוספת כלי חדש לטאב הנוכחי
        add = ttk.LabelFrame(self.win, text="הוספת כלי לטאב הנוכחי", padding=8)
        add.pack(fill="x", padx=10, pady=8)
        row = ttk.Frame(add)
        row.pack(fill="x")
        ttk.Button(row, text="חיפוש", command=self.do_search).pack(side="left")
        self.query = ttk.Entry(row, justify="right")
        self.query.pack(side="right", fill="x", expand=True, padx=(0, 6))
        self.query.bind("<Return>", lambda e: self.do_search())
        self.results = tk.Listbox(add, height=5, justify="right")
        self.results.pack(fill="x", pady=6)
        self.results_data = []
        row2 = ttk.Frame(add)
        row2.pack(fill="x")
        ttk.Button(row2, text="הוסף", command=self.add_selected).pack(side="left")
        self.display_name = ttk.Entry(row2, justify="right")
        self.display_name.pack(side="right", fill="x", expand=True, padx=(0, 6))
        ttk.Label(row2, text="שם לתצוגה").pack(side="right")
        self.results.bind("<<ListboxSelect>>", self.on_pick)
        self.status = ttk.Label(add, text="", foreground="#a33")
        self.status.pack(anchor="e")

        bottom = ttk.Frame(self.win, padding=10)
        bottom.pack(fill="x")
        ttk.Button(bottom, text="שמור", command=self.save).pack(side="right")
        ttk.Button(bottom, text="ביטול", command=self.win.destroy).pack(side="right", padx=6)

    def render_lists(self):
        for key, frame in self.tabs.items():
            for w in frame.winfo_children():
                w.destroy()
            for inst in self.cfg["instruments"]:
                if inst["category"] != key:
                    continue
                row = ttk.Frame(frame)
                row.pack(fill="x", pady=1)
                var = tk.BooleanVar(value=inst.get("enabled", False))
                var.trace_add("write", lambda *_a, i=inst, v=var: i.__setitem__("enabled", v.get()))
                ttk.Checkbutton(row, variable=var).pack(side="right")
                ttk.Label(row, text=inst["name"]).pack(side="right", padx=4)
                ttk.Label(row, text=inst["symbol"], foreground=MUTED).pack(side="right", padx=4)
                if inst.get("custom"):
                    ttk.Button(row, text="הסר", width=5,
                               command=lambda i=inst: self.remove(i)).pack(side="left")
                self.vars[id(inst)] = var

    def remove(self, inst):
        self.cfg["instruments"].remove(inst)
        self.render_lists()

    def current_category(self):
        selected = self.nb.select()
        return next(k for k, f in self.tabs.items() if str(f) == selected)

    def do_search(self):
        q = self.query.get().strip()
        if not q:
            return
        self.status.config(text="מחפש")

        def work():
            try:
                res = search_symbols(q)
                err = "" if res else "לא נמצאו תוצאות"
            except Exception:
                res, err = [], "החיפוש נכשל - בדוק חיבור לאינטרנט"
            self.win.after(0, self.show_results, res, err)

        threading.Thread(target=work, daemon=True).start()

    def show_results(self, res, err):
        self.status.config(text=err)
        self.results_data = res
        self.results.delete(0, "end")
        for r in res:
            self.results.insert("end", f"{r['symbol']}  |  {r['name']}  |  {r['exchange']}  |  {r['type']}")

    def on_pick(self, _e):
        sel = self.results.curselection()
        if not sel:
            return
        self.display_name.delete(0, "end")
        self.display_name.insert(0, self.results_data[sel[0]]["name"])

    def add_selected(self):
        sel = self.results.curselection()
        if not sel:
            self.status.config(text="בחר תוצאה מהרשימה")
            return
        r = self.results_data[sel[0]]
        if any(i["symbol"] == r["symbol"] for i in self.cfg["instruments"]):
            self.status.config(text="הכלי כבר ברשימה")
            return
        self.cfg["instruments"].append({
            "symbol": r["symbol"],
            "name": self.display_name.get().strip() or r["name"],
            "category": self.current_category(),
            "enabled": True,
            "custom": True,
        })
        self.status.config(text="")
        self.render_lists()

    def save(self):
        self.cfg["interval_sec"] = INTERVALS[self.interval.current()][0]
        self.cfg["speed"] = SPEEDS[self.speed.current()][0]
        self.ticker.apply_settings(self.cfg)
        self.win.destroy()


# ---------- חלון בדיקת הנתונים ----------

class CheckWindow:
    """מושך מחדש מ-Yahoo ומ-CNBC ומציג לכל כלי: שער, זמן הציטוט, גילו, מצב השוק ופער בין המקורות."""

    # סדר העמודות מימין לשמאל (Treeview מצייר משמאל, ולכן נהפוך)
    COLS = [("name", "כלי", 110), ("yahoo", "Yahoo", 100), ("cnbc", "CNBC", 100),
            ("diff", "פער", 70), ("time", "זמן הציטוט", 110), ("age", "עדכניות", 120),
            ("market", "שוק", 60), ("verdict", "מצב", 190)]

    def __init__(self, ticker):
        self.ticker = ticker
        self.win = tk.Toplevel(ticker.root)
        self.win.title("בדיקת נתונים")
        self.win.attributes("-topmost", True)
        self.win.geometry("900x420")

        cols = [c for c, _, _ in reversed(self.COLS)]
        self.tree = ttk.Treeview(self.win, columns=cols, show="headings", height=14)
        for key, title, width in self.COLS:
            self.tree.heading(key, text=title, anchor="e")
            self.tree.column(key, width=width, anchor="e")
        self.tree.tag_configure("bad", foreground="#c0392b")
        self.tree.tag_configure("ok", foreground="#1e8449")
        self.tree.pack(fill="both", expand=True, padx=10, pady=(10, 4))

        # בלי wraplength: עם גלישת-שורות tkinter מצייר מילה-מילה ושובר את סדר העברית
        note = (f"נתוני ת\"א מעוכבים בכ-15 דקות · מיושן = מעל {FRESH_LIMIT_MIN} דקות בשעות מסחר"
                f" · פער מותר בין המקורות עד {MATCH_TOLERANCE} אחוז")
        ttk.Label(self.win, text=note, foreground=MUTED).pack(anchor="e", padx=10)

        bottom = ttk.Frame(self.win, padding=10)
        bottom.pack(fill="x")
        ttk.Button(bottom, text="בדוק שוב", command=self.run).pack(side="right")
        self.status = ttk.Label(bottom, text="")
        self.status.pack(side="right", padx=10)
        self.run()

    def run(self):
        self.status.config(text="בודק")
        items = [dict(i) for i in self.ticker.enabled()]
        threading.Thread(target=self._work, args=(items,), daemon=True).start()

    def _work(self, items):
        symbols = [i["symbol"] for i in items]
        yahoo = dict(zip(symbols, self.ticker.pool.map(fetch_quote, symbols)))
        try:
            cnbc, cnbc_err = fetch_cnbc(symbols), ""
        except Exception:
            cnbc, cnbc_err = {}, "המקור השני (CNBC) לא זמין כרגע ולכן נבדקה רק עדכניות"
        self.win.after(0, self._show, items, yahoo, cnbc, cnbc_err)

    def _show(self, items, yahoo, cnbc, cnbc_err):
        if not self.win.winfo_exists():
            return
        self.tree.delete(*self.tree.get_children())
        bad = 0
        for inst in items:
            q = yahoo.get(inst["symbol"])
            if q is None:
                row = {"name": inst["name"], "verdict": "אין נתונים מהמקור הראשי",
                       "yahoo": "-", "cnbc": "-", "diff": "-", "time": "-", "age": "-", "market": "-"}
                bad += 1
                tag = "bad"
            else:
                second = cnbc.get(inst["symbol"])
                age, market, diff, verdict, ok = assess(q, second)
                when = time.strftime("%d/%m %H:%M", time.localtime(q["time"])) if q.get("time") else "-"
                if age is None:
                    age_txt = "-"
                elif age < 60:
                    age_txt = f"לפני {age:.0f} דקות"
                elif age < 48 * 60:
                    age_txt = f"לפני {age / 60:.1f} שעות"
                else:
                    age_txt = f"לפני {age / 1440:.0f} ימים"
                row = {
                    "name": inst["name"],
                    "yahoo": f"{q['price']:,.4f}" if q["price"] < 100 else f"{q['price']:,.2f}",
                    "cnbc": "-" if second is None else (f"{second:,.4f}" if second < 100 else f"{second:,.2f}"),
                    "diff": "-" if diff is None else f"{diff:+.2f}%",
                    "time": when,
                    "age": age_txt,
                    "market": market,
                    "verdict": verdict,
                }
                tag = "ok" if ok else "bad"
                bad += tag == "bad"
            self.tree.insert("", "end", values=[row[c] for c, _, _ in reversed(self.COLS)], tags=(tag,))
        summary = "הכל תקין" if not bad else f"כלים שדורשים תשומת-לב: {bad}"
        text = f"{summary}, נבדק ב-{time.strftime('%H:%M:%S')}"
        if cnbc_err:
            text = cnbc_err + " · " + text
        self.status.config(text=text)


def already_running():
    """מופע יחיד: mutex בשם קבוע. אם כבר קיים, טיקר אחר רץ. ה-handle נשמר עד סוף התהליך."""
    global _MUTEX
    try:
        import ctypes
        _MUTEX = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\MarketTickerSingleInstance")
        return ctypes.windll.kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return False


def main():
    if already_running():
        return
    try:  # חדות על מסכי High-DPI
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    Ticker(root)
    root.mainloop()


if __name__ == "__main__":
    main()
