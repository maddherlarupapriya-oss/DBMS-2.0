import mysql.connector
import os

DB_CONFIG = {
    'host': os.environ.get('DB_HOST', 'localhost'),
    'user': os.environ.get('DB_USER', 'root'),
    'password': os.environ.get('DB_PASSWORD', 'rupa@123M'),
    'database': os.environ.get('DB_NAME', 'hotel_db'),
    'port': int(os.environ.get('DB_PORT', 3306)),
}

def get_conn():
    return mysql.connector.connect(**DB_CONFIG)
