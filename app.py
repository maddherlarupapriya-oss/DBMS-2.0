import matplotlib
matplotlib.use('Agg')  # must be before any other matplotlib import
 
from flask import Flask
from user_routes import user_bp
from admin_routes import admin_bp
 
app = Flask(__name__)
app.secret_key = 'hotel_secret_2024'
 
app.register_blueprint(user_bp)
app.register_blueprint(admin_bp)
 
if __name__ == '__main__':
    app.run(debug=True, port=5000)
 