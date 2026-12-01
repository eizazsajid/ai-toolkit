import os
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # python-dotenv is optional; env vars can be set directly

from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, make_response
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash
import PyPDF2
from werkzeug.utils import secure_filename
from functools import wraps
from datetime import datetime, timedelta
import re
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# Database location is configurable so tests can use a throwaway DB.
# Default is database.db next to app.py; the delivered copy ships WITHOUT one.
DATABASE_PATH = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "database.db"))

app = Flask(__name__)
SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError(
        "SECRET_KEY environment variable is not set. "
        "Set it before starting AI Toolkit, e.g. SECRET_KEY=<a long random value> "
        "(never commit a real key to the repo)."
    )
app.secret_key = SECRET_KEY

# ==================== GOOGLE SIGN-IN ====================
# Google OAuth via Authlib. Works only when both env vars are set on the host
# (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET in the PythonAnywhere WSGI file);
# otherwise the Google buttons show a "not set up yet" message.
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET")
GOOGLE_REDIRECT_URI = "https://eizazsajid.pythonanywhere.com/auth/google/callback"

oauth = None
google = None
try:
    from authlib.integrations.flask_client import OAuth
    oauth = OAuth(app)
    if GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET:
        google = oauth.register(
            name='google',
            client_id=GOOGLE_CLIENT_ID,
            client_secret=GOOGLE_CLIENT_SECRET,
            server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
            client_kwargs={'scope': 'openid email profile'},
        )
except ImportError:
    pass  # Authlib not installed; Google sign-in stays off until it is

# Upload settings
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
ALLOWED_EXTENSIONS = {'pdf'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# ==================== HELPER FUNCTIONS ====================
def get_tools_list():
    """Returns list of all tools for tools.html"""
    return [
        {'id': 'summarizer', 'name': 'Text Summarizer', 'icon': '✂️', 'desc': 'Summarize long texts', 'url': '/summarizer', 'cost': 1},
        {'id': 'paraphraser', 'name': 'AI Paraphraser', 'icon': '🔄', 'desc': 'Rewrite text in different styles', 'url': '/paraphraser', 'cost': 1},
        {'id': 'grammar_fixer', 'name': 'Grammar Fixer', 'icon': '🔧', 'desc': 'Fix grammar and punctuation errors', 'url': '/grammar_fixer', 'cost': 1},
        {'id': 'sentiment', 'name': 'Sentiment Analysis', 'icon': '😊', 'desc': 'Analyze emotional tone of text', 'url': '/sentiment', 'cost': 2},
        {'id': 'keywords', 'name': 'Keyword Extractor', 'icon': '🔑', 'desc': 'Extract important keywords', 'url': '/keywords', 'cost': 2},
        {'id': 'pdf', 'name': 'PDF Summarizer', 'icon': '📑', 'desc': 'Upload PDF and get AI summary', 'url': '/pdf', 'cost': 3},
        {'id': 'chatbot', 'name': 'AI Chat Assistant', 'icon': '💬', 'desc': '24/7 intelligent assistant', 'url': '/chatbot', 'cost': 1},
        {'id': 'image_generator', 'name': 'AI Image Generator', 'icon': '🎨', 'desc': 'Create images from text descriptions', 'url': '/image-generator', 'cost': 5},
        {'id': 'resume_maker', 'name': 'Resume Maker', 'icon': '📄', 'desc': 'Create professional resumes', 'url': '/resume-maker', 'cost': 10},
    ]

# ==================== DATABASE ====================
def init_database():
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    
    # Users Table
    c.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            full_name TEXT,
            phone TEXT,
            credits INTEGER DEFAULT 100,
            is_admin INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Chat History
    c.execute('''
        CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            user_message TEXT,
            ai_response TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id)
        )
    ''')
    
    # Activity Logs table
    c.execute('''
        CREATE TABLE IF NOT EXISTS activity_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            username TEXT NOT NULL,
            action TEXT NOT NULL,
            details TEXT,
            credits_used INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Generated Images
    c.execute('''
        CREATE TABLE IF NOT EXISTS generated_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            username TEXT NOT NULL,
            prompt TEXT NOT NULL,
            image_url TEXT,
            credits_used INTEGER DEFAULT 5,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Generated Resumes
    c.execute('''
        CREATE TABLE IF NOT EXISTS generated_resumes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            username TEXT NOT NULL,
            name TEXT NOT NULL,
            resume_html TEXT,
            credits_used INTEGER DEFAULT 10,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # User Tools Usage
    c.execute('''
        CREATE TABLE IF NOT EXISTS user_tools (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            tool_name TEXT,
            usage_count INTEGER DEFAULT 0,
            last_used TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id)
        )
    ''')
    
    # NEW: Recent Input/Output Storage
    c.execute('''
        CREATE TABLE IF NOT EXISTS recent_io (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            username TEXT NOT NULL,
            tool_name TEXT NOT NULL,
            user_input TEXT NOT NULL,
            ai_output TEXT NOT NULL,
            response_time FLOAT DEFAULT 0.0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id)
        )
    ''')
    
    # Most recent summarized PDF per user, so the PDF chat widget can
    # answer questions about that document (text only, file is deleted
    # right after summarising; one row per user, replaced on each upload).
    c.execute('''
        CREATE TABLE IF NOT EXISTS pdf_docs (
            user_id INTEGER PRIMARY KEY,
            filename TEXT,
            text TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users (id)
        )
    ''')
    
    conn.commit()
    conn.close()
    print("✅ Database initialized with all features!")

init_database()

# ==================== HELPERS ====================
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user' not in session:
            flash('Please login to access this page', 'error')
            # Store current URL for redirect after login
            session['next_url'] = request.url
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

def get_user_info(username):
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute("SELECT id, credits, is_admin, full_name FROM users WHERE username = ?", (username,))
    user = c.fetchone()
    conn.close()
    
    if not user:
        return None
    
    return user

def check_credits(user_id, cost=1):
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute("SELECT credits FROM users WHERE id = ?", (user_id,))
    result = c.fetchone()
    conn.close()
    
    if not result:
        return False
    
    return result[0] >= cost

def deduct_credits(user_id, cost=1):
    if not check_credits(user_id, cost):
        return False
    
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute("UPDATE users SET credits = credits - ? WHERE id = ?", (cost, user_id))
    conn.commit()
    
    c.execute("SELECT credits FROM users WHERE id = ?", (user_id,))
    new_credits = c.fetchone()[0]
    conn.close()
    
    if 'credits' in session:
        session['credits'] = new_credits
    
    return new_credits

def add_activity_log(username, action, details="", credits_used=0):
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    
    c.execute("SELECT id FROM users WHERE username = ?", (username,))
    user = c.fetchone()
    
    if user:
        user_id = user[0]
        c.execute('''
            INSERT INTO activity_logs (user_id, username, action, details, credits_used)
            VALUES (?, ?, ?, ?, ?)
        ''', (user_id, username, action, details, credits_used))
    else:
        c.execute('''
            INSERT INTO activity_logs (username, action, details, credits_used)
            VALUES (?, ?, ?, ?)
        ''', (username, action, details, credits_used))
    
    conn.commit()
    conn.close()

def log_tool_usage(user_id, tool_name):
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    
    c.execute("SELECT id, usage_count FROM user_tools WHERE user_id = ? AND tool_name = ?", 
              (user_id, tool_name))
    existing = c.fetchone()
    
    if existing:
        c.execute("UPDATE user_tools SET usage_count = usage_count + 1, last_used = CURRENT_TIMESTAMP WHERE id = ?", 
                  (existing[0],))
    else:
        c.execute("INSERT INTO user_tools (user_id, tool_name, usage_count, last_used) VALUES (?, ?, 1, CURRENT_TIMESTAMP)",
                  (user_id, tool_name))
    
    conn.commit()
    conn.close()

# NEW: Save input/output to database
def save_recent_io(user_id, username, tool_name, user_input, ai_output, response_time=0.0):
    """Save recent input/output for dashboard display"""
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    
    # Truncate long text for display
    display_input = user_input[:500] + "..." if len(user_input) > 500 else user_input
    display_output = ai_output[:500] + "..." if len(ai_output) > 500 else ai_output
    
    c.execute('''
        INSERT INTO recent_io (user_id, username, tool_name, user_input, ai_output, response_time)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (user_id, username, tool_name, display_input, display_output, response_time))
    
    # Keep only last 5 records per user
    c.execute('''
        DELETE FROM recent_io WHERE id IN (
            SELECT id FROM recent_io WHERE user_id = ? 
            ORDER BY created_at DESC 
            LIMIT -1 OFFSET 5
        )
    ''', (user_id,))
    
    conn.commit()
    conn.close()

# NEW: Get recent input/output
def get_recent_io(username):
    """Get most recent input/output for dashboard"""
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute('''
        SELECT user_input, ai_output, response_time, created_at, tool_name 
        FROM recent_io 
        WHERE username = ? 
        ORDER BY created_at DESC 
        LIMIT 1
    ''', (username,))
    recent = c.fetchone()
    conn.close()
    
    if recent:
        return {
            'input': recent[0],
            'output': recent[1],
            'response_time': recent[2],
            'created_at': recent[3],
            'tool': recent[4]
        }
    return None

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def extract_pdf_text(filepath):
    text = ""
    try:
        with open(filepath, 'rb') as file:
            pdf_reader = PyPDF2.PdfReader(file)
            for page in pdf_reader.pages:
                text += page.extract_text()
    except Exception as e:
        print(f"PDF Error: {e}")
    return text

def get_todays_usage(username):
    """Get today's tool usage count"""
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    today = datetime.now().date()
    c.execute(
        "SELECT COUNT(*) FROM activity_logs WHERE username = ? AND DATE(created_at) = ? AND credits_used > 0",
        (username, today)
    )
    count = c.fetchone()[0]
    conn.close()
    return count

def get_weekly_usage(username):
    """Get weekly tool usage count"""
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    week_ago = (datetime.now() - timedelta(days=7)).date()
    c.execute(
        "SELECT COUNT(*) FROM activity_logs WHERE username = ? AND DATE(created_at) >= ? AND credits_used > 0",
        (username, week_ago)
    )
    count = c.fetchone()[0]
    conn.close()
    return count

def get_total_tools_used(username):
    """Get count of distinct tools used"""
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute(
        "SELECT COUNT(DISTINCT action) FROM activity_logs WHERE username = ? AND credits_used > 0",
        (username,)
    )
    count = c.fetchone()[0]
    conn.close()
    return count

def get_recent_activities(username, limit=5):
    """Get recent activities for dashboard"""
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute('''
        SELECT action, details, created_at, credits_used FROM activity_logs 
        WHERE username = ? 
        ORDER BY created_at DESC 
        LIMIT ?
    ''', (username, limit))
    activities = c.fetchall()
    conn.close()
    
    return [(row[0], row[1] if row[1] else 'Completed successfully', row[2], row[3]) for row in activities]

def get_tool_stats(username):
    """Get tool usage statistics"""
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute('''
        SELECT tool_name, usage_count FROM user_tools 
        WHERE user_id = (SELECT id FROM users WHERE username = ?) 
        ORDER BY usage_count DESC
    ''', (username,))
    tool_stats = c.fetchall()
    conn.close()
    
    # Convert to dictionary for easy access in templates
    stats_dict = {}
    for tool_name, count in tool_stats:
        stats_dict[tool_name] = count
    
    return stats_dict

# ==================== AI (REAL OR DEMO) ====================
# Two real-AI providers, in order:
#   1. OpenAI — key from OPENAI_API_KEY, model gpt-3.5-turbo
#      (as in the original utils/database.py call_openai).
#   2. Pollinations — FREE, no key needed, OpenAI-compatible endpoint
#      https://text.pollinations.ai/openai, model gpt-oss-20b
#      (verified 30 Nov 2026). Free lane: 100 replies/day per IP,
#      resets 00:00 UTC; a free key from enter.pollinations.ai
#      (GitHub sign-in) removes the limit. The `openai` package is
#      imported lazily, so the app runs WITHOUT it.
# If neither provider can be used (package missing), tools run in clearly
# labelled DEMO mode and cost 0 credits. Demo output never pretends to
# be real AI output: every demo reply starts with "[Demo ...]".
DEMO_PREFIX = "[Demo \u2014 no AI provider set up]"

POLLINATIONS_BASE_URL = "https://text.pollinations.ai/openai"
POLLINATIONS_MODEL = "gpt-oss-20b"

def ai_provider():
    """'openai' when OPENAI_API_KEY is set, else 'pollinations' (free)."""
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    return "pollinations"

def ai_available():
    """True only when a real AI call can be made (provider + package)."""
    try:
        import openai  # noqa: F401
    except ImportError:
        return False
    return ai_provider() is not None

_POSITIVE_WORDS = {"good", "great", "love", "happy", "excellent", "amazing",
                   "wonderful", "best", "nice", "like", "enjoy", "fantastic", "brilliant"}
_NEGATIVE_WORDS = {"bad", "hate", "sad", "terrible", "awful", "worst", "poor",
                   "angry", "dislike", "horrible", "disappointing", "annoying"}
_STOPWORDS = {"this", "that", "with", "from", "have", "been", "will", "would",
              "there", "their", "about", "which", "when", "what", "your", "into",
              "more", "than", "them", "then", "also", "some", "such", "only"}

def _demo_response(prompt):
    """Honest local demo output. Never charges credits, never claims to be AI."""
    if prompt.startswith("Answer the question below using only the document text"):
        question = prompt.rsplit("Question: ", 1)[-1].strip() if "Question: " in prompt else prompt
        return (f"{DEMO_PREFIX} Demo mode cannot answer questions about the document. "
                f"Your question was: \"{question[:200]}\" "
                f"Install the 'openai' Python package to enable live answers via the free Pollinations API (0 credits used for this demo reply).")
    if prompt.startswith("Summarize this text concisely: "):
        body = prompt[len("Summarize this text concisely: "):].strip()
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", body) if s.strip()]
        sample = " ".join(sentences[:2]) or body[:200]
        return f"{DEMO_PREFIX} Sample summary (first sentences of your text, not an AI summary): {sample}"
    if prompt.startswith("Summarize this document concisely: "):
        body = prompt[len("Summarize this document concisely: "):].strip()
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", body) if s.strip()]
        sample = " ".join(sentences[:2]) or body[:200]
        return f"{DEMO_PREFIX} Sample summary (first sentences of the document, not an AI summary): {sample}"
    if prompt.startswith("Paraphrase this text while keeping the meaning: "):
        body = prompt[len("Paraphrase this text while keeping the meaning: "):].strip()
        return f"{DEMO_PREFIX} Demo mode does not rewrite text. Your text (unchanged): {body}"
    if prompt.startswith("Fix grammar and punctuation errors in this text: "):
        body = prompt[len("Fix grammar and punctuation errors in this text: "):].strip()
        return f"{DEMO_PREFIX} Demo mode does not correct grammar. Your text (unchanged): {body}"
    if prompt.startswith("Analyze sentiment of this text: "):
        body = prompt[len("Analyze sentiment of this text: "):].strip()
        words = re.findall(r"[a-z]+", body.lower())
        pos = sum(1 for w in words if w in _POSITIVE_WORDS)
        neg = sum(1 for w in words if w in _NEGATIVE_WORDS)
        verdict = "Positive" if pos > neg else ("Negative" if neg > pos else "Neutral / mixed")
        return (f"{DEMO_PREFIX} Demo sentiment estimate (simple word-list count, not AI): "
                f"{verdict} \u2014 {pos} positive word(s), {neg} negative word(s) found.")
    if prompt.startswith("Extract important keywords from this text: "):
        body = prompt[len("Extract important keywords from this text: "):].strip()
        words = [w for w in re.findall(r"[a-z]{4,}", body.lower()) if w not in _STOPWORDS]
        freq = {}
        for w in words:
            freq[w] = freq.get(w, 0) + 1
        top = sorted(freq, key=freq.get, reverse=True)[:10]
        return (f"{DEMO_PREFIX} Frequent words in your text (not AI keywords): "
                + (", ".join(top) if top else "(no words of 4+ letters found)"))
    # Chatbot / anything else: echo honestly, do not invent an answer.
    return (f"{DEMO_PREFIX} I am running in demo mode because the 'openai' Python package is not installed, "
            f"so I cannot give a real AI answer. I received your message: \"{prompt[:200]}\" "
            f"Install the package to enable live AI replies via the free Pollinations API (0 credits used for this demo reply).")

def call_openai(prompt, system_message="You are a helpful assistant."):
    """Returns (response_text, response_time_seconds, is_demo).

    Real path: OpenAI (gpt-3.5-turbo) when OPENAI_API_KEY is set,
    otherwise Pollinations (gpt-oss-20b, free, no key).
    Demo path: honest local sample, clearly labelled, costs 0 credits.
    """
    start_time = time.time()
    if ai_available():
        from openai import OpenAI
        provider = ai_provider()
        if provider == "openai":
            client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
            model = "gpt-3.5-turbo"
        else:
            # Pollinations anonymous lane needs no key; the client
            # still requires some api_key value, so pass a placeholder.
            client = OpenAI(api_key="pollinations", base_url=POLLINATIONS_BASE_URL)
            model = POLLINATIONS_MODEL
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_message},
                {"role": "user", "content": prompt},
            ],
        )
        return response.choices[0].message.content, round(time.time() - start_time, 2), False
    return _demo_response(prompt), round(time.time() - start_time, 2), True

# No image-generation provider is connected (no DALL-E / image API key).
# The old code returned dead Unsplash links and charged 5 credits for them.
# Until a real image API is wired, the image tool shows this notice and
# charges 0 credits.
IMAGE_DEMO_NOTICE = ("Image generation is not connected yet: no image provider "
                     "(e.g. DALL-E) is configured, so no image was created and "
                     "no credits were charged. Set up an image API to enable it.")

# Flask serves files under /static/ itself; no custom static route is needed.

# ==================== AUTH ROUTES ====================
@app.route('/')
def home():
    if 'user' in session:
        return redirect(url_for('dashboard'))
    return render_template('index.html')

# Info pages (public; no login needed to read them).
@app.route('/terms')
def terms():
    return render_template('terms.html')

@app.route('/privacy')
def privacy():
    return render_template('privacy.html')

@app.route('/help')
def help_page():
    return render_template('help.html')

# ==================== HTML FILES REDIRECT FIX ====================
@app.route('/tools.html')
def redirect_tools_html():
    if 'user' not in session:
        flash('Please login to access this page', 'error')
        session['next_url'] = url_for('all_tools')
        return redirect(url_for('login'))
    return redirect(url_for('all_tools'))

# Other HTML redirects (keep as is)
@app.route('/summarizer.html')
def redirect_summarizer_html():
    if 'user' not in session:
        flash('Please login first', 'error')
        session['next_url'] = url_for('summarizer')
        return redirect(url_for('login'))
    return redirect(url_for('summarizer'))

@app.route('/paraphraser.html')
def redirect_paraphraser_html():
    if 'user' not in session:
        flash('Please login first', 'error')
        session['next_url'] = url_for('paraphraser')
        return redirect(url_for('login'))
    return redirect(url_for('paraphraser'))

@app.route('/grammar_fixer.html')
def redirect_grammar_fixer_html():
    if 'user' not in session:
        flash('Please login first', 'error')
        session['next_url'] = url_for('grammar_fixer')
        return redirect(url_for('login'))
    return redirect(url_for('grammar_fixer'))

@app.route('/sentiment.html')
def redirect_sentiment_html():
    if 'user' not in session:
        flash('Please login first', 'error')
        session['next_url'] = url_for('sentiment')
        return redirect(url_for('login'))
    return redirect(url_for('sentiment'))

@app.route('/keywords.html')
def redirect_keywords_html():
    if 'user' not in session:
        flash('Please login first', 'error')
        session['next_url'] = url_for('keywords')
        return redirect(url_for('login'))
    return redirect(url_for('keywords'))

@app.route('/pdf.html')
def redirect_pdf_html():
    if 'user' not in session:
        flash('Please login first', 'error')
        session['next_url'] = url_for('pdf_summary')
        return redirect(url_for('login'))
    return redirect(url_for('pdf_summary'))

@app.route('/chatbot.html')
def redirect_chatbot_html():
    if 'user' not in session:
        flash('Please login first', 'error')
        session['next_url'] = url_for('chatbot')
        return redirect(url_for('login'))
    return redirect(url_for('chatbot'))

@app.route('/image-generator.html')
def redirect_image_generator_html():
    if 'user' not in session:
        flash('Please login first', 'error')
        session['next_url'] = url_for('image_generator')
        return redirect(url_for('login'))
    return redirect(url_for('image_generator'))

@app.route('/resume-maker.html')
def redirect_resume_maker_html():
    if 'user' not in session:
        flash('Please login first', 'error')
        session['next_url'] = url_for('resume_maker')
        return redirect(url_for('login'))
    return redirect(url_for('resume_maker'))

# ==================== SIGNUP ====================
@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if 'user' in session:
        return redirect(url_for('dashboard'))
    
    if request.method == 'POST':
        full_name = request.form.get('full_name', '').strip()
        email = request.form.get('email', '').strip().lower()
        phone = request.form.get('phone', '').strip()
        password = request.form.get('password', '').strip()
        confirm_password = request.form.get('confirm_password', '').strip()
        
        if not full_name or len(full_name) < 2:
            flash('❌ Please enter a valid name (minimum 2 characters)', 'error')
            return redirect(url_for('signup'))
        
        if not email or '@' not in email:
            flash('❌ Please enter a valid email address', 'error')
            return redirect(url_for('signup'))
        
        if len(password) < 8:
            flash('❌ Password must be at least 8 characters', 'error')
            return redirect(url_for('signup'))
        
        if password != confirm_password:
            flash('❌ Passwords do not match', 'error')
            return redirect(url_for('signup'))
        
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        c.execute("SELECT id FROM users WHERE username = ?", (email,))
        existing_user = c.fetchone()
        
        if existing_user:
            conn.close()
            flash('❌ Email already registered. Please login.', 'error')
            return redirect(url_for('login'))
        
        hashed_password = generate_password_hash(password, method='pbkdf2:sha256')
        
        try:
            c.execute("SELECT COUNT(*) FROM users")
            user_count = c.fetchone()[0]
            is_admin = 1 if user_count == 0 else 0
            
            c.execute('''
                INSERT INTO users (username, password, full_name, phone, credits, is_admin)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (email, hashed_password, full_name, phone, 100, is_admin))
            user_id = c.lastrowid
            
            c.execute('''
                INSERT INTO activity_logs (username, action, details, credits_used)
                VALUES (?, ?, ?, ?)
            ''', (email, 'signup', f'New user registered: {full_name}', 0))
            
            conn.commit()
            conn.close()
            
            session['user'] = email
            session['user_id'] = user_id
            session['credits'] = 100
            session['full_name'] = full_name
            session['is_admin'] = is_admin
            
            flash(f'✅ Welcome {full_name}! You have received 100 free credits.', 'success')
            return redirect(url_for('dashboard'))
            
        except Exception as e:
            conn.close()
            flash(f'❌ Registration failed: {str(e)}', 'error')
            return redirect(url_for('signup'))
    
    return render_template('signup.html')

# ==================== LOGIN ====================
@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user' in session:
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        c.execute("SELECT id FROM users WHERE username = ?", (session['user'],))
        user = c.fetchone()
        conn.close()
        
        if user:
            return redirect(url_for('dashboard'))
        else:
            session.clear()
    
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '').strip()
        
        if not email or not password:
            flash('❌ Please enter email and password', 'error')
            return redirect(url_for('login'))
        
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        c.execute("SELECT id, password, credits, is_admin, full_name FROM users WHERE username = ?", (email,))
        user = c.fetchone()
        conn.close()
        
        # NOTE (verified 27 Nov 2026): unknown users are NOT auto-registered
        # here. A wrong email/password only gets 'Invalid email or password'.
        if user and check_password_hash(user[1], password):
            session['user'] = email
            session['user_id'] = user[0]
            session['credits'] = user[2]
            session['is_admin'] = user[3]
            session['full_name'] = user[4] if user[4] else email
            
            add_activity_log(email, 'login', 'User logged in')
            flash(f'✅ Welcome back, {session["full_name"]}!', 'success')
            
            # Redirect to next URL if exists
            next_url = session.pop('next_url', None)
            if next_url:
                return redirect(next_url)
            
            return redirect(url_for('dashboard'))
        else:
            flash('❌ Invalid email or password', 'error')
            return redirect(url_for('login'))
    
    return render_template('login.html')

# ==================== LOGOUT ====================
@app.route('/logout')
def logout():
    if 'user' in session:
        add_activity_log(session['user'], 'logout', 'User logged out')
    session.clear()
    flash('✅ Logged out successfully!', 'success')
    return redirect(url_for('login'))

# ==================== GOOGLE SIGN-IN ====================
@app.route('/auth/google/login')
def google_login():
    if 'user' in session:
        return redirect(url_for('dashboard'))
    if not google:
        flash('❌ Google sign-in is not set up yet. Please use email signup.', 'error')
        return redirect(url_for('login'))
    return google.authorize_redirect(GOOGLE_REDIRECT_URI)


@app.route('/auth/google/callback')
def google_callback():
    if not google:
        flash('❌ Google sign-in is not set up yet. Please use email signup.', 'error')
        return redirect(url_for('login'))
    try:
        google.authorize_access_token()
    except Exception:
        flash('❌ Google sign-in failed. Please try again or use email signup.', 'error')
        return redirect(url_for('login'))
    resp = google.get('https://openidconnect.googleapis.com/v1/userinfo')
    info = resp.json()
    email = (info.get('email') or '').strip().lower()
    if not email:
        flash('❌ Google did not share an email address. Please use email signup.', 'error')
        return redirect(url_for('login'))
    full_name = info.get('name') or email.split('@')[0]

    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute("SELECT id, credits, is_admin, full_name FROM users WHERE username = ?", (email,))
    user = c.fetchone()
    if user:
        user_id, credits, is_admin, stored_name = user
        if not stored_name:
            c.execute("UPDATE users SET full_name = ? WHERE id = ?", (full_name, user_id))
            conn.commit()
        conn.close()
        session['user'] = email
        session['user_id'] = user_id
        session['credits'] = credits
        session['is_admin'] = is_admin
        session['full_name'] = stored_name or full_name
        add_activity_log(email, 'login', 'User logged in with Google')
        flash(f'✅ Welcome back, {session["full_name"]}!', 'success')
    else:
        c.execute("SELECT COUNT(*) FROM users")
        is_admin = 1 if c.fetchone()[0] == 0 else 0
        # Google users have no password; store a random unusable hash.
        dummy_password = generate_password_hash(os.urandom(32).hex(), method='pbkdf2:sha256')
        c.execute('''
            INSERT INTO users (username, password, full_name, phone, credits, is_admin)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (email, dummy_password, full_name, '', 100, is_admin))
        user_id = c.lastrowid
        c.execute('''
            INSERT INTO activity_logs (username, action, details, credits_used)
            VALUES (?, ?, ?, ?)
        ''', (email, 'signup', f'New user signed up with Google: {full_name}', 0))
        conn.commit()
        conn.close()
        session['user'] = email
        session['user_id'] = user_id
        session['credits'] = 100
        session['full_name'] = full_name
        session['is_admin'] = is_admin
        flash(f'✅ Welcome {full_name}! You have received 100 free credits.', 'success')
    next_url = session.pop('next_url', None)
    if next_url:
        return redirect(next_url)
    return redirect(url_for('dashboard'))

# ==================== ENHANCED DASHBOARD ====================
@app.route('/dashboard')
@login_required
def dashboard():
    username = session['user']
    user_id = session['user_id']
    
    today_usage = get_todays_usage(username)
    weekly_usage = get_weekly_usage(username)
    total_tools_used = get_total_tools_used(username)
    recent_activities = get_recent_activities(username, limit=5)
    tool_stats = get_tool_stats(username)
    
    # Get recent input/output data
    recent_io = get_recent_io(username)
    
    credits = session.get('credits', 0)
    credits_percentage = min((credits / 100) * 100, 100) if credits > 0 else 0
    
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM generated_images WHERE username = ?", (username,))
    image_count_result = c.fetchone()
    image_count = image_count_result[0] if image_count_result else 0
    
    c.execute("SELECT COUNT(*) FROM generated_resumes WHERE username = ?", (username,))
    resume_count_result = c.fetchone()
    resume_count = resume_count_result[0] if resume_count_result else 0
    
    # Get tool usage counts
    summarizer_count = tool_stats.get('summarizer', 0)
    paraphraser_count = tool_stats.get('paraphraser', 0)
    grammar_count = tool_stats.get('grammar_fixer', 0)
    chatbot_count = tool_stats.get('chatbot', 0)
    
    conn.close()
    
    total_tools_count = len(get_tools_list())
    
    # created_at comes back from SQLite as plain TEXT, not a datetime:
    # parse it first (fall back to showing the raw text).
    last_input_time = None
    response_time = "\u2014"
    if recent_io:
        raw_created = recent_io['created_at']
        try:
            last_input_time = datetime.strptime(str(raw_created), "%Y-%m-%d %H:%M:%S").strftime('%H:%M')
        except (ValueError, TypeError):
            last_input_time = str(raw_created)
        response_time = f"{recent_io['response_time']}s"

    return render_template('dashboard.html',
                         user=username,
                         full_name=session.get('full_name', username),
                         credits=credits,
                         credits_percentage=credits_percentage,
                         today_usage=today_usage,
                         weekly_usage=weekly_usage,
                         total_tools_used=total_tools_used,
                         total_tools_count=total_tools_count,
                         recent_activities=recent_activities,
                         tool_stats=tool_stats,
                         image_count=image_count,
                         resume_count=resume_count,
                         summarizer_count=summarizer_count,
                         paraphraser_count=paraphraser_count,
                         grammar_count=grammar_count,
                         chatbot_count=chatbot_count,
                         # Recent IO data
                         last_input=recent_io['input'] if recent_io else None,
                         last_output=recent_io['output'] if recent_io else None,
                         last_input_time=last_input_time,
                         response_time=response_time)

# ==================== ALL TOOLS PAGE ====================
@app.route('/all-tools')
@login_required
def all_tools():
    tools = get_tools_list()
    return render_template('all_tools.html', 
                         tools=tools,
                         user=session['user'],
                         full_name=session.get('full_name', session['user']),
                         credits=session.get('credits', 0))

# ==================== AI TOOLS ====================
@app.route('/summarizer', methods=['GET', 'POST'])
@login_required
def summarizer():
    summary = None
    input_text = ""
    response_time = None
    
    if request.method == 'POST':
        text = request.form.get('text', '').strip()
        input_text = text  # Store input for display
        
        if not text:
            flash('❌ Please enter some text to summarize', 'error')
            return render_template('summarizer.html', summary=summary, input_text=input_text, credits=session.get('credits', 0), last_output=summary, last_input=input_text, last_input_time=datetime.now().strftime('%H:%M') if summary else None, response_time=f"{response_time}s" if response_time is not None else None)
        
        cost = 0 if not ai_available() else 1
        if cost and not check_credits(session['user_id'], cost):
            flash('❌ Insufficient credits!', 'error')
            return redirect(url_for('dashboard'))

        try:
            summary, response_time, is_demo = call_openai(f"Summarize this text concisely: {text}")
            if cost:
                new_credits = deduct_credits(session['user_id'], cost)
                if new_credits is False:
                    flash('❌ Insufficient credits!', 'error')
                    return redirect(url_for('dashboard'))
            else:
                new_credits = session.get('credits', 0)
            
            # Save input/output to database
            save_recent_io(session['user_id'], session['user'], 'summarizer', text, summary, response_time)
            
            add_activity_log(session['user'], 'summarizer', f"Text length: {len(text)}", cost)
            log_tool_usage(session['user_id'], 'summarizer')
            flash("✅ Text summarized successfully!" + (" (Demo \u2014 0 credits used)" if is_demo else ""), "success")
        except Exception as e:
            flash(f"❌ Error: {str(e)}", "error")
    
    return render_template('summarizer.html', summary=summary, input_text=input_text, credits=session.get('credits', 0), last_output=summary, last_input=input_text, last_input_time=datetime.now().strftime('%H:%M') if summary else None, response_time=f"{response_time}s" if response_time is not None else None)

@app.route('/paraphraser', methods=['GET', 'POST'])
@login_required
def paraphraser():
    output = None
    input_text = ""
    
    if request.method == 'POST':
        text = request.form.get('text', '').strip()
        input_text = text
        
        if not text:
            flash('❌ Please enter some text to paraphrase', 'error')
            return render_template('paraphraser.html', output=output, input_text=input_text, credits=session.get('credits', 0))
        
        cost = 0 if not ai_available() else 1
        if cost and not check_credits(session['user_id'], cost):
            flash('❌ Insufficient credits!', 'error')
            return redirect(url_for('dashboard'))

        try:
            output, response_time, is_demo = call_openai(f"Paraphrase this text while keeping the meaning: {text}")
            if cost:
                new_credits = deduct_credits(session['user_id'], cost)
                if new_credits is False:
                    flash('❌ Insufficient credits!', 'error')
                    return redirect(url_for('dashboard'))
            else:
                new_credits = session.get('credits', 0)
            
            # Save input/output to database
            save_recent_io(session['user_id'], session['user'], 'paraphraser', text, output, response_time)
            
            add_activity_log(session['user'], 'paraphraser', f"Text length: {len(text)}", cost)
            log_tool_usage(session['user_id'], 'paraphraser')
            flash("✅ Text paraphrased successfully!" + (" (Demo \u2014 0 credits used)" if is_demo else ""), "success")
        except Exception as e:
            flash(f"❌ Error: {str(e)}", "error")
    
    return render_template('paraphraser.html', output=output, input_text=input_text, credits=session.get('credits', 0))

@app.route('/grammar_fixer', methods=['GET', 'POST'])
@login_required
def grammar_fixer():
    fixed_text = None
    input_text = ""
    
    if request.method == 'POST':
        text = request.form.get('text', '').strip()
        input_text = text
        
        if not text:
            flash('❌ Please enter some text to fix grammar', 'error')
            return render_template('grammar_fixer.html', fixed_text=fixed_text, input_text=input_text, credits=session.get('credits', 0))
        
        cost = 0 if not ai_available() else 1
        if cost and not check_credits(session['user_id'], cost):
            flash('❌ Insufficient credits!', 'error')
            return redirect(url_for('dashboard'))

        try:
            fixed_text, response_time, is_demo = call_openai(f"Fix grammar and punctuation errors in this text: {text}")
            if cost:
                new_credits = deduct_credits(session['user_id'], cost)
                if new_credits is False:
                    flash('❌ Insufficient credits!', 'error')
                    return redirect(url_for('dashboard'))
            else:
                new_credits = session.get('credits', 0)
            
            # Save input/output to database
            save_recent_io(session['user_id'], session['user'], 'grammar_fixer', text, fixed_text, response_time)
            
            add_activity_log(session['user'], 'grammar_fixer', f"Text length: {len(text)}", cost)
            log_tool_usage(session['user_id'], 'grammar_fixer')
            flash("✅ Grammar fixed successfully!" + (" (Demo \u2014 0 credits used)" if is_demo else ""), "success")
        except Exception as e:
            flash(f"❌ Error: {str(e)}", "error")
    
    return render_template('grammar_fixer.html', fixed_text=fixed_text, input_text=input_text, credits=session.get('credits', 0))

@app.route('/sentiment', methods=['GET', 'POST'])
@login_required
def sentiment():
    result = None
    input_text = ""
    
    if request.method == 'POST':
        text = request.form.get('text', '').strip()
        input_text = text
        
        if not text:
            flash('❌ Please enter some text for sentiment analysis', 'error')
            return render_template('sentiment.html', result=result, input_text=input_text, credits=session.get('credits', 0))
        
        cost = 0 if not ai_available() else 2
        if cost and not check_credits(session['user_id'], cost):
            flash('❌ Insufficient credits!', 'error')
            return redirect(url_for('dashboard'))

        try:
            result, response_time, is_demo = call_openai(f"Analyze sentiment of this text: {text}")
            if cost:
                new_credits = deduct_credits(session['user_id'], cost)
                if new_credits is False:
                    flash('❌ Insufficient credits!', 'error')
                    return redirect(url_for('dashboard'))
            else:
                new_credits = session.get('credits', 0)
            
            # Save input/output to database
            save_recent_io(session['user_id'], session['user'], 'sentiment_analysis', text, result, response_time)
            
            add_activity_log(session['user'], 'sentiment_analysis', f"Text length: {len(text)}", cost)
            log_tool_usage(session['user_id'], 'sentiment_analysis')
            flash("✅ Sentiment analyzed successfully!" + (" (Demo \u2014 0 credits used)" if is_demo else ""), "success")
        except Exception as e:
            flash(f"❌ Error: {str(e)}", "error")
    
    return render_template('sentiment.html', result=result, input_text=input_text, credits=session.get('credits', 0))

@app.route('/keywords', methods=['GET', 'POST'])
@login_required
def keywords():
    result = None
    input_text = ""
    
    if request.method == 'POST':
        text = request.form.get('text', '').strip()
        input_text = text
        
        if not text:
            flash('❌ Please enter some text to extract keywords', 'error')
            return render_template('keywords.html', result=result, input_text=input_text, credits=session.get('credits', 0))
        
        cost = 0 if not ai_available() else 2
        if cost and not check_credits(session['user_id'], cost):
            flash('❌ Insufficient credits!', 'error')
            return redirect(url_for('dashboard'))

        try:
            result, response_time, is_demo = call_openai(f"Extract important keywords from this text: {text}")
            if cost:
                new_credits = deduct_credits(session['user_id'], cost)
                if new_credits is False:
                    flash('❌ Insufficient credits!', 'error')
                    return redirect(url_for('dashboard'))
            else:
                new_credits = session.get('credits', 0)
            
            # Save input/output to database
            save_recent_io(session['user_id'], session['user'], 'keyword_extraction', text, result, response_time)
            
            add_activity_log(session['user'], 'keyword_extraction', f"Text length: {len(text)}", cost)
            log_tool_usage(session['user_id'], 'keyword_extraction')
            flash("✅ Keywords extracted successfully!" + (" (Demo \u2014 0 credits used)" if is_demo else ""), "success")
        except Exception as e:
            flash(f"❌ Error: {str(e)}", "error")
    
    return render_template('keywords.html', result=result, input_text=input_text, credits=session.get('credits', 0))

@app.route('/pdf', methods=['GET', 'POST'])
@login_required
def pdf_summary():
    if ai_available() and not check_credits(session['user_id'], 3):
        flash('❌ Insufficient credits!', 'error')
        return redirect(url_for('dashboard'))
    
    summary = None
    filename = None
    
    if request.method == 'POST':
        if 'pdf_file' not in request.files:
            flash("❌ No file selected", "error")
            return redirect(url_for('pdf_summary'))
        
        file = request.files['pdf_file']
        if file.filename == '':
            flash("❌ No file selected", "error")
            return redirect(url_for('pdf_summary'))
        
        if file and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            file.save(filepath)
            
            try:
                text = extract_pdf_text(filepath)
                
                if len(text) > 3000:
                    text = text[:3000] + "... [text truncated]"
                
                cost = 0 if not ai_available() else 3
                summary, response_time, is_demo = call_openai(f"Summarize this document concisely: {text}")
                if cost:
                    new_credits = deduct_credits(session['user_id'], cost)
                    if new_credits is False:
                        os.remove(filepath)
                        flash('❌ Insufficient credits!', 'error')
                        return redirect(url_for('dashboard'))
                else:
                    new_credits = session.get('credits', 0)
                
                # Save input/output to database
                save_recent_io(session['user_id'], session['user'], 'pdf_summary', f"PDF: {filename}", summary, response_time)

                # Keep the extracted text (same truncated text the summary
                # used) so the PDF chat widget can answer from this document.
                conn = sqlite3.connect(DATABASE_PATH)
                c = conn.cursor()
                c.execute('''
                    INSERT INTO pdf_docs (user_id, filename, text)
                    VALUES (?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET
                        filename = excluded.filename,
                        text = excluded.text,
                        created_at = CURRENT_TIMESTAMP
                ''', (session['user_id'], filename, text))
                conn.commit()
                conn.close()

                add_activity_log(session['user'], 'pdf_summary', f"File: {filename}, Length: {len(text)}", cost)
                log_tool_usage(session['user_id'], 'pdf_summary')
                os.remove(filepath)
                flash("✅ PDF summarized successfully!" + (" (Demo \u2014 0 credits used)" if is_demo else ""), "success")
                
            except Exception as e:
                if os.path.exists(filepath):
                    os.remove(filepath)
                flash(f"❌ Error: {str(e)}", "error")
    
    return render_template('pdf.html', summary=summary, filename=filename, credits=session.get('credits', 0))

@app.route('/chatbot', methods=['GET', 'POST'])
@login_required
def chatbot():
    if ai_available() and not check_credits(session['user_id'], 1):
        flash('❌ Insufficient credits!', 'error')
        return redirect(url_for('dashboard'))

    chat_history = []
    
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute('SELECT user_message, ai_response, timestamp FROM chat_history WHERE user_id = ? ORDER BY timestamp DESC LIMIT 10',
              (session['user_id'],))
    chat_history = c.fetchall()[::-1]  # oldest first for display
    conn.close()
    
    if request.method == 'POST':
        message = request.form.get('message', '').strip()
        if not message:
            flash('❌ Please enter a message', 'error')
            return redirect(url_for('chatbot'))
        
        try:
            cost = 0 if not ai_available() else 1
            response, response_time, is_demo = call_openai(message)
            if cost:
                new_credits = deduct_credits(session['user_id'], 1)
                if new_credits is False:
                    flash('❌ Insufficient credits!', 'error')
                    return redirect(url_for('dashboard'))
            else:
                new_credits = session.get('credits', 0)
            
            # Save input/output to database
            save_recent_io(session['user_id'], session['user'], 'chatbot', message, response, response_time)
            
            conn = sqlite3.connect(DATABASE_PATH)
            c = conn.cursor()
            c.execute('INSERT INTO chat_history (user_id, user_message, ai_response) VALUES (?, ?, ?)', 
                     (session['user_id'], message, response))
            conn.commit()
            conn.close()
            
            add_activity_log(session['user'], 'chatbot', f"Message: {message[:50]}...", cost)
            log_tool_usage(session['user_id'], 'chatbot')
            flash("✅ Response generated!", "success")
            return redirect(url_for('chatbot'))
            
        except Exception as e:
            flash(f"❌ Error: {str(e)}", "error")
    
    return render_template('chatbot.html', chat_history=chat_history, credits=session.get('credits', 0), demo_mode=not ai_available())

# ==================== IMAGE GENERATOR ====================
@app.route('/image-generator', methods=['GET', 'POST'])
@login_required
def image_generator():
    image_url = None
    prompt_text = None
    demo_notice = None
    
    if request.method == 'POST':
        prompt = request.form.get('prompt', '').strip()
        style = request.form.get('style', 'realistic')
        
        if not prompt:
            flash("❌ Please enter a description for the image", "error")
            return redirect(url_for('image_generator'))
        
        try:
            # No image provider is connected: show an honest notice and
            # charge 0 credits instead of returning dead Unsplash links.
            demo_notice = IMAGE_DEMO_NOTICE
            prompt_text = prompt
            add_activity_log(session['user'], 'image_generator', f"Prompt (demo, no image): {prompt[:100]}", 0)
            
        except Exception as e:
            flash(f"❌ Error generating image: {str(e)}", "error")
    
    return render_template('image_generator.html',
                         image_url=image_url,
                         prompt=prompt_text,
                         demo_notice=demo_notice,
                         credits=session.get('credits', 0))

@app.route('/api/generate-image', methods=['POST'])
@login_required
def api_generate_image():
    data = request.get_json(silent=True) or {}
    prompt = data.get('prompt', '').strip()

    if not prompt:
        return jsonify({'error': 'Prompt is required'}), 400

    # No image provider is connected yet: no image, 0 credits charged.
    return jsonify({
        'success': True,
        'demo': True,
        'image_url': None,
        'message': IMAGE_DEMO_NOTICE,
        'remaining_credits': session.get('credits', 0)
    })

# ==================== RESUME MAKER ====================
@app.route('/resume-maker', methods=['GET', 'POST'])
@login_required
def resume_maker():
    if not check_credits(session['user_id'], 10):
        flash('❌ Insufficient credits!', 'error')
        return redirect(url_for('dashboard'))
    
    resume_html = None
    show_preview = False
    resume_id = None
    
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip()
        phone = request.form.get('phone', '')
        summary = request.form.get('summary', '').strip()
        experience = request.form.get('experience', '').strip()
        education = request.form.get('education', '').strip()
        skills = request.form.get('skills', '').strip()
        
        if not name or not summary:
            flash("❌ Name and Summary are required", "error")
            return redirect(url_for('resume_maker'))
        
        try:
            resume_html = f'''
            <!DOCTYPE html>
            <html>
            <head>
                <meta charset="UTF-8">
                <title>Resume - {name}</title>
                <style>
                    body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; max-width: 800px; margin: 0 auto; padding: 20px; }}
                    .header {{ text-align: center; border-bottom: 3px solid #2563eb; padding-bottom: 20px; margin-bottom: 30px; }}
                    .header h1 {{ color: #2563eb; margin-bottom: 5px; }}
                    .contact-info {{ color: #666; margin-bottom: 15px; }}
                    .section {{ margin-bottom: 25px; }}
                    .section h2 {{ color: #059669; border-bottom: 2px solid #eee; padding-bottom: 5px; margin-bottom: 15px; }}
                    .skills-list {{ display: flex; flex-wrap: wrap; gap: 10px; }}
                    .skill-tag {{ background: #e0f2fe; color: #0369a1; padding: 5px 15px; border-radius: 20px; font-size: 14px; }}
                    .footer {{ text-align: center; margin-top: 40px; padding-top: 20px; border-top: 1px solid #eee; color: #888; font-size: 12px; }}
                </style>
            </head>
            <body>
                <div class="header">
                    <h1>{name}</h1>
                    <div class="contact-info">
                        {email} | {phone if phone else 'Phone not provided'}
                    </div>
                </div>
                
                <div class="section">
                    <h2>Professional Summary</h2>
                    <p>{summary}</p>
                </div>
                
                <div class="section">
                    <h2>Work Experience</h2>
                    <div style="white-space: pre-line;">{experience}</div>
                </div>
                
                <div class="section">
                    <h2>Education</h2>
                    <div style="white-space: pre-line;">{education}</div>
                </div>
                
                <div class="section">
                    <h2>Skills</h2>
                    <div class="skills-list">
                        {''.join([f'<span class="skill-tag">{skill.strip()}</span>' for skill in skills.split(',') if skill.strip()])}
                    </div>
                </div>
                
                <div class="footer">
                    <p>Generated by AI Toolkit • {session['user']} • Credits remaining: {session.get('credits', 0)}</p>
                </div>
            </body>
            </html>
            '''
            
            new_credits = deduct_credits(session['user_id'], 10)
            if new_credits is False:
                flash('❌ Insufficient credits!', 'error')
                return redirect(url_for('dashboard'))
            
            # Save input/output to database
            save_recent_io(session['user_id'], session['user'], 'resume_maker', 
                          f"Name: {name}, Summary: {summary[:100]}...", 
                          f"Resume created for {name}", 2.0)
            
            conn = sqlite3.connect(DATABASE_PATH)
            c = conn.cursor()
            c.execute('''
                INSERT INTO generated_resumes (user_id, username, name, resume_html, credits_used)
                VALUES (?, ?, ?, ?, ?)
            ''', (session['user_id'], session['user'], name, resume_html, 10))
            resume_id = c.lastrowid
            conn.commit()
            conn.close()
            
            add_activity_log(session['user'], 'resume_maker', f"Name: {name}", 10)
            log_tool_usage(session['user_id'], 'resume_maker')
            show_preview = True
            flash("✅ Resume created successfully!", "success")
            
        except Exception as e:
            flash(f"❌ Error creating resume: {str(e)}", "error")
    
    return render_template('resume_maker.html',
                         resume_html=resume_html,
                         show_preview=show_preview,
                         resume_id=resume_id,
                         credits=session.get('credits', 0))

@app.route('/download-resume/<int:resume_id>')
@login_required
def download_resume(resume_id):
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute("SELECT resume_html FROM generated_resumes WHERE id = ? AND username = ?", 
              (resume_id, session['user']))
    resume = c.fetchone()
    conn.close()
    
    if not resume:
        flash("Resume not found", "error")
        return redirect(url_for('resume_maker'))
    
    response = make_response(resume[0])
    response.headers['Content-Type'] = 'text/html'
    response.headers['Content-Disposition'] = f'attachment; filename=resume_{resume_id}.html'
    return response

# ==================== PROFILE ====================
@app.route('/profile')
@login_required
def profile():
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    
    # Recent activity
    c.execute('''
        SELECT action, details, credits_used, created_at 
        FROM activity_logs 
        WHERE username = ? 
        ORDER BY created_at DESC 
        LIMIT 10
    ''', (session['user'],))
    recent_activity = c.fetchall()
    
    # Counts
    c.execute("SELECT COUNT(*) FROM generated_images WHERE username = ?", (session['user'],))
    images_count = c.fetchone()[0]
    
    c.execute("SELECT COUNT(*) FROM generated_resumes WHERE username = ?", (session['user'],))
    resumes_count = c.fetchone()[0]
    
    c.execute("SELECT SUM(credits_used) FROM activity_logs WHERE username = ?", (session['user'],))
    total_credits_used = c.fetchone()[0] or 0
    
    conn.close()
    
    return render_template('profile.html',
                         user=session['user'],
                         user_id=session['user_id'],
                         is_admin=session.get('is_admin', 0),
                         demo_mode=not ai_available(),
                         full_name=session.get('full_name', session['user']),
                         credits=session.get('credits', 0),
                         recent_activity=recent_activity,
                         images_count=images_count,
                         resumes_count=resumes_count,
                         total_credits_used=total_credits_used)

@app.route('/update-password', methods=['POST'])
@login_required
def update_password():
    current_password = request.form.get('current_password', '').strip()
    new_password = request.form.get('new_password', '').strip()
    confirm_password = request.form.get('confirm_password', '').strip()
    
    if not current_password or not new_password or not confirm_password:
        flash("❌ All fields are required", "error")
        return redirect(url_for('profile'))
    
    if new_password != confirm_password:
        flash("❌ New passwords do not match", "error")
        return redirect(url_for('profile'))
    
    if len(new_password) < 8:
        flash("❌ New password must be at least 8 characters", "error")
        return redirect(url_for('profile'))
    
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    
    c.execute("SELECT password FROM users WHERE username = ?", (session['user'],))
    user = c.fetchone()
    
    if not user or not check_password_hash(user[0], current_password):
        conn.close()
        flash("❌ Current password is incorrect", "error")
        return redirect(url_for('profile'))
    
    hashed_password = generate_password_hash(new_password, method='pbkdf2:sha256')
    c.execute("UPDATE users SET password = ? WHERE username = ?", 
              (hashed_password, session['user']))
    conn.commit()
    conn.close()
    
    add_activity_log(session['user'], 'password_change', "Password updated successfully")
    flash("✅ Password updated successfully!", "success")
    return redirect(url_for('profile'))

# ==================== API ENDPOINTS ====================
@app.route('/api/chat', methods=['POST'])
@login_required
def api_chat():
    cost = 0 if not ai_available() else 1
    if cost and not check_credits(session['user_id'], cost):
        return jsonify({'error': 'Insufficient credits'}), 400

    data = request.get_json(silent=True) or {}
    message = data.get('message', '').strip()
    
    if not message:
        return jsonify({'error': 'Message is required'}), 400
    
    try:
        response, response_time, is_demo = call_openai(message)
        if cost:
            new_credits = deduct_credits(session['user_id'], cost)
            if new_credits is False:
                return jsonify({'error': 'Insufficient credits'}), 400
        else:
            new_credits = session.get('credits', 0)
        
        # Save input/output to database
        save_recent_io(session['user_id'], session['user'], 'chatbot_api', message, response, response_time)
        
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        c.execute('INSERT INTO chat_history (user_id, user_message, ai_response) VALUES (?, ?, ?)', 
                 (session['user_id'], message, response))
        conn.commit()
        conn.close()
        
        add_activity_log(session['user'], 'chatbot_api', f"Message: {message[:50]}...", cost)
        log_tool_usage(session['user_id'], 'chatbot')
        
        return jsonify({
            'success': True,
            'response': response,
            'demo': is_demo,
            'remaining_credits': new_credits
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/pdf-chat', methods=['POST'])
@login_required
def api_pdf_chat():
    """Chat with the most recently summarized PDF.

    Same demo/live path as every other tool: with no OPENAI_API_KEY the
    reply is the clearly labelled demo message and costs 0 credits; with
    a key, call_openai answers from the stored document text only.
    No canned answers anywhere in this path.
    """
    cost = 0 if not ai_available() else 1
    if cost and not check_credits(session['user_id'], cost):
        return jsonify({'error': 'Insufficient credits'}), 400

    data = request.get_json(silent=True) or {}
    question = data.get('message', '').strip()

    if not question:
        return jsonify({'error': 'Message is required'}), 400

    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute("SELECT filename, text FROM pdf_docs WHERE user_id = ?", (session['user_id'],))
    doc = c.fetchone()
    conn.close()

    if not doc or not doc[1]:
        return jsonify({'error': 'No PDF has been summarized yet. Upload and summarize a PDF first, then ask questions about it.'}), 400

    filename, doc_text = doc
    prompt = ("Answer the question below using only the document text that follows. "
              "If the answer is not in the document, say so plainly. "
              "Do not use outside knowledge.\n\n"
              f"Document ({filename}):\n{doc_text}\n\nQuestion: {question}")

    try:
        response, response_time, is_demo = call_openai(
            prompt,
            system_message="You answer questions about a document. Use only the document text given in the user message. If the answer is not in the document, say so plainly.")
        if cost:
            new_credits = deduct_credits(session['user_id'], cost)
            if new_credits is False:
                return jsonify({'error': 'Insufficient credits'}), 400
        else:
            new_credits = session.get('credits', 0)

        # Save input/output to database
        save_recent_io(session['user_id'], session['user'], 'pdf_chat', question, response, response_time)

        add_activity_log(session['user'], 'pdf_chat', f"PDF: {filename}, Question: {question[:50]}...", cost)
        log_tool_usage(session['user_id'], 'pdf_summary')

        return jsonify({
            'success': True,
            'response': response,
            'demo': is_demo,
            'remaining_credits': new_credits
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/check-credits')
@login_required
def check_credits_api():
    return jsonify({
        'credits': session.get('credits', 0),
        'username': session.get('user', '')
    })

# ==================== UTILITY ====================
@app.route('/test')
def test():
    return "✅ Server is working! All routes are properly configured."

# ==================== ERROR HANDLERS ====================
@app.errorhandler(404)
def page_not_found(e):
    return render_template('404.html'), 404

@app.errorhandler(500)
def internal_error(e):
    return render_template('500.html'), 500

# ==================== RUN APP ====================
if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)