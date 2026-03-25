import os
from pathlib import Path

import bcrypt
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

password = os.getenv("TEST_PASSWORD", "password")
hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt())

print(hashed.decode())