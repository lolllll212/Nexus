from flask import Flask, jsonify
from datetime import datetime

app = Flask(__name__)

@app.route("/hello")
def hello():
    return "Hello World"

@app.route("/time")
def time():
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return jsonify({"current_time": now})

if __name__ == "__main__":
    app.run(debug=True)