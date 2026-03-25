import bcrypt

password = "password"   # your desired password
hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt())

print(hashed.decode())