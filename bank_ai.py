# -----------------------------
# IMPORTS
# -----------------------------
import mysql.connector
import re
import speech_recognition as sr
from pathlib import Path
import streamlit as st
from dotenv import load_dotenv
from langchain_community.document_loaders import TextLoader
from langchain_text_splitters import CharacterTextSplitter
from langchain_community.vectorstores import FAISS
from langchain_huggingface import HuggingFaceEmbeddings
import bcrypt
import jwt
import datetime
import os
import pyttsx3
import threading

from sns_email import send_email

# -----------------------------
# CONFIG
# -----------------------------
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_NAME = os.getenv("DB_NAME", "bankdb")

SECRET_KEY = os.getenv("SECRET_KEY", "change_me_in_env")

# -----------------------------
# DB CONNECTION
# -----------------------------
def get_connection():
    return mysql.connector.connect(
        host=DB_HOST,
        user=DB_USER,
        password=DB_PASSWORD,
        database=DB_NAME
    )

# -----------------------------
# AUTH FUNCTIONS
# -----------------------------
def hash_password(password):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt())

def check_password(password, hashed):
    return bcrypt.checkpw(password.encode(), hashed.encode())

def generate_token(username):
    payload = {
        "user": username,
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=2)
    }
    return jwt.encode(payload, SECRET_KEY, algorithm="HS256")

def verify_token(token):
    try:
        decoded = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return decoded["user"]
    except:
        return None

def authenticate_user(name, password):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT password FROM customers WHERE name=%s", (name,))
    result = cursor.fetchone()
    conn.close()

    if result and check_password(password, result[0]):
        return generate_token(name)
    return None

# -----------------------------
# SESSION HELPERS
# -----------------------------
def get_logged_in_user():
    if "token" not in st.session_state:
        return None
    return verify_token(st.session_state.token)

# -----------------------------
# DATABASE FUNCTIONS
# -----------------------------
def get_balance(user):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT balance FROM customers WHERE name=%s", (user,))
    result = cursor.fetchone()
    conn.close()

    if result:
        return f"Your balance is Rs {result[0]}"
    return "❌ User not found"

def get_transactions(user):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT t.amount, t.type, t.description, t.date
        FROM transactions t
        JOIN customers c ON t.customer_id = c.id
        WHERE c.name = %s
        ORDER BY t.date DESC
    """, (user,))

    results = cursor.fetchall()
    conn.close()

    if results:
        return "\n".join([
            f"Rs {t[0]} ({t[1]}) - {t[2]} on {t[3]}\n"
            for t in results
        ])
    return "❌ No transactions found"

# -----------------------------
# TRANSACTION
# -----------------------------
def perform_transaction(user, amount, txn_type, description):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT id, balance FROM customers WHERE name=%s", (user,))
    result = cursor.fetchone()

    if not result:
        conn.close()
        return "❌ User not found"

    user_id, balance = result

    if txn_type == "credit":
        new_balance = balance + amount
    elif txn_type == "debit":
        if balance < amount:
            conn.close()
            return "❌ Insufficient balance"
        new_balance = balance - amount

    cursor.execute("""
        INSERT INTO transactions (customer_id, amount, type, description, date)
        VALUES (%s, %s, %s, %s, CURDATE())
    """, (user_id, amount, txn_type, description))

    cursor.execute("""
        UPDATE customers SET balance=%s WHERE id=%s
    """, (new_balance, user_id))

    send_email(f"{user} performed {txn_type} of Rs {amount}")

    conn.commit()
    conn.close()

    return f"✅ Transaction successful. New balance: Rs {new_balance}"

# -----------------------------
# NLP TRANSACTION PARSER
# -----------------------------
def handle_transaction(query, user):
    query = query.lower()

    match = re.search(r'\d+', query)
    if not match:
        return "❌ Please specify amount"

    amount = int(match.group())

    if "send" in query or "pay" in query:
        txn_type = "debit"
    elif "receive" in query:
        txn_type = "credit"
    else:
        return "❌ Specify transaction type"

    if "amazon" in query:
        desc = "Amazon"
    elif "swiggy" in query:
        desc = "Swiggy"
    elif "salary" in query:
        desc = "Salary"
    else:
        desc = f"{query.split()[2].capitalize()}"

    return perform_transaction(user, amount, txn_type, desc)

# -----------------------------
# VOICE INPUT
# -----------------------------
def speech_to_text():
    recognizer = sr.Recognizer()

    try:
        with sr.Microphone() as source:
            st.info("🎤 Listening... Speak now")
            recognizer.adjust_for_ambient_noise(source, duration=1)
            audio = recognizer.listen(source, timeout=5, phrase_time_limit=5)

        st.info("Processing speech...")

        text = recognizer.recognize_google(audio)
        st.success(f"You said: {text}")
        return text

    except sr.WaitTimeoutError:
        st.error("⏱️ Timeout: No speech detected")
    except sr.UnknownValueError:
        st.error("😕 Could not understand audio")
    except sr.RequestError:
        st.error("🌐 API unavailable")
    except Exception as e:
        st.error(f"Error: {str(e)}")

    return None
    
speech_lock = threading.Lock()
speech_engine = None

def speak_text(text):
    global speech_engine

    with speech_lock:
        if speech_engine is None:
            speech_engine = pyttsx3.init()

        # Stop any current utterance before queueing new speech.
        speech_engine.stop()
        speech_engine.say(text)
        speech_engine.runAndWait()

def stop_speech_output():
    with speech_lock:
        if speech_engine is not None:
            speech_engine.stop()

def speak_async(text):
    thread = threading.Thread(target=speak_text, args=(text,))
    thread.start()

# -----------------------------
# RAG SYSTEM
# -----------------------------
@st.cache_resource(show_spinner=False)
def get_retriever():
    faq_path = BASE_DIR / "bank_faq.txt"
    loader = TextLoader(str(faq_path))
    documents = loader.load()

    splitter = CharacterTextSplitter(chunk_size=200, chunk_overlap=20)
    docs = splitter.split_documents(documents)

    embeddings = HuggingFaceEmbeddings(model_name="all-MiniLM-L6-v2")
    db = FAISS.from_documents(docs, embeddings)
    return db.as_retriever()

# -----------------------------
# INTENT DETECTION
# -----------------------------
def detect_intent(query):
    query = query.lower()

    if "balance" in query:
        return "BALANCE"
    elif "transaction" in query:
        return "TRANSACTION"
    elif "send" in query or "pay" in query or "receive" in query:
        return "TRANSFER"
    else:
        return "RAG"

# -----------------------------
# CHATBOT
# -----------------------------
def chatbot(query, user):
    intent = detect_intent(query)

    if intent == "BALANCE":
        return get_balance(user)

    elif intent == "TRANSACTION":
        return get_transactions(user)

    elif intent == "TRANSFER":
        return handle_transaction(query, user)

    else:
        retriever = get_retriever()
        results = retriever.invoke(query)

        if not results:
            return "❌ Sorry, I don't know."

        return f"Here's what I found:\n\n{results[0].page_content}"

# -----------------------------
# UI
# -----------------------------
def initialize_session_state():
    if "token" not in st.session_state:
        st.session_state.token = None
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "listening" not in st.session_state:
        st.session_state.listening = False
    
def render_login_sidebar():
    with st.sidebar:
        st.header("Account Login")

        name = st.text_input("Customer name")
        password = st.text_input("Password", type="password")

        if st.button("Login"):
            token = authenticate_user(name, password)
            if token:
                st.session_state.token = token
                st.session_state.messages = []
                st.success("Login successful")
            else:
                st.error("Invalid credentials")

        if st.button("Logout"):
            st.session_state.clear()
            st.info("Logged out")

def render_chat():
    user = get_logged_in_user()

    if not user:
        st.title("🏦 Smart Banking Assistant")
        st.info("Please login to continue")
        return

    st.title("🏦 Smart Banking Assistant")
    st.success(f"Logged in as: {user}")

    # Chat history
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
    # -----------------------------
    # INPUT AREA (BOTTOM + MIC)
    # -----------------------------

    # Right-aligned mic and stop buttons (just above input)
    col1, col2, col3 = st.columns([8, 1, 1])

    with col1:
        pass

    with col2:
        mic_clicked = st.button("🎤", use_container_width=True)

    with col3:
        stop_clicked = st.button("⏹", use_container_width=True)

    # Chat input (always at bottom)
    query = st.chat_input("Ask something like: check balance or pay 500")

    if stop_clicked:
        stop_speech_output()
        st.info("Speech stopped")

    # -----------------------------
    # HANDLE VOICE INPUT
    # -----------------------------
    if mic_clicked:
        voice_input = speech_to_text()

        if voice_input:
            st.session_state.messages.append({
                "role": "user",
                "content": voice_input
            })

            response = chatbot(voice_input, user)

            st.session_state.messages.append({
                "role": "assistant",
                "content": response
            })

            speak_async(response)

            st.rerun()

    # -----------------------------
    # HANDLE TEXT INPUT
    # -----------------------------
    if query:
        st.session_state.messages.append({"role": "user", "content": query})

        response = chatbot(query, user)

        st.session_state.messages.append({"role": "assistant", "content": response})

        speak_async(response)

        st.rerun()
# -----------------------------
# MAIN
# -----------------------------
def main():
    st.set_page_config(page_title="Banking Assistant", page_icon="🏦")

    initialize_session_state()
    render_login_sidebar()
    render_chat()

if __name__ == "__main__":
    main()